"""Compare static lowering with optional live compilation on equivalent PHP rewrites.
Only the repository's original, trusted fixture probes are executed. No model or target PHP is run.
"""

import argparse
import getpass
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from ucir_parity import ROOT, probe

from zx.ucir import assistant, openai_api, package, witness

# Invert the operands of comparisons of already defined numbers. Keep the same strictness.
REWRITES = [
    (
        "woocommerce/wc-smart-fees",
        "wc-smart-fees.php",
        "$subtotal >= $threshold",
        "$threshold <= $subtotal",
        "add_small_order_fee",
        "Small order fee",
    ),
    (
        "magento/Acme_MinimumOrder",
        "Helper/Config.php",
        "(float) $quote->getBaseSubtotal() < $this->minimum()",
        "$this->minimum() > (float) $quote->getBaseSubtotal()",
        "collect",
        "Minimum order surcharge",
    ),
    (
        "ZxCartRule",
        "src/Cart/ThresholdDiscountProcessor.php",
        "$goods->getPrices()->sum()->getTotalPrice() < $threshold",
        "$threshold > $goods->getPrices()->sum()->getTotalPrice()",
        "process",
        "Volume discount",
    ),
]


def projections(cases, owner, label):
    for i, c in enumerate(cases):
        cart = c["cart"]
        item = {
            "id": "p1",
            "net": cart["base_subtotal_net"],
            "gross": cart["goods_gross"],
            "qty": 1,
            "topseller": not cart["eligible_count"],
        }
        lines = [
            dict({k: v for k, v in x.items() if k != "owner"}, label=label)
            for x in c["expected"]
            if x["owner"] == owner
        ]
        yield {
            "request": {"items": [item]},
            "expected": {"effects": lines, "errors": [], "order_fields": {}},
            "holdout": i % 3 == 1,
        }


def score(rules, cases):
    observed = (
        witness.run(rules, [c["request"] for c in cases])
        if rules
        else [{"effects": [], "errors": [], "order_fields": {}} for _ in cases]
    )
    return sum(a == c["expected"] for a, c in zip(observed, cases))


def measure(folder, spec, cases, client):
    name, file, before, after, method, label = spec
    path = folder / Path(name).name
    original = ROOT / "tests/fixtures" / name
    shutil.copytree(original, path)
    source = path / file
    code = source.read_text()
    if code.count(before) != 1:
        raise ValueError("fixture changed")
    source.write_text(code.replace(before, after))
    preview = json.loads(package.capsule(path, assistant={"preview": True}))
    (mid,) = [k for k in preview["eligible"] if preview["methods"][k]["name"].endswith("::" + method)]
    traces = list(projections(cases, path.name, label))
    blind = traces[2::3]
    refs = {"fingerprint": preview["fingerprint"], "cases": {mid: [t for i, t in enumerate(traces) if i % 3 != 2]}}
    assistant.references(refs, preview["fingerprint"], [mid])

    def rules(doc):
        return [r["rule"] for r in doc["behavior"] if r["evidence"]["method"] == method]

    control = rules(package.unpack(package.capsule(original))[0])
    if not control or score(control, traces) != len(traces):
        raise ValueError("PHP reference and original projection differ")
    base = rules(package.unpack(package.capsule(path))[0])
    result = {
        "platform": preview["platform"],
        "entry": mid,
        "unseen": len(blind),
        "static_matches": score(base, blind),
        "static_rules": len(base),
        "control_matches": len(traces),
    }
    if client:
        blob = package.capsule(
            path, assistant={"client": client, "reference": refs, "targets": [mid], "rounds": 6}
        )
        doc = package.unpack(blob)[0]
        ai = doc["assistant"]
        result.update(
            status=ai["entries"][0]["status"],
            agent_matches=score(rules(doc), blind),
            agent_rules=len(rules(doc)),
            calls=ai["calls"],
            usage=ai["usage"],
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="send masked fixture methods to OpenAI, up to 18 calls"
    )
    parser.add_argument("--ask-key", action="store_true")
    parser.add_argument("--model", default=os.getenv("ZX_OPENAI_MODEL", assistant.DEFAULT_MODEL))
    args = parser.parse_args()
    if args.ask_key and (not args.live or not sys.stdin.isatty()):
        parser.error("--ask-key requires --live and an interactive terminal")
    if not __debug__:
        parser.error("run without -O")
    key = os.environ.pop("OPENAI_API_KEY", None)
    if args.ask_key:
        key = getpass.getpass("OpenAI API key: ")
    clients = [openai_api.Responses(key, args.model, 6) if args.live else None for _ in REWRITES]
    cases = probe(ROOT)["cases"]
    with tempfile.TemporaryDirectory() as tmp:
        results = [measure(Path(tmp), spec, cases, client) for spec, client in zip(REWRITES, clients)]
    print(json.dumps({"model": args.model if args.live else None, "results": results}, indent=2))
    if args.live and any(r["status"] != "verified_cases" or r["agent_matches"] != r["unseen"] for r in results):
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except openai_api.ApiFailure as err:
        sys.exit(str(err))
