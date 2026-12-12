"""Bind value programs and control graphs to the exact original lexical scope."""

import base64
import re
from collections import defaultdict
from pathlib import Path, PurePosixPath

from .. import source
from . import slots
from .package import encode, sha


def state(expr, callees=None):
    if not isinstance(expr, list):
        return set()
    if len(expr) == 4 and expr[0] == "call" and callees is not None:
        callees.add(expr[1])
    if expr[:2] == ["local", "this"]:
        raise ValueError("unbounded receiver")
    if len(expr) == 3 and expr[0] == "index" and expr[1] == ["local", "this"]:
        if expr[2][0] != "literal" or not isinstance(expr[2][1], str):
            raise ValueError("dynamic property")
        return {expr[2][1]}
    return set().union(*(state(e, callees) for e in expr))


def pure(p, procedures, helpers):
    if p.get("writesState") or p["mode"] != "local" or not p["public"] or "offset" not in p or not p["body"]:
        return None
    if p["body"][-1][0] != "return":
        return None
    try:
        todo = set()
        props = state(p["body"], todo)
        visited = {}
        while todo:
            key = todo.pop()
            if key in visited:
                continue
            helper = procedures[key]
            if helper["mode"] != "local" or not helper.get("signature") or helper["body"][-1][0] != "return":
                return None
            visited[key] = {name: helper[name] for name in ("params", "body", "signature", "public")}
            props.update(state(helper["body"], todo))
        props = sorted(props)
        helpers.update(visited)
    except ValueError:
        return None
    if not all(re.fullmatch(r"[a-zA-Z_]\w*", v) for v in [*props, *p["params"]]):
        return None
    return props


def scalar_inputs(value):
    """Only total reads of scalar locals. No property getters, service calls or aliases."""
    op = value[0]
    if op == "literal" and not isinstance(value[1], float):
        return set()
    if op == "local" and value[1] != "this" and re.fullmatch(r"[a-zA-Z_]\w*", value[1]):
        return {value[1]}
    if op in ("binary", "not", "select"):
        return set().union(*(scalar_inputs(v) for v in value[2 if op == "binary" else 1 :]))
    raise ValueError("host expression")


def plan(flow, key, values):
    blocks = []
    for i, block in enumerate(flow["blocks"], 1):
        blocks.append({k: block[k] for k in ("op", "next", "otherwise") if k in block})
        value = block.get("value")
        if not value or value[0] not in ("binary", "not", "select"):
            continue
        try:
            params = sorted(scalar_inputs(value))
        except ValueError:
            continue
        if "store" in block and not re.fullmatch(r"[a-zA-Z_]\w*", block["store"]):
            continue
        values[f"{key}_{i}"] = {"body": [["return", value]], "params": params, "public": True}
    return encode({"entry": flow["entry"], "blocks": blocks}).decode()


def invoke(cls, key, params, props):
    args = ",".join(f"'{v}'=>${v}" for v in params)
    receiver = r"\get_object_vars($this)" if props else "[]"
    names = ",".join(f"'{s}'" for s in props)
    return f"{cls}::invoke('{key}',[{args}],{receiver},[{names}])"


def dispatch(data, flow, key, cls, values):
    cases = []
    for i, block in enumerate(flow["blocks"], 1):
        start, end = block["span"]
        code = data[start:end]
        if block["op"] == "branch":
            code = b"$__transcendReply=(" + code + b")?1:2;"
        part = f"{key}_{i}"
        if part in values:
            params = values[part]["params"]
            check = "".join(f"isset(${v})&&\\is_scalar(${v})&&" for v in params)
            cond = check + "($__transcendResult=" + invoke(cls, part, params, []) + ")!==null"
            if block["op"] == "branch":
                action = "$__transcendReply=$__transcendResult[0]?1:2;"
            elif block["op"] == "exit":
                action = "return $__transcendResult[0];"
            else:
                action = "$" + block["store"] + "=$__transcendResult[0];"
            code = f"if({cond}){{{action}}}else{{".encode() + code + b"}"
        cases.append(f"case {i}:".encode() + code + b" break;")
    return (
        (
            f"try{{$__transcendReply=0;while(($__transcendPc={cls}::step($__transcendFrame,$__transcendReply))!==0)"
            "{$__transcendReply=0;switch($__transcendPc){"
        ).encode()
        + b"".join(cases)
        + rb"default:throw new \RuntimeException('Unknown UCIR block');}}}"
        + f"finally{{{cls}::close($__transcendFrame);}}".encode()
    )


def bind(module, bridge):
    sources = defaultdict(list)
    for path, body in bridge.items():
        if path.endswith(".php") and not re.search(
            rb"\$__transcend|__LINE__|__halt_compiler", body, re.IGNORECASE
        ):
            sources[sha(body)].append(path)
    enabled, flows, values, helpers = {}, {}, {}, {}
    transport = {}
    offsets = defaultdict(list)
    for key, p in module["procedures"].items():
        if not re.fullmatch(r"P\d+", key):
            continue
        origin = module["files"][p["file"]]
        paths = [s for s in sources[origin["sha256"]] if s == origin["path"] or s.endswith("/" + origin["path"])]
        if len(paths) != 1:
            continue
        path = paths[0]
        props = pure(p, module["procedures"], helpers)
        if props is not None:
            enabled[key] = {k: p[k] for k in ("body", "params", "public")}
            offsets[path].append((p["offset"], p["offset"], key, props))
        else:
            binding = slots.build(key, p)
            if binding:
                program, stub = binding
                transport[key] = stub
                values[key + "S"] = program
                offsets[path].append((p["start"], p["start"], key, False))
        if props is None and "flow" in p and len(p["flow"]["blocks"]) > 1:
            flows[key] = plan(p["flow"], key, values)
            offsets[path].append((*p["flow"]["span"], key, None))
    if not (enabled or flows or transport):
        return None
    code = encode(
        {"schema": "transcend.module/1", "procedures": {**enabled, **helpers, **values}, "id": module["id"]}
    )
    if len(code) > 2 << 20:
        raise ValueError("value module too large for native binding")
    template = Path(__file__).with_name("Procedure.php").read_text()
    payload = encode(
        {
            "module": code.decode(),
            "flows": flows,
            "source": module["sourceDigest"],
            "bindings": sha(encode(module["procedures"])),
            "adapter": sha(template.encode()),
        }
    )
    digest = sha(payload)
    ident = digest[:24]
    helper = "Transcend" + ident + ".php"
    if helper in bridge:
        raise ValueError("module helper collision")
    result = dict(bridge)
    result[helper] = (
        template.replace("__ID__", ident)
        .replace("__DIGEST__", digest)
        .replace("__CODE__", base64.b64encode(payload).decode())
        .encode()
    )
    cls = r"\Transcend\Generated\Module" + ident
    for path, entries in offsets.items():
        prefix = "../" * (len(PurePosixPath(path).parts) - 1)
        guard = r"\in_array('" + digest + r"',\explode(',',(string)\getenv('ZX_UCIR_MODULES')),true)"
        load = f"require_once __DIR__.'/{prefix}{helper}';"
        data = bridge[path]
        pieces = []
        prev = 0
        for start, end, k, props in sorted(entries):
            if not prev <= start <= end <= len(data):
                raise ValueError("overlapping or invalid method spans")
            pieces.append(data[prev:start])
            if props is False:
                ret = "return;" if module["procedures"][k].get("void") else "return $__transcendResult[0];"
                pieces.append(
                    (
                        f"if ({guard} && \\getenv('ZX_UCIR_CALLS')==='1'){{{load}"
                        f"$__transcendResult={cls}{transport[k]};if ($__transcendResult!==null){{{ret}}}"
                        "unset($__transcendResult);}"
                    ).encode()
                )
            elif props is not None:
                call = invoke(cls, k, enabled[k]["params"], props)
                pieces.append(
                    (
                        f"if ({guard}){{{load}$__transcendResult={call};"
                        "if ($__transcendResult!==null) return $__transcendResult[0];unset($__transcendResult);}"
                    ).encode()
                )
            else:
                flow = module["procedures"][k]["flow"]
                pieces.append(
                    (
                        f"if ({guard} && \\getenv('ZX_UCIR_FLOWS')==='1'){{{load}"
                        f"$__transcendFrame={cls}::begin('{k}');}}else{{$__transcendFrame=0;}}"
                        "if($__transcendFrame!==0){"
                    ).encode()
                )
                pieces.append(dispatch(data, flow, k, cls, values))
                pieces.extend([b"}else{", data[start:end], b"\n}"])
            prev = end
        pieces.append(data[prev:])
        result[path] = b"".join(pieces)
    return result, {
        "pin": digest,
        "entries": list(enabled),
        "hybrid": list(flows),
        "expressions": list(values),
        "calls": list(transport),
        "native": sorted(set(module["procedures"]) - set(enabled) - set(flows) - set(transport)),
        "class": cls[1:],
    }


def instrument(module, bridge, folder):
    variant = bind(module, bridge)
    if variant:
        result, info = variant
        return source.zip_bytes(result, folder), info
    return None
