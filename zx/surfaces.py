"""The neutral UI model: what a merchant or a customer sees of an extension, independent of the shop system.

A surface is one of
  settings    a form of fields (the merchant's configuration)
  storefront  a place the extension renders into (a template block, a page)
  admin       a page or module of the administration
  cart-lines  line item types the extension adds to a cart
  messages    texts the extension shows (notices, errors)

Each source platform reads its own declarations into this model (zx/platforms.py); each target renders it:
Shopware's config.xml, a Shopware app's admin module entry, Veyndo's settings. A field keeps the source's
name and spelling in `source`, so the port can be traced back.
"""
from __future__ import annotations

import re
from xml.sax.saxutils import escape

TYPES = ("text", "textarea", "int", "float", "bool", "select", "multiselect", "password", "color", "date", "email", "url", "json")


def field(key, type_, label, default=None, help_=None, options=None, required=False, source=None):
    if type_ not in TYPES:
        type_ = "text"
    return {"key": key, "type": type_, "label": label or key, "default": default, "help": help_ or "",
            "options": [{"id": str(k), "label": str(v)} for k, v in (options or {}).items()],
            "required": bool(required), "source": source or {}}


def settings(title, fields, source=None):
    return {"kind": "settings", "title": title or "Settings", "fields": fields, "source": source or {}}


def camel(text):
    words = [w for w in re.split(r"[^0-9A-Za-z]+", str(text)) if w]
    if not words:
        return "field"
    out = words[0][0].lower() + words[0][1:] + "".join(w[0].upper() + w[1:] for w in words[1:])
    return out if re.match(r"[A-Za-z]", out) else "f" + out


def _xml(text):
    return escape(str(text), {'"': "&quot;"})


# -- targets -------------------------------------------------------------------
_SW_TYPE = {"text": "text", "textarea": "textarea", "int": "int", "float": "float", "bool": "bool",
            "select": "single-select", "multiselect": "multi-select", "password": "password",
            "color": "colorpicker", "date": "date", "email": "email", "url": "url", "json": "textarea"}
# a field whose values are the shop's own entities (payment methods, countries, ...): an entity select of the administration
_SW_ENTITY = {"select": "sw-entity-single-select", "multiselect": "sw-entity-multi-id-select"}


def shopware_config_xml(surfaces):
    """Settings surfaces -> Shopware's config.xml (one card per surface)."""
    cards = []
    for s in surfaces:
        if s["kind"] != "settings" or not s["fields"]:
            continue
        rows = []
        for f in s["fields"]:
            if f.get("entity") and f["type"] in _SW_ENTITY:
                rows.append('        <component name="%s">\n            <name>%s</name>\n            <entity>%s</entity>\n            <label>%s</label>%s\n        </component>'
                            % (_SW_ENTITY[f["type"]], _xml(camel(f["key"])), _xml(f["entity"]), _xml(f["label"]),
                               "\n            <helpText>%s</helpText>" % _xml(f["help"]) if f["help"] else ""))
                continue
            parts = ["            <name>%s</name>" % _xml(camel(f["key"])),
                     "            <label>%s</label>" % _xml(f["label"])]
            if f["help"]:
                parts.append("            <helpText>%s</helpText>" % _xml(f["help"]))
            d = f["default"]
            if isinstance(d, str) and d.strip()[:1] in ("[", "{"):
                # Shopware reads a default as JSON when it parses as JSON: a list or object would not be the text it is
                # (the platform's runtime falls back to it when the field is empty)
                d = None
            if d not in (None, ""):
                if f["type"] == "bool":
                    d = "true" if str(d).lower() in ("1", "true", "yes", "on") else "false"
                parts.append("            <defaultValue>%s</defaultValue>" % _xml(d))
            if f["required"]:
                parts.append("            <required>true</required>")
            if f["type"] in ("select", "multiselect") and f["options"]:
                parts.append("            <options>" + "".join(
                    "\n                <option><id>%s</id><name>%s</name></option>" % (_xml(o["id"]), _xml(o["label"]))
                    for o in f["options"]) + "\n            </options>")
            t = _SW_TYPE[f["type"]]
            if f["type"] in ("select", "multiselect") and not f["options"]:
                t = "text"      # its options come from code that was not read (a source model of its own): the value as text
            rows.append('        <input-field type="%s">\n%s\n        </input-field>' % (t, "\n".join(parts)))
        cards.append("    <card>\n        <title>%s</title>\n%s\n    </card>" % (_xml(s["title"]), "\n".join(rows)))
    if not cards:
        return None
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
            '        xsi:noNamespaceSchemaLocation="https://raw.githubusercontent.com/shopware/shopware/trunk/src/Core/System/SystemConfig/Schema/config.xsd">\n'
            + "\n".join(cards) + "\n</config>\n")


def veyndo_settings(surfaces, limit=16):
    """Settings surfaces -> Veyndo app settings ({key, label, kind}) and what did not fit, as zx/veyndo.py writes them."""
    out, notes = [], []
    for s in surfaces:
        if s["kind"] != "settings":
            continue
        for f in s["fields"]:
            if len(out) >= limit:
                notes.append("more than %d settings: '%s' and later ones are left out" % (limit, f["key"]))
                return out, notes
            kind = {"password": "secret", "bool": "boolean", "int": "integer"}.get(f["type"], "string")
            if f.get("entity"):
                notes.append("'%s' selects the shop's %s: stored as their ids" % (f["key"], f["entity"].replace("_", " ")))
            if f["type"] in ("select", "multiselect"):
                notes.append("'%s' is a selection: stored as text" % f["key"])
            if f["type"] == "float":
                notes.append("'%s' is a decimal: stored as text" % f["key"])
            item = {"key": camel(f["key"]), "label": f["label"][:100], "kind": kind}
            if f["required"]:
                item["required"] = True
            out.append(item)
    return out, notes


def app_manifest(name, label, description, version="1.0.0", author="TRANSCEND", admin=None):
    """A Shopware app manifest for a port that brings surfaces and no code."""
    modules = ""
    for a in admin or []:
        modules += '\n        <module name="%s" source="%s" parent="sw-extension">\n            <label>%s</label>\n        </module>' % (
            _xml(camel(a["key"])), _xml(a.get("url") or "https://example.invalid/" + camel(a["key"])), _xml(a["label"]))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<manifest xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
            '          xsi:noNamespaceSchemaLocation="https://raw.githubusercontent.com/shopware/shopware/trunk/src/Core/Framework/App/Manifest/Schema/manifest-2.0.xsd">\n'
            "    <meta>\n        <name>%s</name>\n        <label>%s</label>\n        <description>%s</description>\n"
            "        <author>%s</author>\n        <copyright>(c) %s</copyright>\n        <version>%s</version>\n        <license>MIT</license>\n    </meta>%s\n</manifest>\n"
            % (_xml(name), _xml(label[:255] or name), _xml(description[:255] or label or name), _xml(author), _xml(author), _xml(version),
               ("\n    <admin>%s\n    </admin>" % modules) if modules else ""))


# -- from the capability graph -----------------------------------------------------
def _label(v):
    if isinstance(v, dict):
        return v.get("en-GB") or v.get("default") or next((x for x in v.values() if isinstance(x, str)), "")
    if isinstance(v, list):
        return next((x for x in v if isinstance(x, str)), "")
    return v or ""


def from_graph(g, logic=None):
    """Surfaces of a Shopware package (or the bridge of another platform's) from its capability graph."""
    out = []
    for n in g.by_kind("config.card"):
        fields = []
        for f in n.config.get("input-field") or []:
            if not isinstance(f, dict) or not f.get("name"):
                continue
            t = str(f.get("type") or "text")
            t = {"single-select": "select", "multi-select": "multiselect", "checkbox": "bool", "switch": "bool",
                 "colorpicker": "color", "datetime": "date", "number": "float"}.get(t, t)
            opts = (f.get("options") or {}).get("option") if isinstance(f.get("options"), dict) else None
            opts = opts if isinstance(opts, list) else [opts] if opts else []
            fields.append(field(f["name"], t, _label(f.get("label")), f.get("defaultValue"), _label(f.get("helpText")),
                                {o.get("id"): _label(o.get("name")) for o in opts if isinstance(o, dict)},
                                str(f.get("required")) == "true", {"platform": "shopware", "type": f.get("type"), "name": f["name"]}))
        out.append(settings(_label(n.config.get("title")), fields, {"node": n.id}))
    tpl = [n for n in g.nodes.values() if n.kind == "storefront.template"]
    if tpl:
        out.append({"kind": "storefront", "title": "Storefront templates", "items": [
            {"key": f, "label": f.split("views/")[-1]} for n in tpl for f in (n.files or [n.id])][:80]})
    admin = [n for n in g.nodes.values() if n.kind in ("admin.bundle", "app.admin-module", "app.main-module", "app.action-button")]
    if admin:
        out.append({"kind": "admin", "title": "Administration", "items": [
            {"key": n.id, "label": _label(n.config.get("label")) or n.id.split(":")[-1], "kind": n.kind} for n in admin]})
    types = sorted({t for h in (logic or {}).get("hooks") or [] for t in h.get("types") or []})
    if types:
        out.append({"kind": "cart-lines", "title": "Line items in the cart", "items": [{"key": t, "label": t} for t in types]})
    return out
