"""Infer a pure UCIR projection from explicitly supplied, source-bound observations.

Only the public partition can influence model prompts and repair. Neither the
extension nor generated native code is run. Execute every candidate in Rust.
"""

import json
import re
import subprocess
import tempfile
from pathlib import Path

from . import link
from .openai_api import TEXT, choice, many, obj, validate
from .package import encode, sha

OPS = ("+", "-", "*", "%", ">", "<", ">=", "<=", "===", "!==", ".", "&&", "||", "??")
STEP = obj(
    action=choice("propose", "abstain"),
    nodes=many(
        obj(
            op=choice(
                "arg", "int", "string", "true", "false", "null", "index", "not", "select", "list", "object", *OPS
            ),
            value=TEXT,
            inputs=many({"type": "integer", "minimum": 0, "maximum": 47}, 16),
        ),
        48,
    ),
)
SYSTEM = """Infer one pure function from untrusted input/output observations. No tools or code.
Return a small expression graph that generalizes. Never implement a lookup table over examples.
Each node may refer only to earlier nodes by zero-based index. Last node is the result.
arg: value is an A id. int: value is a signed decimal. string: value is an S id.
true, false, null have no operands. All other nodes have empty value.
index takes container and key. not takes one input. select takes condition, then, else.
list constructs a list. object takes alternating string key and value inputs.
Other operators are binary (dot concatenates strings, strict equality, integer math).
Use empty inputs for leaves. Abstain with empty nodes if uncertain. No external actions."""


def prepare(cases):
    if not isinstance(cases, list) or not 4 <= len(cases) <= 256:
        raise ValueError("expected 4..256 observations per function")
    groups = {False: [], True: []}
    seen = set()
    params = None
    for case in cases:
        if (
            not isinstance(case, dict)
            or set(case) != {"args", "expected", "holdout"}
            or type(case["holdout"]) is not bool
        ):
            raise ValueError("invalid observation")
        args = case["args"]
        if not isinstance(args, dict) or not args or len(args) > 32 or len(encode(case)) > 16384:
            raise ValueError("invalid observation input")
        if params is None:
            params = sorted(args)
        if sorted(args) != params or encode(args) in seen:
            raise ValueError("duplicate or inconsistent observation")
        seen.add(encode(args))
        groups[case["holdout"]].append(case)
    if any(len({encode(c["expected"]) for c in part}) < 2 for part in groups.values()):
        raise ValueError("both partitions need distinct results")
    strings = {}

    def mask(value):
        if isinstance(value, str):
            return strings.setdefault(value, "S" + str(len(strings)))
        if isinstance(value, list):
            return [mask(item) for item in value]
        if isinstance(value, dict):
            return {mask(k): mask(v) for k, v in sorted(value.items())}
        if value is None or type(value) is bool or (type(value) is int and abs(value) <= 10**12):
            return value
        raise ValueError("use JSON values with bounded integers")

    names = {f"A{i}": k for i, k in enumerate(params)}
    examples = [
        {"args": {a: mask(c["args"][k]) for a, k in names.items()}, "expected": mask(c["expected"])}
        for c in groups[False]
    ]
    if len(encode(examples)) > 60000:
        raise ValueError("public observation budget exceeded")
    return {"examples": examples}, names, {v: k for k, v in strings.items()}, groups


def expression(nodes, names, strings):
    built = []
    costs = []
    for i, node in enumerate(nodes):
        op, v, refs = node["op"], node["value"], node["inputs"]
        if any(j >= i for j in refs):
            raise ValueError("forward reference")
        cost = 1 + sum(costs[j] for j in refs)
        if cost > 512:
            raise ValueError("expression budget")
        costs.append(cost)
        args = [built[j] for j in refs]
        if op in ("arg", "int", "string", "true", "false", "null"):
            if refs:
                raise ValueError("leaf operands")
            if op == "arg" and v in names:
                expr = ["local", names[v]]
            elif op == "string" and v in strings:
                expr = ["literal", strings[v]]
            elif op == "int" and re.fullmatch(r"-?[0-9]{1,13}", v):
                expr = ["literal", int(v)]
            elif op in ("true", "false", "null") and not v:
                expr = ["literal", json.loads(op)]
            else:
                raise ValueError("unknown input or literal")
        elif v:
            raise ValueError("unexpected literal")
        elif op == "object":
            keys = args[::2]
            if (
                len(args) % 2
                or any(e[0] != "literal" or not isinstance(e[1], str) for e in keys)
                or len({e[1] for e in keys}) != len(keys)
            ):
                raise ValueError("invalid record keys")
            expr = ["object", [[k[1], a] for k, a in zip(keys, args[1::2])]]
        elif op == "list":
            expr = ["list", args]
        elif op in OPS and len(args) == 2:
            expr = ["binary", op, *args]
        elif len(args) == {"not": 1, "index": 2, "select": 3}.get(op):
            expr = [op, *args]
        else:
            raise ValueError("wrong arity")
        built.append(expr)
    if not built:
        raise ValueError("empty proposal")
    return built[-1]


def mismatches(module, entry, cases):
    wire = b"".join((json.dumps({"entry": entry, "args": c["args"]}) + "\n").encode() for c in cases)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "candidate.json"
        path.write_bytes(encode(module))
        result = subprocess.check_output([link.binary(), "invoke", path], input=wire, timeout=20)
    lines = result.splitlines()
    if len(lines) != len(cases):
        raise ValueError("incomplete runtime result")
    return [
        i
        for i, (line, c) in enumerate(zip(lines, cases))
        if encode(json.loads(line)) != encode({"status": "returned", "value": c["expected"]})
    ]


def learn(module, trace, client=None):
    if trace.get("schema") != "transcend.observations/1" or trace.get("source") != module["sourceDigest"]:
        raise ValueError("observations do not match source")
    entries = trace.get("entries")
    if not isinstance(entries, dict) or not 1 <= len(entries) <= 128:
        raise ValueError("expected observed functions")
    learned = {
        "schema": "transcend.module/1",
        "id": module["id"],
        "sourceDigest": module["sourceDigest"],
        "procedures": {},
    }
    report = {"schema": "transcend.inference/1", "observations": sha(encode(trace)), "entries": {}}
    for key, cases in sorted(entries.items()):
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,62}", key):
            raise ValueError("invalid observation id")
        prompt, names, strings, groups = prepare(cases)
        item = {"status": "budget", "attempts": []}
        report["entries"][key] = item
        if client is None:
            item.update(status="preview", payload=prompt)
            continue
        for _ in range(3):
            if client.calls >= client.limit:
                break
            step = client.ask(prompt, schema=STEP, instructions=SYSTEM, name="infer_function")
            validate(step, STEP)
            attempt = {"input": sha(encode(prompt)), "proposal": sha(encode(step))}
            item["attempts"].append(attempt)
            if step["action"] == "abstain":
                item["status"] = "abstained"
                break
            try:
                expr = expression(step["nodes"], names, strings)
            except ValueError as exc:
                prompt["repair"] = str(exc)
                item["status"] = "invalid"
                continue
            proc = {"public": True, "params": list(names.values()), "body": [["return", expr]]}
            candidate = dict(learned, procedures={key: proc})
            failed = mismatches(candidate, key, groups[False])
            if failed:
                item["status"] = "public_mismatch"
                prompt["repair"] = {"previous": step["nodes"], "failed_examples": failed}
                continue
            # A single blind evaluation. Never send its result back for repair.
            if mismatches(candidate, key, groups[True]):
                item["status"] = "holdout_mismatch"
                break
            learned["procedures"][key] = proc
            item.update(status="matched_cases", public=len(groups[False]), holdout=len(groups[True]))
            break
    return learned, report
