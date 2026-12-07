"""The Shopware view of a graph, for LeanUI Studio.

The Lean part of a document says what an extension is. This part shows it with
LeanUI's own view nodes, so the Studio renders and edits it:

  Administration   config forms, custom fields, modules, action buttons
  Storefront       templates, CMS blocks, cookies
  Checkout         payment, shipping and tax providers
  Automation       flow actions and triggers, rule conditions, webhooks, scripts
  Data             custom entities, as a table and as an editable domain entity
  Logic            PHP services of a plugin as a dependency-injection graph

A view node is bound to one place in a capability's configuration. The binding
is not stored in the node: LeanUI may drop fields it does not know. It is found
again through the node id, which is derived from the capability and the place.

  build(g)              -> View: nodes, edges, bindings
  changes(old, new, …)  -> edit operations for what was changed in the Studio
"""
from __future__ import annotations

import copy
import hashlib
import re

from .patch import config_ops
from .xmlcodec import aslist

CONTROLS = ("input", "toggle", "select", "textarea")
_TOGGLE = ("bool", "checkbox", "switch")
_SELECT = ("single-select", "multi-select", "single-entity-select", "multi-entity-select")
_AREA = ("textarea", "text-area", "text-editor")
_INPUT = {"int": "number", "password": "password", "email": "email", "datetime": "date", "date": "date"}
_FROM_INPUT = {"number": "int", "password": "password", "date": "datetime", "range": "int", "checkbox": "bool"}
AREAS = (("admin", "Administration"), ("storefront", "Storefront"), ("checkout", "Checkout"),
         ("automation", "Automation"), ("data", "Data"))
ROWS = 14           # rows of a panel before it wraps into the next column
_LEAN = {"int": "Int", "bool": "Bool", "IntField": "Int", "BoolField": "Bool"}
_TAG = {"Int": "int", "Nat": "int", "Bool": "bool", "String": "string"}


def _id(key):
    return "zxv_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _ident(text, fallback="x"):
    s = re.sub(r"[^A-Za-z0-9_]+", "_", str(text or "")).strip("_")
    if not s:
        s = fallback
    return "n_" + s if s[0].isdigit() else s


def _words(text):
    return [w for w in re.split(r"[^A-Za-z0-9]+", str(text or "")) if w]


def camel(text, fallback="field"):
    w = _words(text)
    if not w:
        return fallback
    s = w[0][:1].lower() + w[0][1:] + "".join(x[:1].upper() + x[1:] for x in w[1:])
    return "f" + s if s[0].isdigit() else s


def snake(text, fallback="field"):
    s = "_".join(x.lower() for x in _words(text)) or fallback
    return "f_" + s if s[0].isdigit() else s


def pascal(text, fallback="Thing"):
    s = "".join(x[:1].upper() + x[1:] for x in _words(text)) or fallback
    return "C" + s if s[0].isdigit() else s


# -- places in a configuration -----------------------------------------------
def text_at(container, key, style):
    """Localised text in any of its encodings -> (text, path below the container).

    style "i": the typed codec ({"default": .., "de-DE": ..}); "x": the generic one
    (text, {"@lang": .., "#": ..}, or a list of those)."""
    value = container.get(key) if isinstance(container, dict) else None
    path = [key]
    while isinstance(value, list) and value:
        value, path = value[0], path + [0]
    if isinstance(value, str):
        return value, path
    if isinstance(value, dict):
        for k in ("default", "#", "en-GB"):
            if isinstance(value.get(k), str):
                return value[k], path + [k]
        for k, v in value.items():
            if k[:1] != "@" and isinstance(v, str):
                return v, path + [k]
    return "", [key, "default"] if style == "i" else [key]


def get(config, path):
    cur = config
    for part in path:
        try:
            cur = cur[part]
        except (KeyError, IndexError, TypeError):
            return None
    return cur


def put(config, path, value):
    cur = config
    for i, part in enumerate(path[:-1]):
        if isinstance(cur, list):
            cur = cur[part]
            continue
        if not isinstance(cur.get(part), (dict, list)):
            cur[part] = {}
        cur = cur[part]
    cur[path[-1]] = value


def items(container, tag):
    """Children with one tag: the typed codec keeps a list, the generic one a dict when there is one."""
    value = container.get(tag) if isinstance(container, dict) else None
    return value if isinstance(value, list) else [] if value is None else [value]


def item_path(container, at, tag, index):
    return at + [tag, index] if isinstance(container.get(tag), list) else at + [tag]


def store(container, tag, values, style):
    if not values:
        container.pop(tag, None)
    elif style == "x" and len(values) == 1:
        container[tag] = values[0]
    else:
        container[tag] = values


def append(container, tag, item, style):
    store(container, tag, items(container, tag) + [item], style)
    if isinstance(container.get("_order"), list):
        container["_order"].append(tag)


def delete(container, tag, index, style):
    values = list(items(container, tag))
    if index >= len(values):
        return
    del values[index]
    store(container, tag, values, style)
    order = container.get("_order")
    if isinstance(order, list):
        seen = -1
        for i, t in enumerate(order):
            seen += t == tag
            if t == tag and seen == index:
                del order[i]
                break


def sequence(container):
    """Children of a generically encoded element, in document order -> [(tag, item)]."""
    queues = dict((k, list(items(container, k))) for k in container if k[:1] != "@" and k not in ("#", "_order"))
    order = container.get("_order") or [k for k, q in queues.items() for _ in q]
    out = []
    for tag in order:
        if queues.get(tag):
            out.append((tag, queues[tag].pop(0)))
    for tag, q in queues.items():
        out += [(tag, item) for item in q]
    return out


def unsequence(pairs, keep=None):
    """[(tag, item)] -> generic encoding, with "_order" only when the order needs it."""
    d = dict((k, v) for k, v in (keep or {}).items() if k[:1] == "@" or k == "#")
    for tag, item in pairs:
        if tag in d:
            if not isinstance(d[tag], list):
                d[tag] = [d[tag]]
            d[tag].append(item)
        else:
            d[tag] = item
    default = [k for k, v in d.items() if k[:1] != "@" and k != "#" for _ in (v if isinstance(v, list) else [v])]
    if [t for t, _ in pairs] != default:
        d["_order"] = [t for t, _ in pairs]
    return d


# -- building ----------------------------------------------------------------
class View(object):
    def __init__(self):
        self.nodes, self.edges, self.bind = [], [], {}
        self.panels = {}        # area -> [panel], a panel being a list of rows [(lane0 node, lane1 node)]
        self.heads = {}         # area -> container node
        self.root = None
        self.shown = set()      # capability kinds that have at least one view node
        self._names, self._ids = set(), set()

    def name(self, text):
        base, i = _ident(text), 1
        name = base
        while name in self._names:
            i += 1
            name = "%s_%d" % (base, i)
        self._names.add(name)
        return name

    def node(self, key, name, node, bind=None):
        nid, i = _id(key), 1
        while nid in self._ids:
            i += 1
            nid = _id("%s#%d" % (key, i))
        self._ids.add(nid)
        node.update({"id": nid, "name": self.name(name), "x": 0, "y": 0})
        self.nodes.append(node)
        if bind:
            self.bind[nid] = bind
        return node

    def edge(self, a, port_a, b, port_b):
        self.edges.append({"id": "v%d" % (len(self.edges) + 1), "fromNode": a["id"], "fromPort": port_a,
                           "toNode": b["id"], "toPort": port_b})

    def child(self, parent, node):
        self.edge(parent, "children", node, "parent")
        return node


def _container(v, key, name, tag="section", variant="plain", layout="col"):
    return v.node(key, name, {"category": "view", "kind": "container", "tag": tag, "layout": layout,
                              "styleVariant": variant})


def _text(v, key, name, tag, text, bind=None):
    return v.node(key, name, {"category": "view", "kind": "text", "tag": tag, "staticText": text,
                              "prefixText": "", "suffixText": ""}, bind)


def _badge(v, key, name, label, variant="info", bind=None):
    return v.node(key, name, {"category": "view", "kind": "badge", "label": label or "-", "variant": variant}, bind)


def _card(v, key, name, title, subtitle="", footer="", bind=None):
    return v.node(key, name, {"category": "view", "kind": "card", "title": title or name, "subtitle": subtitle,
                              "footerText": footer, "elevated": True}, bind)


def _control(stype, label, placeholder="", options=None):
    label = label or "(no label)"
    if stype in _TOGGLE:
        return {"category": "view", "kind": "toggle", "label": label}
    if stype in _SELECT:
        return {"category": "view", "kind": "select", "label": label, "options": list(options or [])}
    if stype in _AREA:
        return {"category": "view", "kind": "textarea", "label": label, "placeholder": placeholder, "rows": 3}
    return {"category": "view", "kind": "input", "inputType": _INPUT.get(stype, "text"), "label": label,
            "placeholder": placeholder}


def _state(control, default):
    default = "" if default is None else str(default)
    if control["kind"] == "toggle":
        return "Bool", "true" if default.strip().lower() in ("true", "1") else "false"
    if control["kind"] == "input" and control["inputType"] == "number":
        return "Int", default.strip() if re.match(r"^-?\d+$", default.strip()) else "0"
    return "String", default


class _Builder(object):
    def __init__(self, g, can_edit):
        self.g, self.v, self.can_edit = g, View(), can_edit
        self.groups = {}        # (area, title) -> card that collects small things

    # -- panels and layout -------------------------------------------------
    def panel(self, area, card):
        v = self.v
        if v.root is None:
            v.root = _container(v, "root", "shopware", "main")
            v.root["_row"] = ("root",)
        if area not in v.heads:
            head = _container(v, "area/" + area, "area_" + area, "section", "bordered")
            v.heads[area] = head
            v.child(v.root, head)
            title = _text(v, "area/%s/title" % area, "title_" + area, "h2", dict(AREAS)[area])
            v.child(head, title)
            v.panels[area] = [[(None, title)]]
        v.child(v.heads[area], card)
        rows = [(None, card)]
        v.panels[area].append(rows)
        return rows

    def group(self, area, title, subtitle=""):
        key = (area, title)
        if key not in self.groups:
            card = _card(self.v, "group/%s/%s" % key, "card_" + title, title, subtitle)
            self.groups[key] = (card, self.panel(area, card))
        return self.groups[key]

    def bound(self, n, **binding):
        if not self.can_edit(n):
            return None
        binding["ref"] = n.id
        return binding

    # -- form fields -------------------------------------------------------
    def field(self, n, card, rows, key, at, tag, index, item, style, with_state):
        """One form field of a capability: a control, and a state for its default when it has one."""
        v, container = self.v, get(n.config, at)
        path = item_path(container, at, tag, index)
        attr = "" if style == "i" else "@"
        stype = item.get("type" if style == "i" else "@type") or (tag if style == "x" and tag != "input-field" else "text")
        fname = item.get("name") or item.get(attr + "name") or item.get("@name") or "%s%d" % (tag, index)
        label, lpath = text_at(item, "label", style)
        holder, hpath = text_at(item, "placeholder", style)
        if not holder:
            holder = text_at(item, "helpText", style)[0] or text_at(item, "help-text", style)[0]
            hpath = ["placeholder", "default"] if style == "i" else ["placeholder"]
        options, opath = [], path + ["options"]
        option_key = "id" if style == "i" else "@value"
        for o in items(item.get("options") or {}, "option"):
            options.append(text_at(o, "name", "x")[0] or str(o.get(option_key) or "") if isinstance(o, dict) else str(o))
        control = _control(stype, label or fname, holder, options)
        fields = {"label": path + lpath}
        if "placeholder" in control:
            fields["placeholder"] = path + hpath
        bind = self.bound(n, fields=fields, item={"at": at, "tag": tag, "index": index, "style": style},
                          type=path + ["type" if style == "i" else "@type"] if tag == "input-field" else None,
                          options={"at": opath, "key": option_key} if control["kind"] == "select" else None)
        node = v.child(card, v.node("%s|%s|%s" % (n.id, key, fname), "%s_%s" % (key, fname), control, bind))
        state = None
        if with_state:
            lean_type, init = _state(control, item.get("defaultValue"))
            state = v.node("%s|%s|%s|state" % (n.id, key, fname), "%s_%s_value" % (key, fname),
                           {"category": "viewmodel", "kind": "state", "leanType": lean_type, "initValue": init},
                           self.bound(n, fields={"initValue": path + ["defaultValue"]}))
            v.edge(state, "val", node, "checked" if control["kind"] == "toggle" else "value")
        rows.append((state, node))
        return node

    # -- capabilities ------------------------------------------------------
    def meta(self, n):
        v = self.v
        label, lpath = text_at(n.config, "label", "i")
        text, tpath = text_at(n.config, "description", "i")
        v.root = v.root or _container(v, "root", "shopware", "main")
        v.root["_row"] = ("root",)
        head = v.child(v.root, _text(v, n.id + "|label", "app_title", "h1", label or n.config.get("name") or "",
                                     self.bound(n, fields={"staticText": lpath})))
        sub = v.child(v.root, _text(v, n.id + "|description", "app_description", "p", text,
                                    self.bound(n, fields={"staticText": tpath})))
        head["_row"], sub["_row"] = ("head", 0), ("head", 1)

    def config_card(self, n):
        c = n.config
        title, tpath = text_at(c, "title", "i")
        card = _card(self.v, n.id, "config_" + str(c.get("name") or "card"), title or c.get("name") or "Configuration",
                     "Settings of the extension", "config.xml",
                     self.bound(n, fields={"title": tpath},
                                adds={"at": [], "tag": "input-field", "style": "i", "naming": "camel"}))
        rows = self.panel("admin", card)
        key = "cfg_" + str(c.get("name") or "card")
        for i, item in enumerate(items(c, "input-field")):
            if isinstance(item, dict):
                self.field(n, card, rows, key, [], "input-field", i, item, "i", True)
        for i, item in enumerate(items(c, "component")):
            if not isinstance(item, dict):
                continue
            label, lpath = text_at(item, "label", "i")
            name = item.get("name") or "component%d" % i
            hint = " ".join(x for x in (item.get("component"), item.get("entity")) if x)
            node = self.v.node("%s|component|%s" % (n.id, name), "%s_%s" % (key, name),
                               _control("text", label or name, hint),
                               self.bound(n, fields={"label": ["component", i] + lpath}))
            rows.append((None, self.v.child(card, node)))

    def custom_fields(self, n):
        c = n.config
        title, tpath = text_at(c, "label", "i")
        related = get(c, ["related-entities"])
        on = ", ".join(k for k in related if k[:1] != "_") if isinstance(related, dict) else ""
        card = _card(self.v, n.id, "fields_" + str(c.get("name") or "set"), title or c.get("name") or "Custom fields",
                     "Custom fields" + (" on " + on if on else ""), str(c.get("name") or ""),
                     self.bound(n, fields={"title": tpath},
                                adds={"at": ["fields"], "tag": None, "style": "x", "naming": "snake",
                                      "prefix": str(c.get("name") or "") + "_"}))
        rows = self.panel("admin", card)
        self.generic_fields(n, card, rows, "cf_" + str(c.get("name") or "set"), ["fields"])

    def generic_fields(self, n, card, rows, key, at):
        container = get(n.config, at)
        if not isinstance(container, dict):
            return
        count = {}
        for tag, item in sequence(container):
            i = count[tag] = count.get(tag, -1) + 1
            if isinstance(item, dict):
                self.field(n, card, rows, key, at, tag, i, item, "x", False)

    def action_button(self, n):
        card, rows = self.group("admin", "Action buttons", "Buttons in the Administration that call the app")
        label, lpath = text_at(n.config, "label", "i")
        where = " ".join(str(n.config.get(k) or "") for k in ("entity", "view")).strip()
        b = self.v.node(n.id, "button_" + str(n.config.get("action") or "action"),
                        {"category": "view", "kind": "button", "label": label or n.config.get("action") or "Action",
                         "variant": "primary"}, self.bound(n, fields={"label": lpath}))
        note = _badge(self.v, n.id + "|where", "on_" + str(n.config.get("action") or "action"), where or "-", "neutral")
        rows.append((None, self.v.child(card, b)))
        rows.append((None, self.v.child(card, note)))

    def module(self, n):
        c = n.config
        label, lpath = text_at(c, "label", "i")
        fields = {"subtitle": ["source"]}
        if n.kind == "app.admin-module":
            fields["title"] = lpath
        card = _card(self.v, n.id, "module_" + str(c.get("name") or "main"),
                     label or c.get("name") or "Main module", str(c.get("source") or ""),
                     " ".join("%s: %s" % (k, c[k]) for k in ("parent", "position") if c.get(k)),
                     self.bound(n, fields=fields))
        rows = self.panel("admin", card)
        rows.append((None, self.v.child(card, _badge(self.v, n.id + "|kind", "iframe_" + str(c.get("name") or "main"),
                                                    "Administration module (iframe)", "info"))))

    def provider(self, n, what):
        c = n.config
        name, npath = text_at(c, "name", "i")
        text, tpath = text_at(c, "description", "i")
        fields = {"title": npath} if isinstance(c.get("name"), dict) else {"title": ["name"]}
        if text:
            fields["subtitle"] = tpath
        card = _card(self.v, n.id, "%s_%s" % (snake(what), c.get("identifier") or "x"),
                     name or c.get("identifier") or what, text, str(c.get("identifier") or ""),
                     self.bound(n, fields=fields))
        rows = self.panel("checkout", card)
        urls = [k for k in c if k.endswith("-url") and c.get(k)]
        rows.append((None, self.v.child(card, _badge(
            self.v, n.id + "|kind", "%s_kind_%s" % (snake(what), c.get("identifier") or "x"),
            what + (": " + ", ".join(u[:-4] for u in urls) if urls else ""), "success"))))

    def cms_block(self, n):
        c = n.config
        label, lpath = text_at(c, "label", "i")
        card = _card(self.v, n.id, "cms_" + str(c.get("name") or "block"), label or c.get("name") or "CMS block",
                     "CMS block" + (" in " + str(c["category"]) if c.get("category") else ""), str(c.get("name") or ""),
                     self.bound(n, fields={"title": lpath}))
        rows = self.panel("storefront", card)
        for i, slot in enumerate(items(c.get("slots") or {}, "slot")):
            if isinstance(slot, dict):
                text = "slot %s: %s" % (slot.get("@name") or i, slot.get("@type") or "?")
                rows.append((None, self.v.child(card, _badge(self.v, "%s|slot|%d" % (n.id, i),
                                                            "slot_%s_%s" % (c.get("name"), slot.get("@name") or i),
                                                            text, "info"))))

    def template(self, n):
        c = n.config
        card = _card(self.v, n.id, "template_" + str(c.get("template") or "x").split("/")[-1],
                     str(c.get("template") or "").split("/")[-1], str(c.get("template") or ""),
                     "extends " + str(c["extends"]) if c.get("extends") else "Twig template")
        rows = self.panel("storefront", card)
        for i, block in enumerate(c.get("blocks") or []):
            rows.append((None, self.v.child(card, _badge(self.v, "%s|block|%d" % (n.id, i), "block_" + str(block),
                                                        "block " + str(block), "neutral"))))

    # -- capabilities that are declarations: shown, and labelled where they have a label ------
    def document(self, n):
        c = n.config
        label, lpath = text_at(c, "label", "i")
        card = _card(self.v, n.id, "document_" + str(c.get("identifier") or "x"),
                     label or c.get("identifier") or "Document", "Document type", str(c.get("identifier") or ""),
                     self.bound(n, fields={"title": lpath}))
        rows = self.panel("checkout", card)
        for fmt in aslist((c.get("formats") or {}).get("format")):
            rows.append((None, self.v.child(card, _badge(
                self.v, "%s|format|%s" % (n.id, fmt), "format_%s_%s" % (c.get("identifier"), fmt), str(fmt), "info"))))

    def mcp(self, n):
        c, what = n.config, n.kind.rsplit("-", 1)[1]
        label, lpath = text_at(c, "label", "i")
        text, tpath = text_at(c, "description", "i")
        fields = {"title": lpath}
        if text:
            fields["subtitle"] = tpath
        card = _card(self.v, n.id, "mcp_%s_%s" % (what, c.get("name") or "x"), label or c.get("name") or what,
                     text, "MCP %s %s" % (what, c.get("name") or ""), self.bound(n, fields=fields))
        rows = self.panel("automation", card)
        for i, prop in enumerate(items(c.get("input-schema") or {}, "property")):
            if isinstance(prop, dict):
                text = "%s: %s%s" % (prop.get("@name") or i, prop.get("@type") or "string",
                                     " (required)" if prop.get("@required") == "true" else "")
                rows.append((None, self.v.child(card, _badge(
                    self.v, "%s|input|%d" % (n.id, i), "input_%s_%s" % (c.get("name"), prop.get("@name") or i),
                    text, "info"))))
        for priv in aslist((c.get("required-privileges") or {}).get("privilege")):
            rows.append((None, self.v.child(card, _badge(
                self.v, "%s|priv|%s" % (n.id, priv), "needs_%s_%s" % (c.get("name"), priv), "needs " + str(priv),
                "warning"))))

    def admin_ui(self, n):
        c = n.config
        card = _card(self.v, n.id, "pages_" + str(c.get("name") or "entity"), str(c.get("name") or "Entity"),
                     "Administration pages for a custom entity",
                     " ".join("%s: %s" % (k, c[k]) for k in ("navigation-parent", "position", "icon") if c.get(k)))
        rows = self.panel("admin", card)
        columns = items((c.get("listing") or {}).get("columns") or {}, "column") if isinstance(c.get("listing"), dict) else []
        for i, col in enumerate(columns):
            if isinstance(col, dict):
                rows.append((None, self.v.child(card, _badge(
                    self.v, "%s|column|%d" % (n.id, i), "column_%s_%s" % (c.get("name"), col.get("@ref") or i),
                    "list column " + str(col.get("@ref") or i), "neutral" if col.get("@hidden") == "true" else "info"))))
        tabs = items((c.get("detail") or {}).get("tabs") or {}, "tab") if isinstance(c.get("detail"), dict) else []
        for i, tab in enumerate(tabs):
            for j, sub in enumerate(items(tab, "card") if isinstance(tab, dict) else []):
                refs = [f.get("@ref") for f in items(sub, "field") if isinstance(f, dict)] if isinstance(sub, dict) else []
                rows.append((None, self.v.child(card, _badge(
                    self.v, "%s|detail|%d|%d" % (n.id, i, j),
                    "detail_%s_%s_%s" % (c.get("name"), tab.get("@name") or i, sub.get("@name") if isinstance(sub, dict) else j),
                    "%s / %s: %s" % (tab.get("@name") or i, sub.get("@name") if isinstance(sub, dict) else j,
                                     ", ".join(str(r) for r in refs)), "success"))))

    def declared(self, n):
        """Small declarations: one badge each, collected on a card per topic."""
        c, v = n.config, self.v

        def badge(area, title, subtitle, key, name, label, variant="info"):
            card, rows = self.group(area, title, subtitle)
            rows.append((None, v.child(card, _badge(v, "%s|%s" % (n.id, key), name, label, variant))))

        if n.kind == "app.permissions":
            by_entity = {}
            for op in ("read", "create", "update", "delete", "crud"):
                for entity in aslist(c.get(op)):
                    by_entity.setdefault(entity, []).append(op)
            for entity in sorted(by_entity):
                badge("data", "Permissions", "What the app may read and write", "perm|" + entity, "may_" + entity,
                      "%s: %s" % (entity, ", ".join(by_entity[entity])),
                      "info" if by_entity[entity] == ["read"] else "warning")
            for priv in aslist(c.get("permission")):
                badge("data", "Permissions", "What the app may read and write", "priv|" + priv, "may_" + priv,
                      str(priv), "warning")
        elif n.kind == "app.allowed-hosts":
            for host in aslist(c.get("host")):
                badge("data", "Allowed hosts", "Hosts the shop may call for this app", "host|" + host,
                      "host_" + host, str(host), "neutral")
        elif n.kind == "app.requirements":
            for flag in aslist(c.get("requirements")):
                badge("data", "Requirements", "What the shop has to offer", "req|" + flag, "requires_" + flag,
                      str(flag), "warning")
        elif n.kind == "app.setup":
            badge("data", "Registration", "Handshake between shop and app backend", "setup", "registration",
                  re.sub(r"^https?://", "", str(c.get("registrationUrl") or "-")), "info")
        elif n.kind == "app.gateways":
            for key in ("checkout", "context", "inAppPurchases"):
                if c.get(key):
                    badge("checkout", "Gateways", "Backend calls during checkout", "gateway|" + key, "gateway_" + key,
                          "%s -> %s" % (key, re.sub(r"^https?://", "", str(c[key])).split("/")[0]), "success")
        elif n.kind == "app.storefront":
            if c.get("template-load-priority") not in (None, ""):
                badge("storefront", "Templates", "How the app's templates are loaded", "priority",
                      "template_priority", "load priority %s" % c["template-load-priority"], "neutral")
            for seo in aslist(c.get("seo-url")) + aslist(c.get("entity-seo-url")):
                if isinstance(seo, dict):
                    path = text_at(seo, "path", "i")[0] or seo.get("default-template") or ""
                    badge("storefront", "SEO URLs", "Readable URLs the app adds", "seo|" + str(seo.get("name")),
                          "seo_" + str(seo.get("name")), "%s%s: %s" % (
                              seo.get("name"), " (%s)" % seo["entity"] if seo.get("entity") else "", path), "info")
        elif n.kind == "theme.config":
            badge("storefront", "Theme", "Theme configuration", "theme", "theme_" + str(c.get("name") or "theme"),
                  "%s: %s config fields" % (c.get("name") or "theme", c.get("configFields") or 0), "success")
        elif n.kind in ("storefront.bundle", "admin.bundle", "storefront.component-assets"):
            what = {"storefront.bundle": "Storefront JavaScript and styles", "admin.bundle": "Administration code",
                    "storefront.component-assets": "Component scripts and styles"}[n.kind]
            badge("storefront" if n.kind != "admin.bundle" else "admin", "Code", "Source files, carried as they are",
                  "code", "code_" + n.kind.replace(".", "_"), "%s: %s files" % (what, c.get("files") or len(n.files)),
                  "neutral")
        elif n.kind == "i18n.snippets":
            badge("storefront", "Snippets", "Translations", "snippets", "snippets_" + str(c.get("file") or "x"),
                  "%s: %s keys" % (c.get("locale") or c.get("file"), c.get("keys") if c.get("keys") is not None else "?"),
                  "neutral")

    def cookie(self, n):
        c = n.config
        if n.kind == "app.cookie-group":
            card = _card(self.v, n.id, "cookies_" + str(c.get("snippet-name") or "group"),
                         str(c.get("snippet-name") or "Cookie group"), str(c.get("snippet-description") or ""),
                         "Cookie consent", self.bound(n, fields={"title": ["snippet-name"]}))
            rows = self.panel("storefront", card)
            entries = c.get("entries") if isinstance(c.get("entries"), dict) else {}
            for i, e in enumerate(items(entries, "cookie")):
                if isinstance(e, dict):
                    t = self.v.node("%s|cookie|%d" % (n.id, i), "cookie_" + str(e.get("cookie") or i),
                                    {"category": "view", "kind": "toggle",
                                     "label": str(e.get("snippet-name") or e.get("cookie") or "cookie")},
                                    self.bound(n, fields={"label": item_path(entries, ["entries"], "cookie", i)
                                                          + ["snippet-name"]}))
                    rows.append((None, self.v.child(card, t)))
            return
        card, rows = self.group("storefront", "Cookies", "Cookie consent entries")
        t = self.v.node(n.id, "cookie_" + str(c.get("cookie") or "x"),
                        {"category": "view", "kind": "toggle", "label": str(c.get("snippet-name") or c.get("cookie") or "cookie")},
                        self.bound(n, fields={"label": ["snippet-name"]}))
        rows.append((None, self.v.child(card, t)))

    def flow_action(self, n):
        meta = n.config.get("meta") if isinstance(n.config.get("meta"), dict) else {}
        label, lpath = text_at(meta, "label", "i")
        card = _card(self.v, n.id, "flow_" + str(meta.get("name") or "action"), label or meta.get("name") or "Flow action",
                     str(meta.get("url") or ""), "Flow action",
                     self.bound(n, fields={"title": ["meta"] + lpath, "subtitle": ["meta", "url"]},
                                adds={"at": ["config"], "tag": "input-field", "style": "x", "naming": "camel"}))
        rows = self.panel("automation", card)
        self.generic_fields(n, card, rows, "flow_" + str(meta.get("name") or "action"), ["config"])

    def rule(self, n):
        c = n.config
        name, npath = text_at(c, "name", "i")
        card = _card(self.v, n.id, "rule_" + str(c.get("identifier") or "x"), name or c.get("identifier") or "Rule",
                     "Rule condition" + (" in " + str(c["group"]) if c.get("group") else ""),
                     "script " + str(c.get("script") or "-"),
                     self.bound(n, fields={"title": npath},
                                adds={"at": ["constraints"], "tag": None, "style": "x", "naming": "camel"}))
        rows = self.panel("automation", card)
        self.generic_fields(n, card, rows, "rule_" + str(c.get("identifier") or "x"), ["constraints"])

    def small(self, n):
        c, v = n.config, self.v
        if n.kind == "app.webhook":
            card, rows = self.group("automation", "Webhooks", "Events the shop sends to the app")
            host = re.sub(r"^https?://", "", str(c.get("url") or "")).split("/")[0]
            node = _badge(v, n.id, "webhook_" + str(c.get("name") or "x"), "%s -> %s" % (c.get("event"), host), "info")
        elif n.kind == "app.flow-trigger":
            card, rows = self.group("automation", "Flow triggers", "Events the app adds to the Flow Builder")
            node = _badge(v, n.id, "trigger_" + str(c.get("name") or "x"), str(c.get("name") or "trigger"), "success")
        else:
            card, rows = self.group("automation", "App scripts", "Twig scripts that run inside the shop")
            node = _badge(v, n.id, "script_" + str(c.get("file") or "x"), "%s: %s" % (c.get("hook"), c.get("file")),
                          "warning")
        rows.append((None, v.child(card, node)))

    def entity(self, n, editable):
        v, c = self.v, n.config
        if n.kind == "php.entity-definition":
            ent = c.get("entity") or {}
            name = ent.get("name")
            fields = [(f["storage"], _LEAN.get(f.get("type"), "String"), "Required" in (f.get("flags") or []),
                       f.get("type") == "IdField", None) for f in ent.get("fields") or [] if f.get("storage")]
        else:
            name, fields = c.get("name"), []
            for tag, item in sequence(c.get("fields") if isinstance(c.get("fields"), dict) else {}):
                if isinstance(item, dict) and isinstance(item.get("@name"), str):
                    many = tag in ("many-to-one", "one-to-one")
                    fields.append((item["@name"], _LEAN.get(tag, "String"), item.get("@required") == "true", False,
                                   item.get("@reference") if many else None))
        if not name:
            return None
        if not any(primary for _, _, _, primary, _ in fields):
            fields.insert(0, ("id", "String", True, True, None))     # Shopware adds the id column itself
        seen, defs = set(), []
        for fname, ftype, required, primary, reference in fields:
            safe = _ident(fname, "field")
            while safe in seen:
                safe += "_"
            seen.add(safe)
            d = {"name": safe, "type": ftype, "columnName": fname}
            if required:
                d["required"] = True
            if primary:
                d["primaryKey"] = True
            if reference:
                d["foreignKey"] = {"targetSource": reference, "targetField": "id"}
            defs.append(d)
        bind = self.bound(n, entity=True) if editable and n.kind == "app.custom-entity" else None
        return v.node("entity|" + n.id, name, {
            "category": "domain", "kind": "domain_entity", "entityKind": "entity", "tableName": name, "fields": defs,
            "invariants": [], "description": "Entity of %s. %s" % (
                n.id, "Fields can be added, renamed, retyped and removed." if bind else "View only.")}, bind)

    def entity_table(self, n, entity):
        v, name = self.v, entity["tableName"]
        card = _card(v, n.id + "|card", "data_" + name, name, "Custom entity", "%d fields" % len(entity["fields"]))
        rows = self.panel("data", card)
        cols = [f for f in entity["fields"] if not f.get("primaryKey")][:6] or entity["fields"][:1]
        coll = v.node(n.id + "|rows", "rows_" + name, {
            "category": "viewmodel", "kind": "collection", "itemName": "row",
            "schema": [{"name": f["name"], "type": f["type"]} for f in entity["fields"]], "initialRows": []})
        table = v.child(card, v.node(n.id + "|table", "table_" + name, {
            "category": "view", "kind": "table", "striped": True, "sortable": True, "emptyText": "No " + name + " yet",
            "columns": [{"key": f["name"], "header": f.get("columnName") or f["name"]} for f in cols]}))
        v.edge(coll, "items", table, "rows")
        rows.append((coll, table))


_DISPATCH = {
    "config.card": "config_card", "app.custom-field-set": "custom_fields", "app.action-button": "action_button",
    "app.admin-module": "module", "app.main-module": "module", "app.cms-block": "cms_block",
    "storefront.template": "template", "app.cookie": "cookie", "app.cookie-group": "cookie",
    "app.flow-action": "flow_action", "app.rule-condition": "rule", "app.webhook": "small",
    "app.flow-trigger": "small", "app.script": "small",
    "app.document-type": "document", "app.mcp-tool": "mcp", "app.mcp-prompt": "mcp", "app.mcp-resource": "mcp",
    "app.entity-admin-ui": "admin_ui",
    "app.permissions": "declared", "app.allowed-hosts": "declared", "app.requirements": "declared",
    "app.setup": "declared", "app.gateways": "declared", "app.storefront": "declared", "theme.config": "declared",
    "storefront.bundle": "declared", "admin.bundle": "declared", "storefront.component-assets": "declared",
    "i18n.snippets": "declared",
}
# Kinds without a place in the view: they hold no behaviour of the running app.
NOT_SHOWN = ("config.tab", "config.fragment", "app.base-app-url", "app.local-manifest", "asset.static", "asset.data",
             "meta.docs", "dev.tests", "dev.tooling", "residual", "app.fragment")
_PROVIDERS = {"app.payment-method": "Payment method", "app.shipping-method": "Shipping method",
              "app.tax-provider": "Tax provider"}


LOGIC = ("php.decorator", "php.subscriber", "php.controller", "php.task-handler", "php.scheduled-task",
         "php.message-handler", "php.command", "php.service", "php.plugin-class")
LOGIC_LIMIT = 60


def _logic(g, v):
    """PHP classes of a plugin that carry behaviour, as LeanUI domain nodes. Derived from code; view only.

    Large plugins are cut to the LOGIC_LIMIT most telling classes: decorators and subscribers first."""
    out, by_token = [], {}
    php = [n for n in g.nodes.values() if n.config.get("class")
           and (n.kind in LOGIC or (n.kind.startswith("php.") and isinstance(n.config.get("service"), dict)))]
    php.sort(key=lambda n: LOGIC.index(n.kind) if n.kind in LOGIC else len(LOGIC))
    names = set()
    for n in php[:LOGIC_LIMIT]:
        cls = pascal(str(n.config["class"]).split("\\")[-1])
        base, i = cls, 1
        while cls in names:
            i += 1
            cls = "%s%d" % (base, i)
        names.add(cls)
        service = n.config.get("service") if isinstance(n.config.get("service"), dict) else {}
        by_token[n.config["class"]] = by_token[service.get("id") or n.config["class"]] = (n, cls)
        out.append((n, cls))
    made, uses = {}, {}
    for n, cls in out:
        mine, external = [], []
        for d in n.deps:
            kind, _, token = d.partition(":")
            hit = by_token.get(token)
            if hit and hit[0] is not n and hit not in mine:
                mine.append(hit)
            elif not hit and kind == "service":
                external.append(token.split("\\")[-1])
        uses[n.id] = mine
        events = [e.split(":", 2)[2] for e in n.effects if e.startswith("event:subscribe:")]
        routes = [e.split(":", 2)[2] for e in n.effects if e.startswith("route:define:")]
        methods = [{"name": _ident("on_" + e.split("\\")[-1]), "params": "", "returnType": "Bool", "bodyExpr": ""}
                   for e in events] + \
                  [{"name": _ident("route_" + r.strip("/")), "params": "", "returnType": "String", "bodyExpr": ""} for r in routes]
        seen = set()
        methods = [m for m in methods if not (m["name"] in seen or seen.add(m["name"]))]
        text = "%s, %s. %s" % (n.kind, n.tier, n.config["class"])
        if external:
            text += " Uses core services: " + ", ".join(sorted(set(external))) + "."
        other = [e for e in n.effects if not e.startswith(("event:subscribe:", "route:define:"))]
        if other:
            text += " Effects: " + ", ".join(other[:8]) + "."
        made[n.id] = v.node("logic|" + n.id, cls, {
            "category": "domain", "kind": "service_class", "className": cls,
            "lifetime": "transient" if (n.config.get("service") or {}).get("shared") == "false" else "singleton",
            "constructorDeps": [], "methods": methods, "description": text + " Derived from code: view only."})
    # Dependencies between the plugin's own services; an edge that would close a cycle is left out.
    reach = {}

    def reaches(a, b, seen=None):
        seen = seen or set()
        if a == b:
            return True
        seen.add(a)
        return any(reaches(x, b, seen) for x in reach.get(a, ()) if x not in seen)

    for n, cls in out:
        for dep, dep_cls in uses[n.id]:
            if reaches(dep.id, n.id) or dep_cls in made[n.id]["constructorDeps"]:
                continue
            reach.setdefault(n.id, set()).add(dep.id)
            made[n.id]["constructorDeps"].append(dep_cls)
            v.edge(made[dep.id], "service", made[n.id], "inject")
    contracts = []
    for n, cls in out:
        target = next((e.split(":", 2)[2] for e in n.effects if e.startswith("service:decorate:")), None)
        if not target:
            continue
        iface = pascal(str(target).split("\\")[-1].split(".")[-1])
        while iface in names:
            iface += "Contract"
        names.add(iface)
        contract = v.node("logic|contract|" + n.id, iface, {
            "category": "domain", "kind": "service_contract", "interfaceName": iface,
            "namespace": "\\".join(str(target).split("\\")[:-1]), "methods": [],
            "description": "Shopware core service %s, decorated by %s." % (target, cls)})
        made[n.id]["implementsContract"] = iface
        v.edge(contract, "contract", made[n.id], "contract")
        contracts.append(contract)
    return contracts + [made[n.id] for n, _ in out]


def build(g, can_edit, source=None):
    """The Shopware view of the app graph `g`. -> (View, entities, logic)

    can_edit(node): is the node's configuration what its files are generated from?
    source: the plugin the app was projected from; its entities and services are shown read-only.
    """
    b = _Builder(g, can_edit)
    entities = []
    for n in g.nodes.values():
        before = len(b.v.nodes)
        if n.kind == "app.meta":
            b.meta(n)
        elif n.kind in _DISPATCH:
            getattr(b, _DISPATCH[n.kind])(n)
        elif n.kind in _PROVIDERS:
            b.provider(n, _PROVIDERS[n.kind])
        elif n.kind == "app.custom-entity":
            e = b.entity(n, True)
            if e:
                b.entity_table(n, e)
                entities.append(e)
        if len(b.v.nodes) > before:
            b.v.shown.add(n.kind)
    logic = []
    if source is not None:
        b.g = source
        entities = [e for e in (b.entity(n, False) for n in source.nodes.values()
                                if n.kind == "php.entity-definition") if e] + entities
        logic = _logic(source, b.v)
    _layout(b.v, entities, logic)
    return b.v, entities, logic


def _layout(v, entities, logic):
    """Positions relative to the view's own origin; lean.specgraph moves the blocks into place."""
    placed = set(id(n) for n in entities + logic)
    x = 0
    for area, _ in AREAS:
        panels = v.panels.get(area)
        if not panels:
            continue
        v.heads[area]["x"], v.heads[area]["y"] = x, 240
        for rows in panels:
            for r, (state, node) in enumerate(rows):
                col, row = r // ROWS, r % ROWS
                for lane, item in enumerate((state, node)):
                    if item is not None:
                        item["x"], item["y"] = x + col * 540 + lane * 270, 380 + row * 150
            x += ((len(rows) - 1) // ROWS + 1) * 540 + 60
        x += 80
    for n in v.nodes:
        row = n.pop("_row", None)
        if row == ("root",):
            n["x"], n["y"] = 0, 0
        elif row:
            n["x"], n["y"] = 270 + row[1] * 270, 0
    v.width = max(x, 600)
    v.view_nodes = [n for n in v.nodes if id(n) not in placed]


# -- reading changes back ----------------------------------------------------
def _new_field(adds, node, state, taken):
    """Configuration of a field that was added in the Studio."""
    style, kind = adds["style"], node.get("kind")
    label = str(node.get("label") or "Field")
    make = camel if adds.get("naming") == "camel" else snake
    name = base = adds.get("prefix", "") + make(label)
    i = 1
    while name in taken:
        i += 1
        name = "%s%d" % (base, i)
    if kind == "toggle":
        stype = "bool"
    elif kind == "select":
        stype = "single-select"
    elif kind == "textarea":
        stype = "textarea" if adds["tag"] == "input-field" else "text-area"
    else:
        stype = _FROM_INPUT.get(node.get("inputType"), "text")
    default = str(state.get("initValue") or "") if state else ""
    if style == "i":
        item = {"type": stype, "name": name, "label": {"default": label}}
        if node.get("placeholder"):
            item["placeholder"] = {"default": str(node["placeholder"])}
        if default and default != "false":
            item["defaultValue"] = default
        if kind == "select":
            item["options"] = {"option": [{"id": snake(o, "option"), "name": str(o)} for o in node.get("options") or []]}
        return adds["tag"], item
    if adds["tag"]:                                   # generic <input-field type="...">
        item = {"@type": stype, "name": name, "label": label}
        if node.get("placeholder"):
            item["place-holder"] = str(node["placeholder"])
        if kind == "select":
            item["options"] = {"option": [{"@value": snake(o, "option"), "name": str(o)}
                                          for o in node.get("options") or []]}
        return adds["tag"], item
    item = {"@name": name, "label": label}             # the tag is the type: <text name="...">
    if node.get("placeholder"):
        item["placeholder"] = str(node["placeholder"])
    if kind == "select":
        item["options"] = {"option": [{"@value": snake(o, "option"), "name": str(o)} for o in node.get("options") or []]}
    return stype, item


def _set_options(config, spec, names):
    """Options of a select, from the names shown in the Studio. An option keeps its value when it is only
    moved or renamed; a name that is new gets a new option."""
    holder = get(config, spec["at"])
    if not isinstance(holder, dict):
        holder = {}
        put(config, spec["at"], holder)
    old = [o for o in items(holder, "option") if isinstance(o, dict)]
    by_name = {}
    for o in old:
        by_name.setdefault(text_at(o, "name", "x")[0], o)
    renamed = len(names) == len(old)
    new = []
    for i, name in enumerate(names):
        if name in by_name:
            o = copy.deepcopy(by_name[name])
        elif renamed and text_at(old[i], "name", "x")[0] not in names:
            o = copy.deepcopy(old[i])
        else:
            o = {spec["key"]: snake(name, "option")}
        put(o, text_at(o, "name", "x")[1], str(name))
        new.append(o)
    store(holder, "option", new, "x")


def _entity_fields(config, fields, log, ref):
    """Rebuild <fields> of a custom entity from the fields of its domain node."""
    old = config.get("fields") if isinstance(config.get("fields"), dict) else {}
    pairs = sequence(old)
    by_name = dict((item.get("@name"), i) for i, (tag, item) in enumerate(pairs) if isinstance(item, dict))
    out, used = [], set()
    for f in fields:
        if f.get("primaryKey") and (f.get("columnName") or f.get("name")) == "id":
            continue
        column, name = f.get("columnName"), str(f.get("name") or "")
        i = by_name.get(column) if column in by_name else by_name.get(name)
        if i is None or i in used:
            tag = _TAG.get(f.get("type"), "string")
            item = {"@name": snake(column or name)}
            if f.get("foreignKey") and f["foreignKey"].get("targetSource"):
                tag, item = "many-to-one", {"@name": snake(column or name),
                                            "@reference": str(f["foreignKey"]["targetSource"]),
                                            "@on-delete": "set-null"}
            item["@store-api-aware"] = "true"
        else:
            used.add(i)
            tag, item = pairs[i][0], copy.deepcopy(pairs[i][1])
            if name and name != _ident(item["@name"], "field"):
                item["@name"] = snake(name)                        # renamed in the Studio
            if _LEAN.get(tag, "String") != f.get("type") and tag not in ("many-to-one", "one-to-one", "one-to-many",
                                                                        "many-to-many"):
                tag = _TAG.get(f.get("type"), tag)
        if f.get("required"):
            item["@required"] = "true"
        else:
            item.pop("@required", None)
        out.append((tag, item))
    if not out:
        log.append(("skipped", ref, "an entity needs at least one field"))
        return
    config["fields"] = unsequence(out, old)


def changes(old_doc, new_doc, bind, g, log=None):
    """Edit operations for what the Studio changed in the Shopware view.

    old_doc: the document as exported from the bundle; new_doc: the edited one;
    bind: the bindings of old_doc; g: the graph the bindings point into.
    """
    log = [] if log is None else log
    old = dict((n["id"], n) for n in old_doc.get("nodes", []))
    new = dict((n.get("id"), n) for n in new_doc.get("nodes", []))
    if not any(nid in new for nid in bind):
        return []                                    # the document carries no Shopware view (e.g. Lean text)
    work = {}

    def config(ref):
        if ref not in work:
            work[ref] = copy.deepcopy(g.nodes[ref].config)
        return work[ref]

    removed = []
    for nid, b in bind.items():
        if b["ref"] not in g.nodes or nid not in old:
            continue
        before, after = old[nid], new.get(nid)
        if after is None:
            if b.get("item"):
                removed.append(b)
            continue
        for field, path in (b.get("fields") or {}).items():
            if after.get(field) != before.get(field):
                put(config(b["ref"]), path, "" if after.get(field) is None else str(after.get(field)))
        if b.get("options") and after.get("options") != before.get("options"):
            _set_options(config(b["ref"]), b["options"], [str(o) for o in after.get("options") or []])
        if b.get("type") and after.get("kind") == "input" and after.get("inputType") != before.get("inputType"):
            put(config(b["ref"]), b["type"], _FROM_INPUT.get(after.get("inputType"), "text"))
        if b.get("entity") and after.get("fields") != before.get("fields"):
            _entity_fields(config(b["ref"]), after.get("fields") or [], log, b["ref"])

    parent, feeds = {}, {}
    for e in new_doc.get("edges", []):
        if e.get("toPort") == "parent":
            parent[e.get("toNode")] = e.get("fromNode")
        elif e.get("toPort") in ("value", "checked"):
            feeds[e.get("toNode")] = e.get("fromNode")
    for nid, node in new.items():
        if nid in old or node.get("kind") not in CONTROLS:
            continue
        b = bind.get(parent.get(nid))
        if not b or not b.get("adds") or b["ref"] not in g.nodes:
            continue
        c = config(b["ref"])
        holder = get(c, b["adds"]["at"]) if b["adds"]["at"] else c
        if not isinstance(holder, dict):
            holder = {}
            put(c, b["adds"]["at"], holder)
        taken = set()
        for tag, values in holder.items():
            for item in values if isinstance(values, list) else [values]:
                if isinstance(item, dict):
                    taken.add(item.get("name") or item.get("@name"))
        tag, item = _new_field(b["adds"], node, new.get(feeds.get(nid)), taken)
        append(holder, tag, item, b["adds"]["style"])

    for b in sorted(removed, key=lambda b: -b["item"]["index"]):
        c = config(b["ref"])
        holder = get(c, b["item"]["at"]) if b["item"]["at"] else c
        if isinstance(holder, dict):
            delete(holder, b["item"]["tag"], b["item"]["index"], b["item"]["style"])

    ops = []
    for ref, c in work.items():
        ops += config_ops(ref, g.nodes[ref].config, c)
    return ops
