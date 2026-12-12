"""UCIR toolchain. Capsules are private build inputs. Ship only a reviewed slice."""

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

from .link import build
from .package import capsule, encode, source, unpack


def register(sub):
    p = sub.add_parser("ucir", help="compile portable extension packages and link a reviewed decision plan")
    p.set_defaults(fn=command)
    actions = p.add_subparsers(dest="action", required=True)
    for action in ("pack", "inspect", "restore", "link", "host"):
        s = actions.add_parser(action)
        s.add_argument("sources", nargs="+" if action == "link" else 1)
        if action != "inspect":
            s.add_argument("-o", "--out", type=Path, required=True)
        if action == "pack":
            s.add_argument("--settings", type=Path, help="known source option overrides as JSON")
        if action == "host":
            s.add_argument("--url", required=True)
        if action == "link":
            s.add_argument("--tenant", required=True)
            s.add_argument("--edits", type=Path)
            s.add_argument("--policy", choices=("review", "stack"), default="review")


def command(a):
    try:
        key = os.environ.get("ZX_UCIR_KEY")
        if key is not None and len(key.encode()) < 32:
            raise ValueError("use at least 32 bytes of random key material")
        key = key.encode() if key else None
        first = Path(a.sources[0])
        if a.action == "inspect":
            print(encode(unpack(first.read_bytes(), key)[0]).decode())
            return 0
        if a.out.exists():
            raise ValueError("output exists; use a new versioned path")
        a.out.parent.mkdir(parents=True, exist_ok=True)
        if a.action == "link":
            outputs = build(
                [Path(p).read_bytes() for p in a.sources],
                a.tenant,
                a.policy,
                key,
                json.loads(a.edits.read_bytes()) if a.edits else None,
            )
            a.out.mkdir(mode=0o700)
            for name, data in outputs.items():
                (a.out / name).write_bytes(data)
            report = json.loads(outputs["report.json"])
            print(
                f"review only: {len(report['evidence'])} decisions, {len(report['potentialOverlaps'])} overlap groups"
            )
            print("ZX_UCIR_PLAN=" + report["plan"])
            return 0
        if a.action == "pack":
            blob = capsule(first, json.loads(a.settings.read_bytes()) if a.settings else None, key)
            doc = unpack(blob, key)[0]
            print(
                f"{doc['source']['id']}: {len(doc['files'])} files, {len(doc['behavior'])} decisions, {doc['coverage']}"
            )
        else:
            doc, files, _ = unpack(first.read_bytes(), key)
            blob = source.zip_bytes(files)
            if a.action == "host":
                import tempfile

                from ..cli import main

                if doc["compatibility"] != "php-host":
                    raise ValueError("no PHP host target for this source")
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp, "source.zip")
                    path.write_bytes(source.zip_bytes(files, doc["source"]["id"]))
                    return main(["host", str(path), "--url", a.url, "-o", str(a.out)])
        with os.fdopen(os.open(a.out, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as target:
            target.write(blob)
        return 0
    except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile, subprocess.SubprocessError) as err:
        print(f"ucir: {err}", file=sys.stderr)
        return 2
