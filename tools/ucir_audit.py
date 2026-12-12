"""Audit packages without starting the guest, installing it or contacting external APIs."""

import argparse
import collections
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zx.ucir import convert, link, package, replay


def audit(src):
    """Report one independent distribution, including all failed and suspended frames."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d) / "out"
        result = convert.convert([src], root)
        if result["failed"] or len(result["extensions"]) != 1:
            raise ValueError(f"Expected one independent extension. {result['failed']!r}")
        row = result["extensions"][0]
        base = root / "extensions" / row["id"]
        _, restored, _ = package.unpack((base / "extension.ucir").read_bytes())
        if package.inputs(src)[1] != restored:
            raise ValueError("input mismatch after restoring capsule")
        target = base / "linked.module.json"
        subprocess.run([link.binary(), "invoke", target], input=b"", timeout=20, check=True)
        module = json.loads(target.read_bytes())
        requirements = json.loads((base / "contract.json").read_bytes())["methods"]
        cases = [
            {"entry": k, "answers": [], "args": {}}
            for k, p in module["procedures"].items()
            if p.get("public")
            and p.get("body")
            and not p["params"]
            and module["files"][p["file"]]["area"] not in ("tests", "dependencies")
        ]
        outcomes = collections.Counter()
        state = collections.Counter()
        for start in range(0, len(cases), 32):
            batch = cases[start : start + 32]
            for step, reply in zip(batch, replay.batch(module, batch), strict=True):
                status = reply["status"]
                outcomes[status] += 1
                if requirements[step["entry"]]["state"]:
                    state[status] += 1
        return {
            "id": row["id"],
            "platform": row["platform"],
            "files": row["files"],
            "source": row["source"],
            "target": row["target"],
            "roundtrip": True,
            "vmLoaded": True,
            "programs": row["linkage"],
            "interface": row["interface"],
            "syntaxErrors": len(row["parseErrors"]),
            "declarationDiagnostics": len(row["declarationDiagnostics"]),
            "skipped": len(row["skipped"]),
            "frames": len(cases),
            "outcomes": dict(outcomes),
            "receiverSubset": dict(state),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+")
    failed = False
    for path in parser.parse_args().paths:
        try:
            row = audit(path)
            failed |= bool(row["syntaxErrors"] or row["skipped"])
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            row = {"id": path.name, "checkFailed": type(exc).__name__, "reason": str(exc)[:240]}
            failed = True
        print(json.dumps(row, sort_keys=True), flush=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
