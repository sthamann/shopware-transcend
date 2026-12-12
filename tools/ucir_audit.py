"""Audit packages without starting the guest, installing it or contacting external APIs."""

import argparse
import collections
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zx.ucir import application, convert, link, package, replay


def check_views(root, owner):
    """Run each fragment twice with the same snapshot. No external bindings or JS."""
    base = root / "extensions" / owner
    views = json.loads((base / "interface.json").read_bytes())["templates"]
    module = json.loads((base / "interface.module.json").read_bytes())
    counts = collections.Counter()
    for view in views:
        if "entry" not in view:
            counts["requiresHost"] += 1
            continue
        entry = view["entry"]
        args = {"context": view["sample"]}
        direct = replay.invoke(module, entry, args, [])
        step = {"entry": entry, "owner": owner, "args": args}
        tx = application.dispatch(root / "application.json", {"tenant": "demo", "steps": [step]})
        if direct["status"] != "returned" or tx["status"] != "committed":
            counts["failed"] += 1
        elif not isinstance(direct["value"], list) or package.encode(tx["values"]) != package.encode(
            [direct["value"]]
        ):
            counts["mismatch"] += 1
        else:
            counts["matched"] += 1
    return dict(counts)


def audit(src, save=None, compare=None):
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
        keys = {}
        for case in cases:
            proc = module["procedures"][case["entry"]]
            keys[case["entry"]] = package.sha(
                package.encode([module["files"][proc["file"]]["path"], proc["range"], proc["symbol"]])
            )
        if len(set(keys.values())) != len(keys):
            raise ValueError("ambiguous frame identity")
        if save is not None:
            save.mkdir(parents=True, exist_ok=True)
            (save / (row["source"] + ".json")).write_bytes(package.encode(sorted(keys.values())))
        previous = None
        if compare is not None:
            previous = set(json.loads((compare / (row["source"] + ".json")).read_bytes()))
            if not previous.issubset(keys.values()):
                raise ValueError("baseline frame is no longer available")
        paired = collections.Counter()
        misses = collections.Counter()
        outcomes = collections.Counter()
        state = collections.Counter()
        for start in range(0, len(cases), 32):
            batch = cases[start : start + 32]
            for step, reply in zip(batch, replay.batch(module, batch), strict=True):
                status = reply["status"]
                outcomes[status] += 1
                if requirements[step["entry"]]["state"]:
                    state[status] += 1
        commands = b"".join(
            json.dumps({"tenant": "demo", "steps": [{"entry": step["entry"], "owner": row["id"]}]}).encode()
            + b"\n"
            for step in cases
        )
        stream = subprocess.run(
            [link.binary(), "dispatch", root / "application.json"],
            input=commands,
            capture_output=True,
            timeout=60,
            check=True,
        )
        actions = collections.Counter()
        transitions = collections.Counter()
        for case, line in zip(cases, stream.stdout.splitlines(), strict=True):
            reply = json.loads(line)
            status = reply["status"]
            if status == "import" and reply["call"]["symbol"] == "receiver.field":
                status = "needsField"
            if status == "import":
                misses[reply["call"]["symbol"]] += 1
            if previous is not None and keys[case["entry"]] in previous:
                paired[status] += 1
            actions[status] += 1
            if requirements[case["entry"]]["state"]:
                transitions[status] += 1
        info = result["application"]
        return {
            "application": {
                **{k: info[k] for k in ("exports", "events", "listeners", "services", "unresolved", "pin")},
                "outcomes": dict(actions),
                "receiverSubset": dict(transitions),
                "topImports": misses.most_common(10),
                **({"baselineFrames": dict(paired)} if previous is not None else {}),
            },
            "id": row["id"],
            "platform": row["platform"],
            "files": row["files"],
            "source": row["source"],
            "target": row["target"],
            "roundtrip": True,
            "vmLoaded": True,
            "programs": row["linkage"],
            "interface": row["interface"],
            "views": check_views(root, row["id"]),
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
    parser.add_argument("--save-frames", type=Path)
    parser.add_argument("--compare-frames", type=Path)
    args = parser.parse_args()
    if args.save_frames and args.compare_frames:
        parser.error("Choose either --save-frames or --compare-frames")
    failed = False
    for path in args.paths:
        try:
            row = audit(path, args.save_frames, args.compare_frames)
            failed |= bool(row["syntaxErrors"] or row["skipped"])
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            row = {"id": path.name, "checkFailed": type(exc).__name__, "reason": str(exc)[:240]}
            failed = True
        print(json.dumps(row, sort_keys=True), flush=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
