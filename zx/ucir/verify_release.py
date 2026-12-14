"""Verify complete releases using independent consumers, without executing extension code."""

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

from .. import logic
from . import application, interface, link, linkage, package
from .package import safe, sha


def register(sub):
    p = sub.add_parser("verify-release", help="verify a complete conversion and check generated PHP syntax")
    p.add_argument("directory", type=Path)
    p.add_argument("--sha256", help="trusted SHA256 printed during conversion")
    p.set_defaults(fn=command)


def rebind(directory, root, modules, hosted=False):
    from .virtualize import bind

    original = "host.zip" if hosted else "shopware.zip"
    variant = "virtualized-host.zip" if hosted else "virtualized.zip"
    prefix = root + "/"
    files = package.archive((directory / original).read_bytes())
    if not all(name.startswith(prefix) for name in files):
        raise ValueError("unexpected archive root")
    bridge = {name[len(prefix) :]: data for name, data in files.items()}
    for module, meta in modules:
        bound = bind(module, bridge)
        if not bound or meta != bound[1]:
            raise ValueError("inconsistent binding metadata")
        bridge = bound[0]
    if package.archive((directory / variant).read_bytes()) != {prefix + p: v for p, v in bridge.items()}:
        raise ValueError("generated archive binding mismatch")


def verify(directory, pin=None, key=None, *, portable=False):
    raw = (directory / "release.json").read_bytes()
    if pin and pin != sha(raw):
        raise ValueError("wrong release digest")
    index = json.loads(raw)
    if index["schema"] != "transcend.release/1":
        raise ValueError("unsupported release")
    entries = list(directory.rglob("*"))
    if any(f.is_symlink() for f in entries):
        raise ValueError("unexpected symlink")
    actual = {p.relative_to(directory).as_posix(): sha(p.read_bytes()) for p in entries if p.is_file()}
    actual.pop("release.json")
    if actual != index["files"]:
        raise ValueError("release files changed")
    checked = set()
    counts = {
        "extensions": 0,
        "files": 0,
        "archives": 0,
        "uniquePhp": 0,
        "schemaErrors": 0,
        "failures": len(index["failed"]),
    }
    modules = {}
    for r in index["extensions"]:
        owner = safe(r["id"])
        base = directory / "extensions" / owner
        doc, files, extra = package.unpack((base / "extension.ucir").read_bytes(), key)
        if doc["source"]["id"] != owner or (base / "module.json").read_bytes() != extra["module.json"]:
            raise ValueError("module and package disagree")
        module = json.loads(extra["module.json"])
        if {n["path"]: n["sha256"] for n in module["files"].values()} != {p: sha(b) for p, b in files.items()}:
            raise ValueError("missing or changed source file")
        if (base / "manifest.json").read_bytes() != package.encode(doc) or json.loads(
            (base / "report.json").read_bytes()
        ) != r:
            raise ValueError("stale manifest or report")
        subprocess.run([link.binary(), "invoke", base / "module.json"], input=b"", check=True, timeout=30)
        if "interface" in r:
            ui = interface.build(module, extra, files, doc)
            if r["interface"] != interface.counts(ui) or any((base / k).read_bytes() != v for k, v in ui.items()):
                raise ValueError("interface projection changed")
            subprocess.run(
                [link.binary(), "invoke", base / "interface.module.json"], input=b"", check=True, timeout=30
            )
        if "linkage" in r:
            module, contract = linkage.project(module, extra, files)
            linked = base / "linked.module.json"
            if (
                linked.read_bytes() != package.encode(module)
                or (base / "contract.json").read_bytes() != package.encode(contract)
                or r["linkage"] != contract["summary"]
            ):
                raise ValueError("inconsistent linked program or contract")
            subprocess.run([link.binary(), "invoke", linked], input=b"", check=True, timeout=30)
        modules[owner] = module
        if r.get("virtualized"):
            rebind(base, r["installRoot"], [(module, r["virtualized"])])
        worker = r.get("hosted", {})
        if worker.get("virtualized"):
            rebind(base / "hosted", worker["app"], [(module, worker["virtualized"])], hosted=True)
        if r.get("inferred"):
            path = base / "inferred.module.json"
            executable = json.loads(path.read_bytes())
            proof = json.loads((base / "inference.json").read_bytes())
            if (
                executable["sourceDigest"] != module["sourceDigest"]
                or set(executable["procedures"]) != set(r["inferred"])
                or any(proof["entries"][k]["status"] != "matched_cases" for k in r["inferred"])
            ):
                raise ValueError("inconsistent observation module")
            subprocess.run([link.binary(), "invoke", path], input=b"", check=True, timeout=30)
        counts["extensions"] += 1
        counts["files"] += len(files)
        counts["schemaErrors"] += sum(
            len(x.get("schemas", {}).get("errors", [])) for x in (r, r.get("hosted", {}))
        )
        if (r["target"] == "unresolved" and not portable) or r.get("hostFailed") or r["parseErrors"]:
            counts["failures"] += 1
        if r["target"] in ("app", "plugin"):
            native = package.archive((base / "shopware.zip").read_bytes())
            if native != {r["installRoot"] + "/" + p: data for p, data in files.items()}:
                raise ValueError("native source mismatch")
    if "application" in index:
        catalog = json.loads((directory / "catalog.json").read_bytes())
        products, summary = application.assemble(
            directory, index["extensions"], key, catalog["tenant"], catalog["routes"]
        )
        if "profile.json" in index["files"]:
            from ..apps import catalog as profiles
            products["profile.json"] = profiles.project(directory, index["extensions"], key, products)
        if summary != index["application"] or any(
            (directory / k).read_bytes() != data for k, data in products.items()
        ):
            raise ValueError("application or event registry changed")
        subprocess.run(
            [link.binary(), "dispatch", directory / "application.json"], input=b"", check=True, timeout=30
        )
    if "bundle" in index:
        bundle = index["bundle"]
        folder = directory / "bundle"
        counts["schemaErrors"] += len(bundle["schemas"]["errors"])
        if json.loads((folder / "bundle.json").read_bytes()) != bundle:
            raise ValueError("stale bundle description")
        members = [(modules[k], v["virtualized"]) for k, v in bundle["members"].items() if "virtualized" in v]
        if members:
            rebind(folder, bundle["installRoot"], members)
    # The portable artifact ships only the generated adapter. Original distributions,
    # including PHPStan stubs, stay inert inside optional source capsules.
    archives = [directory / "ZxApplication.zip"] if portable else sorted(directory.rglob("*.zip"))
    for path in archives:
        members = package.archive(path.read_bytes())
        counts["archives"] += 1
        for member, data in members.items():
            if not member.endswith(".php") or sha(data) in checked:
                continue
            checked.add(sha(data))
            result = subprocess.run(
                [logic.php_binary(), "-n", "-l"], input=data, capture_output=True, timeout=15, check=False
            )
            if result.returncode:
                raise ValueError(f"PHP syntax error in {path.name} / {member}")
    counts["uniquePhp"] = len(checked)
    plan = directory / "rust/plan.json"
    if plan.exists():
        digest = subprocess.check_output([link.binary(), "check", plan], text=True, timeout=45).strip()
        if digest != sha(plan.read_bytes()):
            raise ValueError("linked plan mismatch")
    return counts


def command(a):
    try:
        stats = verify(a.directory, a.sha256, os.getenv("ZX_UCIR_KEY", "").encode() or None)
        print(json.dumps(stats))
        return 2 if stats["failures"] or stats["schemaErrors"] else 0
    except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile, subprocess.SubprocessError) as e:
        print("verify-release:", e, file=sys.stderr)
        return 2
