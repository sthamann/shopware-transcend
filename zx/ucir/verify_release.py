"""Verify complete releases using independent consumers, without executing extension code."""

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

from .. import logic
from . import link, package
from .package import safe, sha


def register(sub):
    p = sub.add_parser("verify-release", help="verify a complete conversion and check generated PHP syntax")
    p.add_argument("directory", type=Path)
    p.add_argument("--sha256", help="trusted SHA256 printed during conversion")
    p.set_defaults(fn=command)


def verify(directory, pin=None, key=None):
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
        counts["extensions"] += 1
        counts["files"] += len(files)
        counts["schemaErrors"] += sum(
            len(x.get("schemas", {}).get("errors", [])) for x in (r, r.get("hosted", {}))
        )
        if r["target"] == "unresolved" or r.get("hostFailed") or r["parseErrors"]:
            counts["failures"] += 1
        if r["target"] in ("app", "plugin"):
            native = package.archive((base / "shopware.zip").read_bytes())
            if native != {r["installRoot"] + "/" + p: data for p, data in files.items()}:
                raise ValueError("native source mismatch")
    for path in sorted(directory.rglob("*.zip")):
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
