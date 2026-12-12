"""Resolve internal calls from regenerated syntax. External calls stay explicit."""

import base64
import gzip
import json
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from .. import logic
from . import effects
from .module import imports

BUILTINS = {"function:" + k for k in ("count", "strlen", "strtolower", "strtoupper", "trim")}
PHP_CALLS = {
    "Expr_MethodCall": "method",
    "Expr_NullsafeMethodCall": "optional",
    "Expr_StaticCall": "static",
    "Expr_New": "new",
    "Expr_FuncCall": "function",
    "Expr_ClassConstFetch": "constant",
}


def walk(node):
    if isinstance(node, list):
        for x in node:
            yield from walk(x)
    elif isinstance(node, dict):
        yield node
        fields = node.get("children", {})
        yield from walk(list(fields.values()) if isinstance(fields, dict) else fields)


def name(node):
    if node and node["type"] in (
        "Name",
        "Name_FullyQualified",
        "Identifier",
        "VarLikeIdentifier",
        "Expr_Variable",
    ):
        ident = node["children"]["name"]
        if isinstance(ident, str):
            return ident
    return "?"


def typed(node):
    if not node:
        return "mixed"
    if node["type"] == "NullableType":
        return typed(node["children"]["type"])
    return name(node)


def signature(c):
    types = [p["children"].get("type") for p in c.get("params", [])] + [c.get("returnType")]
    return [name(t) if t else "mixed" for t in types]


def literal(node):
    c = node.get("children", {})
    if node["type"] in ("Scalar_Int", "Scalar_String"):
        return ["literal", c["value"]]
    if node["type"] == "Expr_ConstFetch":
        value = name(c["name"]).lower()
        if value in ("true", "false", "null"):
            return ["literal", json.loads(value)]
    if node["type"] == "Expr_Array":
        seq = []
        pairs = {}
        for item in c.get("items", []):
            a = item["children"]
            value = literal(a["value"])
            if value is None or a["unpack"] or a["byRef"]:
                return None
            if "key" not in a:
                seq.append(value)
            elif a["key"]["type"] == "Scalar_String":
                key = a["key"]["children"]["value"]
                if re.fullmatch(r"[+-]?[0-9]+", key) or key in pairs:
                    return None
                pairs[key] = value
            else:
                return None
        if not pairs:
            return ["list", seq]
        if not seq:
            return ["object", [[k, v] for k, v in pairs.items()]]
    return None


def php_facts(nodes, lookup, procedures, decl, sites):
    def visit(n, owner=None, props=None, toplevel=True):
        kind = n["type"]
        c = n.get("children", {})
        if kind == "Stmt_Namespace":
            for child in c.get("stmts", []):
                visit(child)
        if kind in ("Stmt_Class", "Stmt_Trait", "Stmt_Enum"):
            fields = {}
            constants = {}
            for stmt in c.get("stmts", []):
                d = stmt.get("children", {})
                if stmt["type"] == "Stmt_ClassConst":
                    for const in d["consts"]:
                        pair = const["children"]
                        val = literal(pair["value"])
                        if val and len(json.dumps(val)) < 16384:
                            constants[name(pair["name"])] = val
                if stmt["type"] == "Stmt_Property":
                    for prop in d["props"]:
                        fields[name(prop["children"]["name"])] = typed(d.get("type"))
                if stmt["type"] == "Stmt_ClassMethod" and name(d["name"]).lower() == "__construct":
                    for arg in d.get("params", []):
                        p = arg["children"]
                        if p["flags"]:
                            fields[name(p["var"])] = typed(p.get("type"))
            for stmt in c.get("stmts", []):
                if stmt["type"] == "Stmt_ClassMethod":
                    visit(stmt, c if kind == "Stmt_Class" else {}, fields, False)
                    key = lookup.get(tuple(stmt["range"]))
                    if key in decl and kind == "Stmt_Class":
                        decl[key]["constants"] = constants
        if kind not in ("Stmt_Function", "Stmt_ClassMethod"):
            return
        k = lookup.get(tuple(n["range"]))
        if not k:
            return
        flags = c.get("flags", 0)
        sig = signature(c)
        decl[k] = {
            "fixed": bool(owner and (owner.get("flags", 0) & 32 or flags & 36)),
            "static": bool(flags & 8),
            "top": toplevel,
            "sig": sig,
            "safe": all(t in ("int", "bool", "string", "mixed", "array") for t in sig),
        }
        if (
            kind == "Stmt_ClassMethod"
            and owner
            and c.get("stmts")
            and not c.get("byRef")
            and not flags & 8
            and not name(c["name"]).startswith("__")
            and sig[-1] != "never"
            and not any(
                x["type"] == "Expr_ArrayDimFetch" and name(x["children"]["var"]) == "this"
                for x in walk(c["stmts"])
            )
        ):
            procedures[k] = {
                **procedures[k],
                "slotEligible": True,
                "void": sig[-1] == "void",
                "start": c["stmts"][0]["range"][0],
            }
        params = {name(p["children"]["var"]): typed(p["children"].get("type")) for p in c.get("params", [])}
        for call in walk(c.get("stmts", [])):
            op = PHP_CALLS.get(call["type"])
            if not op:
                continue
            fields = call["children"]
            if any(arg["type"] == "VariadicPlaceholder" for arg in fields.get("args", [])):
                continue
            target = fields.get("var")
            service = None
            if target:
                if target["type"] == "Expr_Variable":
                    receiver = name(target)
                    service = (
                        procedures[k]["symbol"].partition("::")[0] if receiver == "this" else params.get(receiver)
                    )
                elif target["type"] == "Expr_PropertyFetch" and name(target["children"]["var"]) == "this":
                    prop = name(target["children"]["name"])
                    service = (props or {}).get(prop, "this." + prop)
            symbol = op + ":"
            if "class" in fields:
                symbol += name(fields["class"]) + ("::" if op != "new" else "")
            if op != "new":
                symbol += (
                    name(fields.get("name")) if fields.get("name", {}).get("type") != "Expr_Variable" else "?"
                )
            sites.append(
                {
                    "from": k,
                    "symbol": symbol,
                    "range": call["range"],
                    "arity": len(fields.get("args", [])),
                    **({"receiverType": service} if service else {}),
                }
            )

    for n in nodes:
        visit(n)


def js_facts(trees, lookup, data, decl, sites):
    for tree in trees:
        # Bind only top level named functions without a second binding or assignment.
        identifiers = Counter()

        def source(n):
            start, end = n["range"]
            return data[start:end].decode("utf8", "replace")[:200]

        for n in walk(tree):
            if n["type"] == "Identifier":
                identifiers[source(n)] += 1
        calls = Counter()
        candidates = []
        for n in tree.get("children", []):
            k = lookup.get(tuple(n["range"]))
            if n["type"] == "FunctionDeclaration" and k:
                candidates.append(k)
            for x in walk(n):
                if x["type"] == "CallExpression" and x.get("children"):
                    callee = x["children"][0]
                    if callee["type"] == "Identifier":
                        calls[source(callee)] += 1
                    if k:
                        sites.append({"from": k, "symbol": "js:" + source(callee), "range": x["range"]})
        for k in candidates:
            decl[k] = {"js": True, "bindings": identifiers - calls}


def project_ui(module, files, procs):
    """Regenerate extended JS from source, matching by original file, byte span and symbol."""
    pending = {}
    sources = {}
    for k, p in procs.items():
        if p.get("language") != "javascript":
            continue
        path = module["files"][p["file"]]["path"]
        pending[(path, tuple(p["range"]), p["symbol"])] = k
        if path not in sources:
            sources[path] = base64.b64encode(files[path]).decode()
    if not sources:
        return
    output = subprocess.check_output(
        ["node", str(Path(logic.ANALYZER) / "ui.cjs"), "--project"],
        input=json.dumps(sources).encode(),
        timeout=180,
    )
    for found in json.loads(output)["procedures"]:
        k = pending.get((found["file"], tuple(found["range"]), found["symbol"]))
        if k is None:
            continue
        p = dict(procs[k])
        if "body" not in p:
            p.update(body=found["body"], params=found["params"], projection="ui")
        if found.get("receiver"):
            p["receiver"] = found["receiver"]
        p.pop("hostReason", None)
        procs[k] = p


def project(module, artifacts, files):
    procs = dict(module["procedures"])
    project_ui(module, files, procs)
    by_file = defaultdict(dict)
    names = defaultdict(list)
    decl, sites = {}, []
    for k, p in procs.items():
        by_file[p["file"]][tuple(p["range"])] = k
        if p.get("language") == "javascript":
            names[(p["file"], p["symbol"])].append(k)
        else:
            names[p["symbol"].lower()].append(k)
    for f, lookup in sorted(by_file.items()):
        node = module["files"][f]
        if "syntax" not in node:
            continue
        tree = json.loads(gzip.decompress(artifacts[node["syntax"]]))
        if node["path"].lower().endswith(".php"):
            effects.upgrade(tree, lookup, procs, walk)
            php_facts(tree, lookup, procs, decl, sites)
        else:
            js_facts(tree, lookup, files[node["path"]], decl, sites)

    def resolve(p, symbol, args):
        owner = p["symbol"].partition("::")[0] if "::" in p["symbol"] else ""
        kind, _, label = symbol.partition(":")
        if kind == "method" and owner and args[:1] == [["local", "this"]]:
            key = (owner + "::" + label).lower()
        elif kind == "static":
            cls, _, method = label.partition("::")
            if cls.lower() in ("static", "parent"):
                return None
            key = ((owner if cls.lower() == "self" else cls) + "::" + method).lower()
        elif kind == "function":
            if "\\" in p["symbol"] and "\\" not in label:
                return None
            key = label.lower()
        elif symbol.startswith("js:function:"):
            key = (p["file"], symbol[12:])
        else:
            return None
        found = names.get(key, [])
        if len(found) != 1 or found[0] not in decl:
            return None
        target = found[0]
        meta = decl[target]
        callee = procs[target]
        if not callee.get("body") or len(args) != len(callee["params"]) + (kind == "method"):
            return None
        if kind == "js":
            if not meta.get("js") or meta["bindings"][key[1]] != 1:
                return None
        elif not meta["safe"]:
            return None
        elif kind == "function":
            if not meta["top"]:
                return None
        elif kind == "method":
            if not meta["fixed"] or meta["static"]:
                return None
        elif not meta["static"] or (not callee["public"] and key.partition("::")[0] != owner.lower()):
            return None
        return target

    for site in sites:
        kind, _, symbol = site["symbol"].partition(":")
        owner = procs[site["from"]]["symbol"].partition("::")[0]
        if kind in ("method", "optional") and "receiverType" in site:
            symbol = site["receiverType"] + "::" + symbol
        elif kind == "static" and symbol.startswith("self::"):
            symbol = owner + symbol[4:]
        elif kind == "new":
            symbol = (owner if symbol == "self" else symbol) + "::__construct"
        elif kind not in ("function", "static"):
            continue
        targets = names.get(symbol.lower(), [])
        if len(targets) == 1:
            site["candidate"] = targets[0]

    edges = []
    resolved = []

    def rewrite(k, x):
        if not isinstance(x, list):
            return x
        if len(x) == 3 and x[0] == "import":
            sym = x[1]
            if sym.startswith("constant:") and "::" in sym:
                cls, _, label = sym[9:].partition("::")
                owner = procs[k]["symbol"].partition("::")[0]
                value = None
                if cls.lower() == "self":
                    value = decl.get(k, {}).get("constants", {}).get(label)
                if (
                    label.lower() == "class"
                    and cls.lower() not in ("parent", "static")
                    and decl.get(k, {}).get("constants") is not None
                ):
                    value = ["literal", owner if cls.lower() == "self" else cls]
                if value:
                    resolved.append({"from": k, "symbol": sym})
                    return value
            target = resolve(procs[k], sym, x[2])
            if target:
                receiver = sym.startswith("method:")
                edges.append({"from": k, "to": target, "symbol": sym})
                return ["call", target, receiver, rewrite(k, x[2][int(receiver) :])]
        return [rewrite(k, y) for y in x]

    linked = {}
    children = defaultdict(set)
    for k, p in sorted(procs.items()):
        out = linked[k] = {**p}
        if "body" in p:
            out["body"] = rewrite(k, p["body"])
            if k in decl and "sig" in decl[k] and decl[k]["safe"]:
                out["signature"] = decl[k]["sig"]
            out["imports"] = sorted(set(imports(out["body"])))
    for edge in edges:
        children[edge["from"]].add(edge["to"])
    state = {k: '"this"' in json.dumps(p.get("body", [])) for k, p in linked.items()}

    def instructions(node):
        if isinstance(node, list):
            yield node
            for child in node:
                yield from instructions(child)

    flags = {
        k: {
            str(i[0])
            for i in instructions(p.get("body", []))
            if i and isinstance(i[0], str) and (i[0] != "write" or len(i) > 1 and i[1] == "this")
        }
        for k, p in linked.items()
    }
    reads = {
        k: {
            i[2][1]
            for i in instructions(p.get("body", []))
            if len(i) == 3
            and i[:2] == ["index", ["local", "this"]]
            and isinstance(i[2], list)
            and len(i[2]) == 2
            and i[2][0] == "literal"
            and isinstance(i[2][1], str)
        }
        for k, p in linked.items()
    }
    requirements = {}
    for k, p in linked.items():
        reachable = set()
        todo = [k]
        while todo:
            cur = todo.pop()
            if cur not in reachable:
                reachable.add(cur)
                todo.extend(children[cur] - reachable)
        symbols = {sym for key in reachable for sym in linked[key]["imports"]}
        hosts = sorted(symbols - BUILTINS)
        requires_state = any(state[key] for key in reachable)
        effects_seen = set().union(*(flags[key] for key in reachable))
        if "write" in effects_seen:
            p["writesState"] = True
        requirements[k] = {
            "writes": "write" in effects_seen,
            "raises": "raise" in effects_seen,
            "handles": "try" in effects_seen,
            "calls": sorted(children[k]),
            "host": hosts,
            "intrinsics": sorted(symbols & BUILTINS),
            "state": requires_state,
            "receiverFields": sorted(set().union(*(reads[key] for key in reachable))),
        }
        if "body" in p:
            p["mode"] = "linked" if hosts else "local"
    summary = {
        "lowered": sum("projection" in p for p in linked.values()),
        "native": sum(p["mode"] == "host" for p in linked.values()),
        "stateful": sum(r["writes"] for r in requirements.values()),
        "constants": len(resolved),
        "candidates": sum("candidate" in s for s in sites),
        "internalCalls": len(edges),
        "hostSymbols": len({s for r in requirements.values() for s in r["host"]}),
        "sites": len(sites),
        "closed": sum(p["mode"] == "local" for p in linked.values()),
        "interactive": sum(p["mode"] == "linked" for p in linked.values()),
    }
    contract = {
        "schema": "transcend.contract/1",
        "sourceDigest": module["sourceDigest"],
        "methods": requirements,
        "edges": edges,
        "constants": resolved,
        "sites": sites,
        "summary": summary,
        "registrations": module["registrations"],
        "references": [e for e in module["edges"] if e["kind"] == "uses"],
    }
    return {**module, "procedures": linked, "modes": dict(Counter(p["mode"] for p in linked.values()))}, contract
