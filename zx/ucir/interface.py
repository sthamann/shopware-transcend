"""Project admin, settings and storefront declarations without loading guest scripts."""

import gzip
import json
import re

from .linkage import walk
from .package import encode
from .views import View, translations

PRIVATE = re.compile(r"(?i)pass(word|wd)?|token|key|secret|auth|credential|signature|encrypt|certificat")


def scalar(node):
    if not node:
        return None
    c = node.get("children", {})
    if node["type"] in ("Scalar_String", "Scalar_Float", "Scalar_Int"):
        return c["value"]
    if (
        c.get("args")
        and node["type"] == "Expr_FuncCall"
        and c.get("name", {}).get("children", {}).get("name")
        in (
            "__",
            "esc_html__",
            "esc_attr__",
        )
    ):
        return scalar(c["args"][0].get("children", {}).get("value"))
    return None


def woo_fields(tree):
    for node in walk(tree):
        if node["type"] != "Expr_Array":
            continue
        row = {}
        for item in node.get("children", {}).get("items", []):
            if item:
                c = item.get("children", {})
                key = scalar(c.get("key"))
                if key:
                    row[key] = scalar(c.get("value"))
        if isinstance(row.get("id"), str) and row.get("type") in (
            "checkbox",
            "select",
            "multiselect",
            "number",
            "email",
            "password",
            "text",
            "textarea",
            "radio",
            "color",
            "url",
        ):
            yield row


def xml_nodes(node):
    yield node
    for child in node.get("children", []):
        yield from xml_nodes(child)


def tag(n):
    return n["tag"].split("}")[-1]


def content(n, key):
    return next(((x.get("text") or "").strip() for x in n.get("children", []) if tag(x) == key), "")


def js_events(trees, source):
    """Only unconditional arrow handlers with static target, class and operation."""

    def string(n):
        start, end = n["range"]
        return source[start:end].decode("utf8", "replace")

    def token(n):
        if n["type"] == "StringLiteral" and re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9:-]{0,80}", string(n)[1:-1]):
            return string(n)[1:-1]
        return None

    for n in walk(trees):
        if n["type"] != "CallExpression":
            continue
        parts = n.get("children", [])
        if (
            len(parts) != 3
            or parts[0]["type"] != "PropertyAccessExpression"
            or not token(parts[1])
            or parts[2]["type"] != "ArrowFunction"
        ):
            continue
        match = re.fullmatch(r"((?:this\.)?[a-zA-Z_$][\w$]*)\.addEventListener", string(parts[0]))
        if not match:
            continue
        children = parts[2].get("children", [])
        if not children or any(child["type"] == "AsyncKeyword" for child in children):
            continue
        action = children[-1]
        if action["type"] == "Block" and len(action.get("children", [])) == 1:
            stmt = action["children"][0]
            if stmt["type"] == "ExpressionStatement":
                action = stmt["children"][0]
        if action["type"] != "CallExpression":
            continue
        call = action["children"]
        if len(call) != 2 or not token(call[1]):
            continue
        method = string(call[0])
        op = method.rpartition(".")[2]
        if op in ("toggle", "add", "remove") and method == match[1] + ".classList." + op:
            yield {
                "on": token(parts[1]),
                "target": match[1],
                "class": token(call[1]),
                "op": op,
                "range": n["range"],
            }


def event_program(event):
    key = ["literal", event["class"]]
    state = ["index", ["local", "this"], key]
    value = ["empty", state] if event["op"] == "toggle" else ["literal", event["op"] == "add"]
    return {
        "symbol": "Surface::" + event["entry"],
        "file": event["file"],
        "public": True,
        "params": [],
        "body": [["return", ["write", "this", [key], value]]],
    }


def build(module, artifacts, files, doc):
    fields = {}
    screens = []
    events = []
    templates = []
    resources = []
    renders = {}
    snippets = translations(files)

    def field(origin, key, kind, label, default=None, options=None):
        if not isinstance(key, str) or not key or len(key) > 240 or key in fields:
            return
        kind = str(kind or "text")
        blocked = bool(PRIVATE.search(key + " " + str(label) + " " + kind))
        fields[key] = {
            "file": origin,
            "key": key,
            "type": kind,
            "label": str(label or key)[:180],
            "restricted": blocked,
            "default": None if blocked or not isinstance(default, (bool, int, float, str)) else default,
            "options": [] if blocked else options or [],
        }

    for fid, n in module["files"].items():
        path = n["path"]
        if n["area"] in ("tests", "dependencies"):
            continue
        if n["area"] in ("assets", "translations") or path.endswith((".css", ".scss", ".less")):
            resources.append(fid)
        if path.endswith((".twig", ".html", ".phtml", ".vue")):
            view = {
                "file": fid,
                "path": path,
                "blocks": n.get("symbols", []),
                "references": n.get("references", []),
            }
            templates.append(view)
            parser = View(snippets)
            try:
                code = parser.compile(path, files[path])
            except (TypeError, ValueError, RecursionError, AssertionError):
                view["status"] = "requires_host"
            else:
                entry = "V" + str(len(renders))
                renders[entry] = {
                    "symbol": "View::" + entry,
                    "file": fid,
                    "public": True,
                    "params": ["context"],
                    "body": [["return", code]],
                }
                view.update(
                    status="fragment",
                    entry=entry,
                    sample=parser.sample,
                    translations=parser.strings,
                    omitted=sorted(parser.omitted),
                    slots=parser.blocks,
                )
        if "tree" in n and path.endswith(("manifest.xml", "admin-ui.xml", "config.xml", "menu.xml")):
            for node in xml_nodes(n["tree"]):
                t = tag(node)
                a = node["attributes"]
                if t in ("input-field", "component") and path.endswith("config.xml"):
                    field(
                        fid,
                        content(node, "name"),
                        a.get("type", a.get("name", "text")),
                        content(node, "label"),
                        content(node, "defaultValue"),
                    )
                elif t in ("action-button", "module", "main-module") and path.endswith("manifest.xml"):
                    screens.append(
                        {
                            "file": fid,
                            "kind": t,
                            "id": a.get("name", a.get("action", t)),
                            "label": content(node, "label"),
                            "parent": a.get("parent"),
                            "remote": bool(a.get("source") or a.get("url")),
                        }
                    )
                elif t == "entity" and path.endswith("admin-ui.xml"):
                    screens.append(
                        {
                            "file": fid,
                            "kind": "entity",
                            "id": a.get("name"),
                            "parent": a.get("navigation-parent"),
                            "columns": [x["attributes"].get("ref") for x in xml_nodes(node) if tag(x) == "column"],
                            "fields": [x["attributes"].get("ref") for x in xml_nodes(node) if tag(x) == "field"],
                        }
                    )
                elif t == "add" and path.endswith("menu.xml"):
                    screens.append(
                        {
                            "file": fid,
                            "kind": "navigation",
                            "id": a.get("id"),
                            "parent": a.get("parent"),
                            "label": a.get("title"),
                        }
                    )
        if "syntax" in n:
            if path.lower().endswith(".php"):
                if module["platform"] == "woocommerce":
                    for row in woo_fields(json.loads(gzip.decompress(artifacts[n["syntax"]]))):
                        field(fid, row["id"], row["type"], row.get("title"), row.get("default"))
            else:
                for event in js_events(json.loads(gzip.decompress(artifacts[n["syntax"]])), files[path]):
                    events.append({**event, "file": fid, "entry": "E" + str(len(events))})
    for card in doc.get("surfaces", []):
        for row in card.get("fields", []):
            field(None, row.get("key"), row.get("type"), row.get("label"), row.get("default"), row.get("options"))
    for r in module["registrations"]:
        if r["kind"] in ("register", "override", "extend", "registerBlockType", "mount"):
            screens.append(
                {"file": r["file"], "kind": r["kind"], "id": r.get("event"), "handler": r.get("handler")}
            )

    view = {
        "schema": "transcend.interface/1",
        "sourceDigest": module["sourceDigest"],
        "fields": list(fields.values()),
        "screens": screens,
        "events": events,
        "templates": templates,
        "resources": resources,
    }
    program = {
        "schema": "transcend.module/1",
        "id": module["id"],
        "sourceDigest": module["sourceDigest"],
        "procedures": {event["entry"]: event_program(event) for event in events},
    }
    program["procedures"].update(renders)
    return {"interface.json": encode(view), "interface.module.json": encode(program)}


def counts(products):
    view = json.loads(products["interface.json"])
    return {k: len(view[k]) for k in ("fields", "screens", "events", "templates", "resources")} | {
        "fragments": sum("entry" in t for t in view["templates"])
    }
