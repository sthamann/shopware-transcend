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
    from . import convert, verify_release

    from ..apps import cli as app_cli

    app_cli.register(sub)
    verify_release.register(sub)
    convert.register(sub)
    p = sub.add_parser("ucir", help="compile portable extension packages and link a reviewed decision plan")
    p.set_defaults(fn=command)
    actions = p.add_subparsers(dest="action", required=True)
    for action in ("pack", "ai-preview", "inspect", "restore", "link", "host"):
        s = actions.add_parser(action)
        s.add_argument("sources", nargs="+" if action == "link" else 1)
        if action not in ("inspect", "ai-preview"):
            s.add_argument("-o", "--out", type=Path, required=True)
        if action in ("pack", "ai-preview"):
            s.add_argument("--settings", type=Path, help="known source option overrides as JSON")
        if action == "pack":
            s.add_argument(
                "--openai", action="store_true", help="send selected masked AST views to OpenAI at build time"
            )
            s.add_argument("--ask-key", action="store_true", help="read OpenAI API key without echo on a terminal")
            s.add_argument("--ai-model")
            s.add_argument(
                "--ai-calls", type=int, help="HTTP request budget per package, including retries (default 8)"
            )
            s.add_argument("--ai-rounds", type=int, help="maximum steps per entry (default 3)")
            s.add_argument(
                "--ai-target", action="append", help="restrict to method ID from ai-preview (repeatable)"
            )
            s.add_argument("--ai-reference", type=Path, help="source-bound offline verification cases")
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
        if a.action == "ai-preview":
            print(
                capsule(
                    first, json.loads(a.settings.read_bytes()) if a.settings else None, assistant={"preview": True}
                ).decode()
            )
            return 0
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
            ai = None
            if a.openai:
                from .assistant import DEFAULT_MODEL
                from .openai_api import Responses

                secret = os.getenv("OPENAI_API_KEY")
                if a.ask_key:
                    if not sys.stdin.isatty():
                        raise ValueError("--ask-key requires an interactive terminal")
                    import getpass

                    secret = getpass.getpass("OpenAI API key: ")
                model = a.ai_model or os.getenv("ZX_OPENAI_MODEL", DEFAULT_MODEL)
                ai = {
                    "client": Responses(secret, model, a.ai_calls if a.ai_calls is not None else 8),
                    "targets": a.ai_target,
                    "rounds": a.ai_rounds if a.ai_rounds is not None else 3,
                    "reference": json.loads(a.ai_reference.read_bytes()) if a.ai_reference else None,
                }
            elif a.ask_key or any(k.startswith("ai_") and v is not None for k, v in vars(a).items()):
                raise ValueError("agent options require --openai")
            # Keep the credential out of the parser and verifier child processes.
            environment_key = os.environ.pop("OPENAI_API_KEY", None) if ai else None
            try:
                blob = capsule(
                    first, json.loads(a.settings.read_bytes()) if a.settings else None, key, assistant=ai
                )
            finally:
                if environment_key is not None:
                    os.environ["OPENAI_API_KEY"] = environment_key
            doc = unpack(blob, key)[0]
            if ai:
                review = doc["assistant"]
                print(f"OpenAI {review['model']}: {review['calls']} calls, {review['unvisited']} unvisited")
                for event in review["entries"]:
                    print(f"  {event['entry']} {event['status']} ({event.get('cases', 0)} comparisons)")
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
