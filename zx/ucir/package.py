"""Deterministic source capsules, with no executable import path."""

import base64
import hashlib
import hmac
import io
import json
import re
import stat
import zipfile
from pathlib import Path

from .. import lean, platforms, source, veyndo
from ..decompile import decompile
from .lower import extract, settings

LIMIT = 128 << 20


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def safe(path):
    if (
        not path
        or "\\" in path
        or ":" in path
        or any(ord(c) < 32 for c in path)
        or any(p in ("", ".", "..") for p in path.split("/"))
    ):
        raise ValueError(f"unsafe archive member {path!r}")
    return path


def archive(data):
    members = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.infolist()) > 30000 or sum(i.file_size for i in z.infolist()) > LIMIT:
            raise ValueError("archive limit")
        for i in z.infolist():
            if stat.S_ISLNK(i.external_attr >> 16):
                raise ValueError("symlink not allowed")
            if i.is_dir():
                continue
            path = safe(i.filename)
            if path in members:
                raise ValueError("duplicate member")
            members[path] = z.read(i)
    return members


def inputs(path):
    path = Path(path).resolve()
    if path.is_file():
        files = archive(path.read_bytes())
        tops = {p.split("/")[0] for p in files}
        if len(tops) == 1 and all("/" in p for p in files):
            return tops.pop(), {p.split("/", 1)[1]: b for p, b in files.items()}
        return path.stem, files
    if not path.is_dir():
        raise ValueError("extension directory or ZIP required")
    files, size = {}, 0
    for p in sorted(path.rglob("*")):
        rel = p.relative_to(path)
        if ".git" in rel.parts:
            continue
        if p.is_symlink():
            raise ValueError("package links are not portable")
        if p.is_file():
            size += p.stat().st_size
            if size > LIMIT or len(files) >= 20000:
                raise ValueError("package limit")
            files[safe(rel.as_posix())] = p.read_bytes()
    return path.name, files


def role(path):
    p = path.lower()
    if re.search(r"\.(png|jpe?g|gif|webp|svg|ico|woff2?|ttf|css|scss|less|mp4|avif)$", p):
        return "asset"
    if "administration/" in p or "adminhtml/" in p or "/admin/" in p:
        return "admin"
    if "migration" in p or "db_schema" in p or p.endswith(".sql"):
        return "storage"
    if "mail" in p:
        return "mail"
    if "snippet" in p or "i18n/" in p or p.endswith((".po", ".mo")):
        return "locale"
    if p.endswith((".twig", ".phtml", ".js", ".vue", ".html", ".ts")):
        return "storefront"
    return "code" if p.endswith(".php") else "resource"


def capsule(path, overrides=None, key=None, *, assistant=None):
    return from_files(*inputs(path), overrides, key, assistant=assistant)


def from_files(name, files, overrides=None, key=None, *, assistant=None):
    for path in files:
        safe(path)
    if not files:
        raise ValueError("empty extension")
    platform = platforms.detect(files)
    extra = {}
    review = None
    if "ucir.json" in files and platform is None:
        if assistant:
            raise ValueError("the OpenAI pass expects a platform extension")
        spec = json.loads(files["ucir.json"])
        if spec["schema"] != "transcend.source/1":
            raise ValueError("unknown source schema")
        owner = spec["id"]
        descriptor = {
            "platform": "ucir",
            "id": owner,
            "title": spec.get("title", owner),
            "version": spec["version"],
            "hooks": [],
            "notCarried": [],
        }
        if overrides:
            raise ValueError("use link --edits for authored sources")
        cards, options, notes = spec.get("surfaces", []), {}, []
        for rule in spec["rules"]:
            op = rule["emit"]
            if op["op"] == "wasm_fee" and "component" in op:
                if "wat" in op:
                    raise ValueError("supply one component")
                op["wat"] = "base64:" + base64.b64encode(files[safe(op.pop("component"))]).decode()
        rows = [
            {"rule": dict(rule, owner=owner), "evidence": {"file": "ucir.json", "status": "authored"}}
            for rule in spec["rules"]
        ]
    else:
        if not platform:
            raise ValueError("unknown platform")
        descriptor = platform.descriptor(files, name)
        owner = descriptor["id"]
        cards = settings(files, platform, descriptor)
        rows, notes, options = extract(files, descriptor, cards, {})
        if overrides:
            if set(overrides) - set(options):
                raise ValueError("unknown settings")
            rows, notes, options = extract(files, descriptor, cards, overrides)
        if assistant:
            from .assistant import assist

            outcome = assist(files, descriptor, options, rows, **assistant)
            if assistant.get("preview"):
                return encode(outcome)
            rows, review = outcome
            for event in review["entries"]:
                if event["status"] not in ("agreement", "verified_cases"):
                    notes.append(f"OpenAI {event['entry']}: {event['status']}. No proposed change applied.")
            if review["unvisited"]:
                notes.append(f"OpenAI budget left {review['unvisited']} entries unexamined.")
        sw_name, bridge = platform.to_shopware(files, name)
        graph = decompile(bridge, sw_name, "")
        doc, _ = lean.specgraph(graph)
        manifest, steps = veyndo.convert(graph)
        extra = {
            "shopware/graph.json": encode(graph.to_json()),
            "shopware/extension.leanui.json": encode(doc),
            "shopware/extension.lean": lean.lean_source(doc).encode(),
            "veyndo/manifest.json": encode(manifest),
            "veyndo/coverage.json": encode({"steps": steps, "errors": veyndo.validate(manifest)}),
        }
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}", owner):
        raise ValueError("invalid extension id")
    return assemble(
        files,
        descriptor,
        rows,
        cards,
        notes,
        extra,
        review,
        graph.to_json() if platform else None,
        None if platform is None else ("app" if platform.key == "shopware-app" else "php-host"),
        key,
        name,
    )


def assemble(files, descriptor, rows, cards, notes, extra, review, graph, compatibility, key, name=None):
    from .module import compile_module

    owner = descriptor["id"]
    module = compile_module(files, descriptor, graph, extra)
    extra["module.json"] = encode(module)
    blobs = {"blobs/" + sha(data): data for data in files.values()}
    index = {p: {"sha256": sha(b), "role": role(p), "size": len(b)} for p, b in files.items()}
    for row in rows:
        effect = row["rule"]["emit"]
        if effect["op"] == "date":
            cards.append(
                {
                    "kind": "checkout",
                    "component": "date",
                    "key": effect["key"],
                    "bindings": ["cart", "order", "mail", "agent"],
                }
            )
    info = {
        "schema": "transcend.package/1",
        "source": descriptor,
        "root": name or owner,
        "files": index,
        "surfaces": cards,
        "behavior": rows,
        "module": {
            "artifact": "module.json",
            "areas": module["areas"],
            "modes": module["modes"],
            "parseErrors": module["parseErrors"],
        },
        "diagnostics": notes,
        "artifacts": {p: sha(b) for p, b in extra.items()},
        "coverage": "authored"
        if descriptor["platform"] == "ucir"
        else ("unresolved" if not compatibility else "partial"),
        "compatibility": compatibility,
    }
    if review is not None:
        info["assistant"] = review
    return seal(info, blobs, extra, key)


def seal(info, blobs, extra, key):
    body = encode(info)
    members = {**blobs, **extra, "manifest.json": body}
    if key is not None:
        members["signature"] = hmac.digest(key, body, "sha256").hex().encode()
    if sum(map(len, members.values())) > LIMIT:
        raise ValueError("capsule exceeds 128 MiB")
    return source.zip_bytes(members)


def unpack(data, key=None):
    members = archive(data)
    body = members.pop("manifest.json")
    sig = members.pop("signature", None)
    if (key is not None or sig is not None) and (
        not key or not sig or not hmac.compare_digest(sig, hmac.digest(key, body, "sha256").hex().encode())
    ):
        raise ValueError("signature required or invalid")
    doc = json.loads(body)
    if doc["schema"] != "transcend.package/1" or body != encode(doc):
        raise ValueError("unknown or noncanonical manifest")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}", doc["source"]["id"]):
        raise ValueError("invalid package id")
    files = {}
    if sum(f["size"] for f in doc["files"].values()) > LIMIT:
        raise ValueError("restored package exceeds size limit")
    expected = dict(doc["artifacts"])
    for p, f in doc["files"].items():
        member = "blobs/" + f["sha256"]
        expected[member] = f["sha256"]
        files[safe(p)] = members[member]
        if len(files[p]) != f["size"]:
            raise ValueError("source size mismatch")
    if expected != {p: sha(b) for p, b in members.items()}:
        raise ValueError("capsule content mismatch")
    return doc, files, {p: members[p] for p in doc["artifacts"]}
