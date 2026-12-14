"""Derive declarations, dependency boundaries and a public profile from the source graph.

This pass reads the compiler's syntax trees, never loads the guest and grants no rights.
"""

import gzip
import json
from collections import Counter

from ..ucir import application, linkage, package


def value(node):
    if not node:
        return None
    kind, c = node.get("type"), node.get("children", {})
    if kind == "Expr_ClassConstFetch":
        return linkage.name(c.get("class")) + "::" + linkage.name(c.get("name"))
    if kind == "Expr_Array":
        pairs, items = {}, []
        for child in c.get("items", []):
            part = (child or {}).get("children", {})
            if part.get("unpack") or part.get("byRef") or "value" not in part:
                return None
            if "key" not in part:
                items.append(value(part["value"]))
            else:
                key = value(part["key"])
                if not isinstance(key, str) or key in pairs:
                    return None
                pairs[key] = value(part["value"])
        return None if items and pairs else pairs or items
    literal = application.literal(node)
    return None if literal is application.MISSING else literal


def mapping(obj):
    return obj if isinstance(obj, dict) else {}


def returned(method):
    body = method.get("stmts", [])
    if len(body) == 1 and body[0]["type"] == "Stmt_Return":
        return value(body[0].get("children", {}).get("expr"))


def route(c):
    for group in c.get("attrGroups", []):
        for attr in group["children"]["attrs"]:
            a = attr["children"]
            if linkage.name(a["name"]).split("\\")[-1] == "Route":
                return {
                    linkage.name(arg["children"].get("name")): value(arg["children"].get("value"))
                    for arg in a.get("args", [])
                }
    return {}


def declarations(tree):
    for node in linkage.walk(tree):
        c = node.get("children", {})
        if (
            node["type"] == "Expr_FuncCall"
            and linkage.name(c.get("name")).lstrip("\\") == "wp_register_ability"
        ):
            args = c.get("args", [])
            if len(args) >= 2:
                yield (
                    ability(
                        value(args[0]["children"].get("value")),
                        mapping(value(args[1]["children"].get("value"))),
                    ),
                    node,
                )
        if node["type"] != "Stmt_Class":
            continue
        methods = {
            linkage.name(s["children"]["name"]): s
            for s in c.get("stmts", [])
            if s["type"] == "Stmt_ClassMethod"
        }
        if "get_registration_args" in methods and "get_name" in methods:
            m = methods["get_registration_args"]
            yield ability(returned(methods["get_name"]["children"]), mapping(returned(m["children"]))), m
        default = mapping(route(c).get("defaults"))
        for name, m in methods.items():
            r = route(m["children"])
            scope = mapping(r.get("defaults")).get("_agentScope", default.get("_agentScope"))
            if scope and r.get("name"):
                yield (
                    {
                        "kind": "agent.route",
                        "name": r["name"],
                        "scope": scope,
                        "callback": name,
                        "methods": r.get("methods"),
                    },
                    m,
                )


def ability(name, args):
    meta = mapping(args.get("meta"))
    return {
        "kind": "wp.ability",
        "name": name,
        "permission": args.get("permission_callback"),
        "callback": args.get("execute_callback"),
        "annotations": meta.get("annotations"),
        "declaredPublic": mapping(meta.get("mcp")).get("public"),
        "inputKeys": sorted(mapping(mapping(args.get("input_schema")).get("properties"))),
        "hasOutputSchema": isinstance(args.get("output_schema"), dict),
    }


def project(root, rows, key, products):
    index = json.loads(products["catalog.json"])
    extensions, candidates = {}, []
    for row in rows:
        owner = row["id"]
        base = root / "extensions" / owner
        doc, files, artifacts = package.unpack((base / "extension.ucir").read_bytes(), key)
        module = json.loads(artifacts["module.json"])
        for f in module["files"].values():
            path = f["path"]
            if "syntax" not in f or not path.lower().endswith(".php"):
                continue
            if not any(
                k in files[path] for k in (b"get_registration_args", b"wp_register_ability", b"Route")
            ):
                continue
            tree = json.loads(gzip.decompress(artifacts[f["syntax"]]))
            for candidate, n in declarations(tree):
                candidates.append(
                    dict(
                        candidate,
                        owner=owner,
                        path=path,
                        digest=f["sha256"],
                        offset=n["range"][0],
                        status="blocked",
                    )
                )
        imports, fields = Counter(), Counter()
        for m in json.loads((base / "contract.json").read_bytes())["methods"].values():
            imports.update(m["host"])
            fields.update(m["receiverFields"])
        extensions[owner] = {
            "platform": row["platform"],
            "source": row["source"],
            "version": doc["source"].get("version"),
            "areas": module["areas"],
            "projection": row["target"],
            "coverage": row["coverage"],
            "gaps": row["gaps"] + index["packages"][owner]["gaps"],
            "imports": dict(imports),
            "receiverFields": dict(fields),
            "interface": row["interface"],
            "hooks": doc["source"].get("hooks", []),
            "omissions": doc["source"].get("notCarried", []),
            "nativeProcedures": row["linkage"]["native"],
            "parseErrors": len(row["parseErrors"]),
            "skipped": len(row["skipped"]),
        }
    topics = {}
    for topic, handlers in index["bindings"].items():
        topics[topic] = [
            {
                "owner": h["owner"],
                "handler": index["packages"][h["owner"]]["exports"][h["entry"]]["name"],
                "priority": h["priority"],
                "filter": h["filter"],
            }
            for h in handlers
        ]
    return package.encode(
        {
            "schema": "transcend.profile/1",
            "tenant": index["tenant"],
            "activation": "blocked",
            "artifacts": {k: package.sha(v) for k, v in products.items()},
            "packages": extensions,
            "events": topics,
            "candidates": candidates,
            "checkout": {
                "events": [k for k in ("cart.fees", "checkout.order.before") if k in topics],
                "currency": "EUR",
                "scale": 2,
                "tax": "gross",
                "fields": json.loads((root / "rust/checkout.tool.json").read_bytes())["inputSchema"]
                if (root / "rust/checkout.tool.json").is_file()
                else {"type": "object", "properties": {}, "required": []},
            },
        }
    )
