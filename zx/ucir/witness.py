"""Independent, local differential tests for proposed decisions. Never execute submitted PHP."""

import json
import subprocess
import tempfile
from itertools import product
from pathlib import Path

from .link import binary
from .package import encode, sha


def run(rules, requests):
    """Test actual Rust code. Use the same unit contract as the Shopware adapter."""
    plan = encode(
        {"schema": "transcend.plan/1", "tenant": "offline", "policy": "review", "currency": "EUR", "rules": rules}
    )
    wire = b"".join(
        (json.dumps(dict(r, revision=str(i), tenant="offline", currency="EUR")) + "\n").encode()
        for i, r in enumerate(requests)
    )
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "test.json"
        path.write_bytes(plan)
        try:
            raw = subprocess.check_output([binary(), "run", path], input=wire, timeout=12, stderr=subprocess.PIPE)
        except subprocess.CalledProcessError:
            raise ValueError("Rust rejected the plan or reference input") from None
    results = [json.loads(line) for line in raw.splitlines()]
    if len(results) != len(requests) or any(
        row["plan"] != sha(plan) or row["revision"] != str(i) for i, row in enumerate(results)
    ):
        raise ValueError("inconsistent Rust replay")
    return [
        {
            "effects": [{k: v for k, v in p.items() if k not in ("id", "owner")} for p in r["proposals"]],
            "errors": r["errors"],
            "order_fields": r["order_fields"],
        }
        for r in results
    ]


def interpret(program, net, gross):
    local = {}
    effects = []

    def evaluate(expr):
        op, *args = expr
        if op == "net":
            return net
        if op == "tax":
            return gross - net
        if op == "amount":
            return args[0]
        if op == "var":
            if args[0] not in local:
                raise ValueError("unresolved variable")
            return local[args[0]]
        a = evaluate(args[0])
        if op == "not":
            return not a
        if op == "&&":
            return bool(a and evaluate(args[1]))
        if op == "||":
            return bool(a or evaluate(args[1]))
        b = evaluate(args[1])
        if type(a) is not int or type(b) is not int:
            raise ValueError("unsupported implicit coercion")
        return {"+": a + b, "-": a - b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]

    def block(ops):
        for op, *args in ops:
            if op == "return":
                return True
            if op == "if":
                if block(args[1] if evaluate(args[0]) else args[2]):
                    return True
            elif op == "set":
                local[args[0]] = evaluate(args[1])
            elif op == "fee":
                amount = evaluate(args[1])
                if type(amount) is not int or amount <= 0:
                    raise ValueError("unsupported fee amount")
                effects.append({"op": "fee", "net": amount, "tax": args[2], "label": args[0]})
            else:
                raise ValueError("unknown source statement")
        return False

    block(program)
    return {"effects": effects, "errors": [], "order_fields": {}}


def amounts(node):
    if isinstance(node, list):
        if node and node[0] == "amount":
            yield node[1]
        for sub in node:
            yield from amounts(sub)


def grid(rules, program=None):
    """Exercise all pairs around every declared boundary, plus varied customer-independent states."""
    thresholds = {n for r in rules for f, _, n in r["when"] if f in ("gross", "net")}
    thresholds.update(amounts(program))
    prices = {0, 1, 1999, 4202, 4999, 5000, 5500, 10000, 12001, 1000000000}
    for v in thresholds:
        prices.update([max(0, v - 1), v, min(10**12, v + 1)])
    if len(prices) > 48:
        raise ValueError("too many independent cutoffs")
    for n, g in product(sorted(prices), repeat=2):
        if n > g:
            continue
        yield {"items": [{"id": "p", "net": n, "gross": g, "qty": 1, "topseller": False}]}
    for q in sorted(
        {1, 10, 11, 101}
        | {
            x
            for r in rules
            for f, _, v in r["when"]
            if f == "max_quantity"
            for x in (v - 1, v, v + 1)
            if 0 < x <= 4294967295
        }
    ):
        for top in (True, False):
            yield {"items": [{"id": "p", "net": 13400, "gross": 15400, "qty": q, "topseller": top}]}
    for r in rules:
        e = r["emit"]
        if e["op"] == "date":
            for date in ("", "2026-03-19", "2026-03-20", "2026-03-21", "2026-03-23", "2028-02-29"):
                yield {"items": [], "checkout": {"today": "2026-03-20", "fields": {e["key"]: date}}}


def feedback(request, expected, actual):
    """No literal values, user strings, real carts or IDs in repair prompts."""

    def shape(result):
        return {
            "effects": [
                {k: v for k, v in line.items() if k in ("op", "tax", "net", "bps")} for line in result["effects"]
            ],
            "rejections": len(result["errors"]),
            "writes": len(result["order_fields"]),
        }

    item = request["items"][0] if request["items"] else {}
    return {
        "synthetic": {k: item[k] for k in ("net", "gross", "qty", "topseller") if k in item},
        "expected": shape(expected),
        "actual": shape(actual),
        "message": "compare original literal handles as well",
    }


def exercised(rules, samples, observed):
    """Deleting a decision or a predicate must change at least one result in the Rust replay."""
    for i, rule in enumerate(rules):
        if len(rules) > 1 and run(rules[:i] + rules[i + 1 :], samples) == observed:
            return False
        conditions = rule["when"]
        for j in range(len(conditions)):
            mutated = [*rules]
            mutated[i] = {**rule, "when": conditions[:j] + conditions[j + 1 :]}
            if run(mutated, samples) == observed:
                return False
    return True


def evaluate(rules, previous, witness, references):
    """Return admission level, number of cases, and a bounded repair hint."""
    check = []
    if witness:
        if any(f not in ("net", "gross") for r in rules for f, _, _ in r["when"]):
            raise ValueError("source only reads monetary aggregates")
        samples = list(grid(rules, witness))
        truth = [interpret(witness, s["items"][0]["net"], s["items"][0]["gross"]) for s in samples]
        check.append(("source", samples, truth))
    if references:
        check.append(("reference", [c["request"] for c in references], [c["expected"] for c in references]))
    if not check:
        samples = list(grid(rules + previous))
        if not previous:
            run(rules, samples)
            return "proposal", len(samples), None
        check.append(("agreement", samples, run(previous, samples)))
    count = 0
    for level, samples, truth in check:
        observed = run(rules, samples)
        count += len(samples)
        for i, (expected, actual) in enumerate(zip(truth, observed)):
            if encode(expected) != encode(actual):
                # External examples stay local. Holdouts are never used as repair prompts.
                if level == "reference":
                    if references[i]["holdout"]:
                        return "holdout_failed", count, None
                    return (
                        "mismatch",
                        count,
                        {"message": "local reference disagrees, recheck all conditions and effects"},
                    )
                return "mismatch", count, feedback(samples[i], expected, actual)
        if level != "agreement" and (
            len({encode(x) for x in truth}) < 2 or not exercised(rules, samples, observed)
        ):
            return "insufficient_coverage", count, None
    return "+".join(c[0] for c in check), count, None
