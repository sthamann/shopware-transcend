"""Produce a separate opt-in Shopware build with pure method bodies dispatched to Rust."""

import base64
import re
from collections import defaultdict
from pathlib import Path, PurePosixPath

from .. import source
from .package import encode, sha


def state(expr):
    if not isinstance(expr, list):
        return set()
    if expr[:2] == ["local", "this"]:
        raise ValueError("unbounded receiver")
    if len(expr) == 3 and expr[0] == "index" and expr[1] == ["local", "this"]:
        if expr[2][0] != "literal" or not isinstance(expr[2][1], str):
            raise ValueError("dynamic property")
        return {expr[2][1]}
    return set().union(*(state(e) for e in expr))


def instrument(module, bridge, folder):
    sources = defaultdict(list)
    for path, body in bridge.items():
        if path.endswith(".php"):
            sources[sha(body)].append(path)
    enabled = {}
    offsets = defaultdict(list)
    for key, p in module["procedures"].items():
        if p["mode"] != "local" or not p["public"] or "offset" not in p or not p["body"]:
            continue
        origin = module["files"][p["file"]]
        paths = [s for s in sources[origin["sha256"]] if s == origin["path"] or s.endswith("/" + origin["path"])]
        if len(paths) != 1:
            continue
        path = paths[0]
        if b"$__transcendResult" in bridge[path] or p["body"][-1][0] != "return":
            continue
        try:
            props = sorted(state(p["body"]))
        except ValueError:
            continue
        if not all(re.fullmatch(r"[a-zA-Z_]\w*", v) for v in [*props, *p["params"]]):
            continue
        if not re.fullmatch(r"P\d+", key):
            continue
        enabled[key] = {k: p[k] for k in ("body", "params", "public")}
        offsets[path].append((p["offset"], key, props))
    if not enabled:
        return None
    code = encode({"schema": "transcend.module/1", "procedures": enabled, "id": module["id"]})
    if len(code) > 2 << 20:
        return None
    digest = sha(code)
    ident = digest[:24]
    helper = "Transcend" + ident + ".php"
    if helper in bridge:
        raise ValueError("module helper collision")
    template = Path(__file__).with_name("Procedure.php").read_text()
    result = dict(bridge)
    result[helper] = (
        template.replace("__ID__", ident)
        .replace("__DIGEST__", digest)
        .replace("__CODE__", base64.b64encode(code).decode())
        .encode()
    )
    for path, entries in offsets.items():
        prefix = "../" * (len(PurePosixPath(path).parts) - 1)
        for offset, k, props in sorted(entries, reverse=True):
            params = ",".join(f"'{v}'=>${v}" for v in enabled[k]["params"])
            receiver = r"\get_object_vars($this)" if props else "[]"
            names = ",".join(f"'{s}'" for s in props)
            patch = (
                r"if (\in_array('" + digest + r"',\explode(',',(string)\getenv('ZX_UCIR_MODULES')),true)){"
                f"require_once __DIR__.'/{prefix}{helper}';"
                r"$__transcendResult=\Transcend\Generated\Module"
                + ident
                + f"::invoke('{k}',[{params}],{receiver},[{names}]);"
                "if ($__transcendResult!==null) return $__transcendResult[0];unset($__transcendResult);}"
            )
            data = result[path]
            result[path] = data[:offset] + patch.encode() + data[offset:]
    return source.zip_bytes(result, folder), {
        "pin": digest,
        "entries": list(enabled),
        "class": "Transcend\\Generated\\Module" + ident,
    }
