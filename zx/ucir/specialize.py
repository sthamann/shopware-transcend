"""Replace a reviewed pure dependency with a bounded expression and replay all callers."""

import json
import os
import tempfile
from pathlib import Path

from . import application, infer, package
from .assistant import DEFAULT_MODEL
from .openai_api import Responses


def register(sub):
    p = sub.add_parser(
        "specialize",
        help="infer a reviewed pure import from recorded transactions and verify the whole application",
    )
    p.add_argument("release", type=Path)
    p.add_argument("recordings", type=Path)
    p.add_argument("--sha256", required=True)
    p.add_argument("--offline", action="store_true", help="try a local integer affine expression without network access")
    p.add_argument("--ai-model", default=os.getenv("ZX_OPENAI_MODEL", DEFAULT_MODEL))
    p.add_argument("-o", "--out", required=True, type=Path)
    p.set_defaults(fn=command)


def specialize(root, pin, recordings, client):
    path = root / "application.json"
    image = path.read_bytes()
    if package.sha(image) != pin or recordings.get("pin") != pin:
        raise ValueError("untrusted application revision")
    app = json.loads(image)
    owner = recordings["owner"]
    symbol = recordings["symbol"]
    pkg = app["packages"][owner]
    if recordings.get("pure") is not True or not symbol.startswith(
        ("function:", "method:", "static:", "js:function:", "js:method:")
    ):
        raise ValueError("only reviewed, pure computations can be specialized")
    samples = recordings["samples"]
    if not isinstance(samples, list) or not 4 <= len(samples) <= 32 or len(application.compact(samples)) > 384000:
        raise ValueError("provide 4 to 32 recorded transactions")
    examples = []
    originals = []
    frames = []
    for sample in samples:
        frame = sample["transaction"]
        reply = application.dispatch(path, frame)
        if reply["status"] != "committed":
            raise ValueError("original transaction did not commit")
        remaining = []
        matched = 0
        for answer in frame["answers"]:
            call = answer["call"]
            if call["owner"] != owner or call["symbol"] != symbol:
                remaining.append(answer)
                continue
            if "result" not in answer:
                raise ValueError("expected a value, not an exception")
            matched += 1
            examples.append(
                {
                    "args": {f"arg{i}": v for i, v in enumerate(call["args"])},
                    "expected": answer["result"],
                    "holdout": sample["holdout"],
                }
            )
        if matched != 1:
            raise ValueError("provide exactly one selected call per transaction")
        frames.append(dict(frame, answers=remaining))
        originals.append({k: reply[k] for k in ("values", "state", "effects")})
    digest = pkg["source"]
    trace = {"source": digest, "schema": "transcend.observations/1", "entries": {"candidate": examples}}
    model, review = infer.learn({"id": owner, "sourceDigest": digest}, trace, client)
    evidence = review["entries"]["candidate"]
    report = {
        "schema": "transcend.specialization/1",
        "base": pin,
        "owner": owner,
        "symbol": symbol,
        "model": client.model,
        "calls": client.calls,
        "recordings": package.sha(application.compact(recordings)),
        "evidence": evidence,
        "status": evidence["status"],
    }
    if evidence["status"] != "matched_cases":
        return report, {}
    key = "learned:" + report["recordings"][:24]
    proc = model["procedures"]["candidate"]
    if key in pkg["module"]["procedures"] or symbol in pkg.get("providers", {}):
        raise ValueError("provider already bound")
    pkg["module"]["procedures"][key] = proc
    pkg.setdefault("providers", {})[symbol] = {
        "owner": owner,
        "entry": key,
        "inputs": ["/" + k[3:] for k in proc["params"]],
    }
    candidate = application.compact(app)
    if len(candidate) > 64 << 20:
        raise ValueError("image budget exceeded")
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "application.json"
        target.write_bytes(candidate)
        for frame, original in zip(frames, originals, strict=True):
            result = application.dispatch(target, frame)
            if (
                result["status"] != "committed"
                or not any(t["entry"] == key for t in result["trace"])
                or application.compact(original) != application.compact({k: result[k] for k in original})
            ):
                report["status"] = "transaction_mismatch"
                return report, {}
    report.update(pin=package.sha(candidate), status="matched_transactions", entry=key, replayed=len(frames))
    # Export an isolated candidate only. No overwrite of a reviewed build or automatic enablement.
    registry = {
        "tenant": app["tenant"],
        "pin": report["pin"],
        "bindings": app["events"],
        "routes": [
            {"provider": route["owner"]}
            for pkg in app["packages"].values()
            for route in pkg.get("providers", {}).values()
        ],
    }
    adapter = application.plugin(root, candidate, registry)
    report["plugin"] = package.sha(adapter)
    return report, {
        "application.json": candidate,
        "ZxApplication.zip": adapter,
        "evidence.json": package.encode(report),
    }


def command(args):
    key = os.environ.pop("OPENAI_API_KEY", None)
    try:
        if args.out.exists():
            raise ValueError("use a new output directory")
        recordings = json.loads(args.recordings.read_bytes())
        from ..apps.offline import Affine

        client = Affine() if args.offline else Responses(key, args.ai_model, 3)
        report, artifacts = specialize(args.release, args.sha256, recordings, client)
        print(package.encode(report).decode())
        if not artifacts:
            return 2
        args.out.mkdir(parents=True)
        for name, value in artifacts.items():
            (args.out / name).write_bytes(value)
        return 0
    finally:
        if key is not None:
            os.environ["OPENAI_API_KEY"] = key
