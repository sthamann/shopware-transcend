"""Veyndo target: a Shopware extension as a Veyndo app package.

    graph  ->  manifest.json  +  one step per capability saying what became of it

Veyndo apps are reviewed manifests: owned entities, managed list/save actions,
native views on admin and storefront surfaces, settings, event subscriptions,
and an operator-run service for everything that is code. There is no PHP, no
Twig and no JavaScript in a package, so the same split applies as for a cloud
app: declarations convert, logic moves to the service or stays open.

For a plugin the converter works on the projected app (see cloud.py): what the
projection could express declaratively is what Veyndo can take.

`validate` mirrors the rules of Veyndo's manifest compiler
(extensions/services/app-storage/model) as far as this converter uses them. It
is a mirror written from the source, not the compiler itself.
"""
from __future__ import annotations

import re

from . import studio
from .cloud import project
from .xmlcodec import aslist

IDENT = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
RESERVED_IDS = ("engraving", "paypal", "shopware_payments", "stripe", "storyfront", "google_analytics", "gmail",
                "slack", "email", "manual", "simulated")
RESERVED_FIELDS = ("tenant", "id", "revision")
CATEGORIES = ("commerce", "payment", "api", "ai", "design", "operations")
FIELD_KINDS = ("string", "integer", "boolean", "json", "date", "datetime", "money", "decimal", "image", "file",
               "richtext", "relations")
HANDLERS = ("list", "save", "service", "configurations", "configure", "emit", "submit", "payment_onboarding",
            "payment_command", "job", "assets", "asset_preview", "asset_upload")
PERMISSIONS = (
    "data.read", "data.write", "storefront.slot", "admin.slot", "service.call", "events.read", "events.publish",
    "events.send", "knowledge.write", "payments.provider", "orders.read", "orders.import", "payments.record",
    "payments.instructions.read", "channels.read", "documents.read", "documents.create", "deliveries.write",
    "b2b.read", "b2b.manage", "customers.read", "customers.write", "settings.read", "products.read",
    "products.write", "reviews.write", "promotions.write", "jobs.read", "jobs.write", "commerce.hooks",
    "commerce.lifecycle", "assets.read", "assets.write", "customers.pii", "events:self")
SCOPES = (
    "overview.read", "assistant.use", "automation.read", "automation.manage", "channels.read", "channels.manage",
    "developer.read", "developer.manage", "environments.read", "environments.manage", "knowledge.write",
    "ai.manage", "apps.read", "pos.use", "b2b.read", "b2b.manage", "catalog.read", "catalog.write", "orders.read",
    "orders.write", "customers.read", "customers.pii", "customers.write", "documents.read", "documents.create",
    "payments.read", "payments.manage", "team.manage", "settings.read", "settings.write", "apps.manage",
    "knowledge.read")
LOCATIONS = (
    "admin.navigation", "admin.assistant", "admin.b2b.company", "admin.b2b.unit", "account.b2b",
    "admin.pos.catalog", "admin.pos.cart", "admin.pos.receipt", "admin.order", "admin.product",
    "admin.product.general", "admin.product.tab", "admin.customer", "admin.order.general", "storefront.page",
    "storefront.block", "storefront.home", "storefront.assistant", "storefront.header", "product.detail",
    "cart.summary", "checkout.content", "checkout.summary", "account.overview")
BLOCK_KINDS = ("text", "table", "cards", "form", "button", "textbox", "combobox", "checkbox", "datepicker", "image",
               "frame", "tabs", "kpi", "chart")
PLAIN_BLOCKS = ("text", "button", "frame", "tabs")
SETTING_KINDS = ("string", "secret", "boolean", "integer")
SCHEMA_KEYS = ("type", "description", "title", "properties", "required", "additionalProperties", "items", "enum",
               "minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems", "uniqueItems")
MANIFEST_KEYS = (
    "id", "version", "coreApi", "runtime", "name", "category", "distribution", "presentation", "capability",
    "lifecycles", "permissions", "configuration", "settings", "commerceHooks", "paymentProvider", "entities",
    "slots", "actions", "events", "eventFilters", "eventDelivery", "surfaces", "apiRoutes", "intelligence", "views",
    "schedules", "schemaMigrations", "webhooks")
LIMITS = {"entities": 12, "actions": 24, "slots": 12, "events": 12, "surfaces": 16, "apiRoutes": 24, "views": 16,
          "settings": 16, "schedules": 8, "webhooks": 8, "eventFilters": 24}

# Shopware business event -> Veyndo event kinds (contracts/events/index.json).
EVENTS = {
    "checkout.order.placed": ["order.placed"],
    "order.written": ["order.updated"],
    "state_machine.order.state_changed": ["order.state_changed"],
    "state_machine.order_transaction.state_changed": ["payment.state_changed"],
    "state_machine.order_delivery.state_changed": ["delivery.state_changed"],
    "product.written": ["product.created", "product.updated"],
    "customer.written": ["customer.updated"],
    "customer.register": ["customer.created"],
    "checkout.customer.register": ["customer.created"],
}
LIFECYCLE = ("app.installed", "app.updated", "app.deleted", "app.activated", "app.deactivated")
# A core object an entity can extend or point to: (object, coreReference, read scopes, write scope, mount, key).
CORE = {
    "product": ("product", "product", ["catalog.read"], "catalog.write", "admin.product.tab", "productId"),
    "customer": ("customer", "customer", ["customers.read", "customers.pii"], "customers.write", "admin.customer",
                 "customerId"),
    "order": ("order", "order", ["orders.read", "customers.pii"], "orders.write", "admin.order", "orderId"),
}
CORE_REFERENCE = {"product": "product", "customer": "customer", "order": "order", "sales_channel": "salesChannel"}
PRIVILEGE = {("product", "read"): "products.read", ("product", "create"): "products.write",
             ("product", "update"): "products.write", ("product", "delete"): "products.write",
             ("order", "read"): "orders.read", ("customer", "read"): "customers.read",
             ("customer", "create"): "customers.write", ("customer", "update"): "customers.write"}
ENTITY_FIELD = {"string": "string", "text": "string", "int": "integer", "float": "decimal", "bool": "boolean",
                "date": "datetime", "json": "json", "email": "string", "price": "money"}
CUSTOM_FIELD = {"text": "string", "text-area": "string", "int": "integer", "float": "decimal", "bool": "boolean",
                "datetime": "datetime", "date": "date", "single-select": "string", "multi-select": "json",
                "color-picker": "string", "media-selection": "image", "price": "money"}
LIST_INPUT = {"type": "object", "properties": {"id": {"type": "string"}, "limit": {"type": "integer"},
                                               "after": {"type": "string"}, "filter": {"type": "object"}},
              "additionalProperties": False}
SAVE_INPUT = {"type": "object", "properties": {"id": {"type": "string"}, "revision": {"type": "integer"},
                                               "fields": {"type": "object"}},
              "required": ["id", "fields"], "additionalProperties": False}


def ident(text, fallback="x", taken=()):
    """Veyndo identifier: 1-32 of [a-z0-9_], starting with a letter; unique among `taken`."""
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(text or ""))
    s = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") or fallback
    if not s[0].isalpha():
        s = fallback[0] + "_" + s
    base, i = s[:32].rstrip("_"), 1
    s = base
    while s in taken:
        i += 1
        s = base[:32 - len(str(i)) - 1] + "_" + str(i)
    return s


def _clip(text, limit):
    data = str(text or "").encode("utf-8")[:limit]
    return data.decode("utf-8", "ignore").strip()


def labels(value, fallback, limit=100):
    """Shopware localised text ({"default": .., "de-DE": ..} or plain) -> {"en": .., "de": ..}."""
    out = {}
    if isinstance(value, str):
        value = {"default": value}
    if isinstance(value, list):
        value = dict(("default" if not isinstance(v, dict) else v.get("@lang", "default"),
                      v if not isinstance(v, dict) else v.get("#", "")) for v in value)
    if isinstance(value, dict) and "#" in value:
        value = {value.get("@lang", "default"): value["#"]}
    for lang, text in (value or {}).items() if isinstance(value, dict) else []:
        if not isinstance(text, str) or not _clip(text, limit):
            continue
        key = "en" if lang in ("default", "en-GB", "en-US", "en") else str(lang).split("-")[0].lower()
        if re.match(r"^[a-z]{2,3}$", key):
            out.setdefault(key, _clip(text, limit))
    if "en" not in out:
        out["en"] = next(iter(out.values()), None) or _clip(fallback, limit) or "Untitled"
    out.setdefault("de", out["en"])
    return out


def _title(name):
    return " ".join(w[:1].upper() + w[1:] for w in re.split(r"[_\-\s]+", str(name or "")) if w) or "Field"


def _version(text):
    parts = re.findall(r"\d+", str(text or ""))[:3]
    return ".".join((parts + ["0", "0", "0"])[:3]) if parts else "1.0.0"


class _Converter(object):
    def __init__(self, g, app, plan):
        self.g, self.app, self.plan = g, app, plan
        self.steps, self.perms, self.events = [], [], []
        self.entities, self.actions, self.views, self.surfaces, self.settings = [], [], [], [], []
        self.entity_of = {}          # Shopware entity name -> Veyndo entity name
        self.service = False
        self.names = {"entity": set(), "action": set(), "view": set(), "surface": set(), "setting": set()}

    # -- helpers -----------------------------------------------------------
    def step(self, n, verdict, into, why):
        self.steps.append({"node": n.id, "kind": n.kind, "verdict": verdict, "into": into, "why": why})

    def need(self, *perms):
        for p in perms:
            if p not in self.perms:
                self.perms.append(p)

    def name(self, space, text, fallback):
        s = ident(text, fallback, self.names[space])
        self.names[space].add(s)
        return s

    def room(self, key, count=1):
        return len(getattr(self, key)) + count <= LIMITS[key]

    def managed(self, entity, label, scopes=None, write=None):
        """list and save actions of an entity. -> (list name, save name)"""
        ln = self.name("action", "list_" + entity, "list")
        sn = self.name("action", "save_" + entity, "save")
        a = {"name": ln, "description": _clip("List " + label, 300), "handler": "list", "entity": entity,
             "inputSchema": LIST_INPUT, "public": False, "readOnly": True}
        b = {"name": sn, "description": _clip("Save " + label, 300), "handler": "save", "entity": entity,
             "inputSchema": SAVE_INPUT, "public": False, "flowAllowed": True}
        if scopes:
            a["permission"], b["permission"] = scopes[0], scopes[0]
            if scopes[1:]:
                a["requiredPermissions"] = list(scopes[1:])
            b["requiredPermissions"] = list(scopes[1:]) + [write]
        self.actions += [a, b]
        self.need("data.read", "data.write")
        return ln, sn

    def workspace(self, entity, label, location, ln, sn, scope=None, binding=None):
        if not (self.room("views") and self.room("surfaces")):
            return False
        vid = self.name("view", entity, "view")
        table = {"id": "records", "kind": "table", "title": label, "entity": entity, "readAction": ln}
        form = {"id": "editor", "kind": "form", "title": label, "entity": entity, "readAction": ln, "writeAction": sn}
        if binding:
            table["contextBinding"] = form["contextBinding"] = binding
        self.views.append({"id": vid, "layout": "stack", "blocks": [table, form]})
        surface = {"id": self.name("surface", entity, "surface"), "location": location, "label": label,
                   "uiPath": "native/" + vid, "actions": [ln, sn]}
        if scope:
            surface["permission"] = scope
        self.surfaces.append(surface)
        self.need("admin.slot")
        return True

    # -- capabilities ------------------------------------------------------
    def custom_entities(self):
        nodes = [n for n in self.app.nodes.values() if n.kind == "app.custom-entity" and n.config.get("name")]
        for n in nodes:
            short = re.sub(r"^(custom_entity_|ce_)", "", str(n.config["name"]))
            if len(self.entities) < LIMITS["entities"]:
                self.entity_of[n.config["name"]] = self.name("entity", short, "entity")
        for n in nodes:
            name = self.entity_of.get(n.config["name"])
            if name is None or not self.room("actions", 2):
                self.step(n, "blocked", "", "A package holds at most 12 entities and 24 actions.")
                continue
            fields, notes, taken = [], [], set(RESERVED_FIELDS)
            source = n.config.get("fields") if isinstance(n.config.get("fields"), dict) else {}
            for tag, item in studio.sequence(source):
                if not isinstance(item, dict) or not item.get("@name"):
                    continue
                if len(fields) == 16:
                    notes.append("more than 16 fields: '%s' and later ones are left out" % item["@name"])
                    break
                f = {"name": ident(item["@name"], "field", taken), "kind": ENTITY_FIELD.get(tag, "string"),
                     "label": labels(None, _title(item["@name"]))}
                ref = item.get("@reference")
                if tag in ("many-to-one", "one-to-one"):
                    f["kind"] = "string"
                    if ref in self.entity_of:
                        f["references"] = self.entity_of[ref]
                    elif ref in CORE_REFERENCE:
                        f.update({"coreReference": CORE_REFERENCE[ref], "indexed": True, "required": True})
                        if item.get("@required") != "true":
                            notes.append("'%s' points to %s: Veyndo requires such a reference to be set" % (f["name"], ref))
                    else:
                        notes.append("'%s' points to %s, which has no Veyndo counterpart: kept as a plain id" % (f["name"], ref))
                elif tag in ("one-to-many", "many-to-many"):
                    if ref not in self.entity_of:
                        notes.append("'%s' relates to %s: relations to core objects are not supported, left out"
                                     % (item["@name"], ref))
                        continue
                    f.update({"kind": "relations", "references": self.entity_of[ref]})
                elif tag == "text" and item.get("@allow-html") == "true":
                    f["kind"] = "richtext"
                if item.get("@required") == "true":
                    f["required"] = True
                if item.get("@translatable") == "true" and f["kind"] == "string" and "references" not in f \
                        and "coreReference" not in f:
                    f["translatable"] = True
                taken.add(f["name"])
                fields.append(f)
            if not fields:
                self.step(n, "blocked", "", "The entity has no field Veyndo can hold.")
                continue
            label = labels(None, _title(name))
            self.entities.append({"name": name, "label": label, "publicRead": False, "fields": fields})
            ln, sn = self.managed(name, label["en"])
            shown = self.workspace(name, label, "admin.navigation", ln, sn)
            if not shown:
                notes.append("no room for another admin surface (16 at most)")
            self.step(n, "partial" if notes else "auto", "entities.%s, actions.%s, actions.%s%s" % (
                name, ln, sn, ", views.%s" % name if shown else ""),
                "Owned entity with managed list and save actions and a native admin workspace."
                + (" Note: " + "; ".join(notes) + "." if notes else ""))

    def custom_fields(self, n):
        c = n.config
        related = c.get("related-entities") if isinstance(c.get("related-entities"), dict) else {}
        targets = [k for k in related if k in CORE]
        others = [k for k in related if k not in CORE and k[:1] != "_"]
        if not targets:
            self.step(n, "manual", "", "Custom fields on %s: Veyndo apps can extend product, customer and order only."
                      % (", ".join(others) or "no entity"))
            return
        made, notes = [], []
        for target in targets:
            obj, core, scopes, write, mount, key = CORE[target]
            if not (self.room("entities") and self.room("actions", 2)):
                notes.append("no room for the extension of %s" % target)
                continue
            name = self.name("entity", "%s_%s" % (c.get("name") or "fields", obj), "fields")
            taken = set(RESERVED_FIELDS) | {"native_id"}
            fields = [{"name": "native_id", "kind": "string", "required": True, "indexed": True, "unique": True,
                       "coreReference": core}]
            for tag, item in studio.sequence(c.get("fields") if isinstance(c.get("fields"), dict) else {}):
                if not isinstance(item, dict) or not item.get("@name"):
                    continue
                if len(fields) == 16:
                    notes.append("more than 15 custom fields: '%s' and later ones are left out" % item["@name"])
                    break
                if tag not in CUSTOM_FIELD:
                    notes.append("'%s' is a %s field: kept as text" % (item["@name"], tag))
                f = {"name": ident(item["@name"], "field", taken), "kind": CUSTOM_FIELD.get(tag, "string"),
                     "label": labels(item.get("label"), _title(item["@name"]))}
                if tag == "single-select":
                    choices, values = [], set()
                    for o in studio.items(item.get("options") or {}, "option")[:100]:
                        if isinstance(o, dict):
                            value = ident(o.get("@value") or studio.text_at(o, "name", "x")[0], "option", values)
                            values.add(value)
                            choices.append({"value": value, "label": labels(o.get("name"), _title(value))})
                    if choices:
                        f["choices"] = choices
                taken.add(f["name"])
                fields.append(f)
            label = labels(c.get("label"), _title(c.get("name")))
            self.entities.append({"name": name, "label": label, "publicRead": False,
                                  "extends": {"version": 1, "object": obj, "field": "native_id"}, "fields": fields})
            ln, sn = self.managed(name, label["en"], scopes, write)
            self.workspace(name, label, mount, ln, sn, scopes[0], {"field": "native_id", "key": key})
            made.append("entities." + name)
        if others:
            notes.append("not available on " + ", ".join(others))
        self.step(n, "partial" if notes or not made else "auto", ", ".join(made),
                  "Custom fields become an owned entity that extends the core object, edited in its admin tab."
                  + (" Note: " + "; ".join(notes) + "." if notes else ""))

    def config_card(self, n):
        made, notes = [], []
        fields = [("input", i) for i in studio.items(n.config, "input-field")] + \
                 [("component", i) for i in studio.items(n.config, "component")]
        for what, item in fields:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            if not self.room("settings"):
                notes.append("more than 16 settings: '%s' and later ones are left out" % item["name"])
                break
            stype = item.get("type") if what == "input" else "text"
            kind = "secret" if stype == "password" else "boolean" if stype in ("bool", "checkbox", "switch") \
                else "integer" if stype == "int" else "string"
            if stype in ("single-select", "multi-select") or what == "component":
                notes.append("'%s' is a selection: stored as text" % item["name"])
            s = {"key": self.name("setting", item["name"], "setting"),
                 "label": labels(item.get("label"), _title(item["name"])), "kind": kind}
            if item.get("required") == "true":
                s["required"] = True
            self.settings.append(s)
            made.append("settings." + s["key"])
        self.step(n, "partial" if notes else "auto", ", ".join(made),
                  "Configuration fields become app settings." + (" Note: " + "; ".join(notes) + "." if notes else ""))

    def webhook(self, n):
        event = str(n.config.get("event") or "")
        if event in LIFECYCLE:
            self.step(n, "dropped", "", "Veyndo installs reviewed manifests; there is no install or update callback.")
            return
        kinds = EVENTS.get(event)
        if not kinds:
            self.step(n, "manual", "", "Veyndo has no event for %s." % event)
            return
        new = [k for k in kinds if k not in self.events]
        if len(self.events) + len(new) > LIMITS["events"]:
            self.step(n, "blocked", "", "A package subscribes to at most 12 events.")
            return
        self.events += new
        self.need(*["events:" + k for k in kinds])
        self.service = True
        note = ""
        if kinds[0].split(".")[0] in ("order", "customer"):
            note = " The payload is reduced to ids and states unless the permission customers.pii is added."
        self.step(n, "remote", ", ".join("events." + k for k in kinds),
                  "Subscribed event, delivered to the app's operator service instead of %s.%s"
                  % (n.config.get("url") or "the webhook URL", note))

    def permissions(self, n):
        mapped, own, other = [], False, []
        for op in ("read", "create", "update", "delete"):
            value = n.config.get(op)
            for entity in value if isinstance(value, list) else [value] if value else []:
                if entity in self.entity_of:
                    own = True
                elif (entity, op) in PRIVILEGE:
                    mapped.append(PRIVILEGE[(entity, op)])
                else:
                    other.append("%s:%s" % (entity, op))
        self.need(*mapped)
        self.step(n, "partial" if other else "auto",
                  ", ".join("permissions." + p for p in dict.fromkeys(mapped + (["data.read", "data.write"] if own else []))),
                  "Privileges become Veyndo permissions." + (
                      " No counterpart for: " + ", ".join(other[:12]) + ("…" if len(other) > 12 else "") + "."
                      if other else ""))

    def module(self, n):
        if not self.room("surfaces"):
            self.step(n, "blocked", "", "A package places at most 16 surfaces.")
            return
        name = self.name("surface", n.config.get("name") or "main", "module")
        self.surfaces.append({"id": name, "location": "admin.navigation",
                              "label": labels(n.config.get("label"), _title(n.config.get("name") or "Main module")),
                              "uiPath": "ui/" + name if n.kind == "app.admin-module" else "ui", "actions": []})
        self.need("admin.slot")
        self.service = True
        self.step(n, "remote", "surfaces." + name,
                  "Admin module shown as an iframe served by the app's operator service (was %s)."
                  % (n.config.get("source") or "the module URL"))

    def action_button(self, n):
        c = n.config
        target = CORE.get(c.get("entity"))
        if not (self.room("actions") and self.room("views") and self.room("surfaces")):
            self.step(n, "blocked", "", "No room for another action, view or surface.")
            return
        action = self.name("action", c.get("action") or "action", "action")
        label = labels(c.get("label"), _title(c.get("action")))
        a = {"name": action, "description": _clip(label["en"], 300), "handler": "service", "public": False,
             "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}}
        if target:
            a["permission"] = target[3]
        self.actions.append(a)
        vid = self.name("view", action, "view")
        self.views.append({"id": vid, "layout": "stack", "blocks": [{
            "id": "run", "kind": "button", "title": label,
            "handlers": {"click": [{"op": "call", "action": action, "input": {"kind": "object", "fields": {}}}]}}]})
        surface = {"id": self.name("surface", action, "surface"),
                   "location": {"product": "admin.product", "order": "admin.order", "customer": "admin.customer"}.get(
                       c.get("entity"), "admin.navigation"),
                   "label": label, "uiPath": "native/" + vid, "actions": [action]}
        if target:
            surface["permission"] = target[2][0]
        self.surfaces.append(surface)
        self.need("admin.slot", "service.call")
        self.service = True
        self.step(n, "remote" if target else "partial", "actions.%s, views.%s, surfaces.%s" % (action, vid, surface["id"]),
                  "Button that calls a service action of the app (was %s). The selected record is not passed "
                  "along: the service reads it through the API.%s" % (
                      c.get("url") or "the action URL",
                      "" if target else " Veyndo has no editor mount for %s: placed in the navigation." % c.get("entity")))

    def mcp_tool(self, n):
        """An MCP tool is a callable with a typed input: in Veyndo, a service action."""
        c = n.config
        if not self.room("actions"):
            self.step(n, "blocked", "", "A package declares at most 24 actions.")
            return
        action = self.name("action", c.get("name") or "tool", "tool")
        label = labels(c.get("label"), _title(c.get("name")))
        text = labels(c.get("description"), label["en"], 300) if c.get("description") else label
        props, required = {}, []
        for prop in aslist((c.get("input-schema") or {}).get("property")):
            if not isinstance(prop, dict) or not IDENT.match(ident(prop.get("@name"), "")):
                continue
            key = ident(prop.get("@name"))
            kind = prop.get("@type") or "string"
            props[key] = {"type": kind if kind in ("string", "integer", "number", "boolean") else "string"}
            if prop.get("@required") == "true":
                required.append(key)
        schema = {"type": "object", "properties": props, "additionalProperties": False}
        if required:
            schema["required"] = required
        self.actions.append({"name": action, "description": _clip(text["en"], 300), "handler": "service",
                             "public": False, "inputSchema": schema, "mcp": True})
        self.need("service.call")
        self.service = True
        self.step(n, "remote", "actions." + action,
                  "Tool offered as a service action with the same input and marked for agents (mcp). Its logic "
                  "runs in the app's service (was %s)." % (c.get("url") or "the tool URL"))

    def flow(self, n):
        meta = n.config.get("meta") if isinstance(n.config.get("meta"), dict) else n.config
        if not self.room("actions") or len(self.events) >= LIMITS["events"]:
            self.step(n, "blocked", "", "No room for another action or event.")
            return
        action = self.name("action", meta.get("name") or "flow", "flow")
        props = {}
        if n.kind == "app.flow-action":
            fields = n.config.get("config") if isinstance(n.config.get("config"), dict) else {}
            for tag, item in studio.sequence(fields)[:100]:
                if isinstance(item, dict) and item.get("name"):
                    kind = {"int": "integer", "float": "number", "bool": "boolean", "checkbox": "boolean"}.get(
                        item.get("@type"), "string")
                    props[re.sub(r"[^A-Za-z0-9_]", "_", str(item["name"]))] = {"type": kind}
        self.actions.append({
            "name": action, "description": _clip(labels(meta.get("label"), _title(meta.get("name")))["en"], 300),
            "handler": "emit", "public": False, "flowAllowed": True,
            "inputSchema": {"type": "object", "properties": props, "additionalProperties": False}})
        self.events.append("app.{id}." + action)
        self.need("events.publish", "events:self")
        self.service = True
        if n.kind == "app.flow-action":
            self.step(n, "remote", "actions.%s, events.app.<id>.%s" % (action, action),
                      "Flow action becomes an action automations may call; it emits an app event that the "
                      "operator service receives (was %s)." % (meta.get("url") or "the action URL"))
        else:
            self.step(n, "partial", "actions.%s, events.app.<id>.%s" % (action, action),
                      "Flow trigger becomes an action that emits an app event. Whether an automation can start "
                      "from it depends on the shop's automation setup.")

    def cms_block(self, n):
        if not (self.room("views") and self.room("surfaces")):
            self.step(n, "blocked", "", "No room for another view or surface.")
            return
        name = self.name("view", n.config.get("name") or "block", "block")
        label = labels(n.config.get("label"), _title(n.config.get("name")))
        self.views.append({"id": name, "layout": "stack",
                           "blocks": [{"id": "content", "kind": "text", "title": label, "text": label}]})
        self.surfaces.append({"id": self.name("surface", name, "block"), "location": "storefront.block",
                              "label": label, "uiPath": "native/" + name, "actions": []})
        self.need("storefront.slot")
        self.step(n, "partial", "views.%s, surfaces.%s" % (name, name),
                  "The block is placed as a storefront block with its label. Its slots and markup must be "
                  "rebuilt from native blocks: Veyndo runs no Twig.")

    MANUAL = {
        "app.payment-method": "Needs a paymentProvider contract (currencies, countries, capabilities) and a "
                              "payment service; Shopware's pay and finalize URLs do not carry that.",
        "app.shipping-method": "Shipping logic is a commerce hook (Wasm component) in Veyndo.",
        "app.tax-provider": "Tax logic is a commerce hook (Wasm component) in Veyndo.",
        "app.gateways": "Checkout and context gateways have no counterpart; use commerce hooks.",
        "app.rule-condition": "Rule scripts are Twig; Veyndo validates carts through commerce hooks (Wasm).",
        "app.script": "App scripts are Twig; port cart scripts to commerce hooks (Wasm), others to the service.",
        "storefront.template": "Veyndo runs no Twig. Rebuild the change as a native view on a storefront surface.",
        "storefront.bundle": "Veyndo runs no storefront JavaScript from packages.",
        "theme.config": "Themes are not app packages in Veyndo.",
        "admin.bundle": "Veyndo runs no Administration JavaScript; use native views or an iframe surface.",
        "storefront.component-assets": "Veyndo runs no storefront JavaScript from packages.",
        "app.document-type": "Documents are rendered by the app's service in Veyndo; there is no document type "
                             "to declare.",
        "app.mcp-prompt": "Veyndo offers actions to agents, not prompts; keep the prompt in the app's service.",
        "app.mcp-resource": "Veyndo offers actions to agents, not resources; expose the data as a list action.",
    }
    DROPPED = {
        "app.setup": "There is no registration handshake: the operator configures the app's service.",
        "app.allowed-hosts": "Outbound calls are made by the app's service, not by the shop.",
        "app.base-app-url": "The iframe base URL is the uiUrl of the operator's service configuration.",
        "app.storefront": "Template load priority and SEO URL templates have no meaning without Twig.",
        "app.requirements": "What the shop has to offer is the operator's concern, not part of the package.",
        "app.entity-admin-ui": "The entity's list and form are generated from its fields; column choice and "
                               "tabs of admin-ui.xml are not kept.",
        "app.local-manifest": "Development override; not part of a package.",
        "config.tab": "Settings are one flat list; the tabs of config.xml are not kept.",
        "app.cookie": "Cookie consent entries are not part of an app manifest.",
        "app.cookie-group": "Cookie consent entries are not part of an app manifest.",
        "i18n.snippets": "Labels are part of the manifest; storefront snippets belong to native views.",
        "asset.static": "Assets are not packaged; icons and covers are referenced from presentation.",
        "meta.docs": "Documentation is not part of a package.",
        "dev.tests": "Tests are not part of a package.",
    }

    def run(self):
        meta = self.app.first("app.meta")
        raw = (meta.config.get("name") if meta else None) or self.g.meta.get("name") or "app"
        app_id = ident(raw, "app")
        if app_id in RESERVED_IDS:
            app_id = ident(app_id + "_app", "app")
        self.custom_entities()
        for n in self.app.nodes.values():
            if n.kind == "app.custom-entity":
                continue
            if n.kind == "app.meta":
                self.step(n, "auto", "id, version, name, presentation", "Identity of the package.")
            elif n.kind == "app.custom-field-set":
                self.custom_fields(n)
            elif n.kind == "config.card":
                self.config_card(n)
            elif n.kind == "app.webhook":
                self.webhook(n)
            elif n.kind == "app.permissions":
                self.permissions(n)
            elif n.kind in ("app.admin-module", "app.main-module"):
                self.module(n)
            elif n.kind == "app.action-button":
                self.action_button(n)
            elif n.kind in ("app.flow-action", "app.flow-trigger"):
                self.flow(n)
            elif n.kind == "app.cms-block":
                self.cms_block(n)
            elif n.kind == "app.mcp-tool":
                self.mcp_tool(n)
            elif n.kind in self.MANUAL:
                self.step(n, "manual", "", self.MANUAL[n.kind])
            elif n.kind in self.DROPPED:
                self.step(n, "dropped", "", self.DROPPED[n.kind])
            else:
                self.step(n, "dropped", "", "Nothing in a Veyndo package corresponds to %s." % n.kind)
        if self.app is not self.g:
            # A plugin: what the projection to an app left to a backend or to a person stays there.
            for p in self.plan:
                if p["verdict"] in ("remote", "manual", "blocked") and p["node"] in self.g.nodes:
                    node = self.g.nodes[p["node"]]
                    if p["verdict"] == "remote":
                        self.service = True
                    self.steps.append({"node": node.id, "kind": node.kind, "verdict": p["verdict"], "into": "",
                                       "why": "From the plugin: %s" % p["why"]})
        m = {"id": app_id, "version": _version(meta.config.get("version") if meta else ""), "coreApi": "1",
             "runtime": "service" if self.service else "declarative",
             "category": "design" if any(s["location"].startswith("storefront") for s in self.surfaces)
             and not self.service else "api" if self.service else "operations",
             "name": labels(meta.config.get("label") if meta else None, raw),
             "permissions": self.perms, "entities": self.entities, "slots": [], "actions": self.actions}
        text = labels(meta.config.get("description"), "", 1200) if meta and meta.config.get("description") else None
        if text:
            m["presentation"] = {"description": text}
        if self.settings:
            m["settings"] = self.settings
        if self.events:
            m["events"] = [e.replace("{id}", app_id) for e in self.events]
            m["eventDelivery"] = {"batchSize": 1}
        if self.surfaces:
            m["surfaces"] = self.surfaces
        if self.views:
            m["views"] = self.views
        for s in self.steps:
            s["into"] = s["into"].replace("<id>", app_id)
        return m, self.steps


def convert(g, plan=None, app=None):
    """-> (manifest, steps). steps: [{node, kind, verdict, into, why}], one per capability."""
    if plan is None or app is None:
        app, plan, _ = project(g)
    return _Converter(g, app, plan).run()


def package(m):
    """Files of the Veyndo package."""
    import json
    return {"manifest.json": (json.dumps(m, indent=2, ensure_ascii=False) + "\n").encode("utf-8")}


def summarise(steps):
    out = {}
    for s in steps:
        out[s["verdict"]] = out.get(s["verdict"], 0) + 1
    return out


# -- the rules of the manifest compiler, mirrored ------------------------------
def _label_ok(value, limit=100, required=True):
    if not isinstance(value, dict) or (required and not value):
        return False
    return all(isinstance(k, str) and isinstance(v, str) and v.strip() and len(v.encode("utf-8")) <= limit
               for k, v in value.items())


def _schema(s, errors, where, depth=0):
    if not isinstance(s, dict) or depth > 12:
        errors.append("%s: schema must be an object, at most 12 levels deep" % where)
        return
    for k in s:
        if k not in SCHEMA_KEYS:
            errors.append("%s: schema keyword '%s' is not allowed" % (where, k))
    if s.get("type") not in (None, "object", "array", "string", "integer", "number", "boolean", "null"):
        errors.append("%s: unknown schema type %r" % (where, s.get("type")))
    props = s.get("properties") or {}
    if len(props) > 100 or len(s.get("enum") or []) > 100:
        errors.append("%s: at most 100 properties and enum values" % where)
    for name in s.get("required") or []:
        if name not in props:
            errors.append("%s: required property '%s' is not declared" % (where, name))
    if s.get("type") == "array" and "items" not in s:
        errors.append("%s: an array needs items" % where)
    for name, sub in props.items():
        _schema(sub, errors, "%s.%s" % (where, name), depth + 1)
    if isinstance(s.get("items"), dict):
        _schema(s["items"], errors, where + "[]", depth + 1)


def validate(m):
    """-> list of rule violations (empty when the manifest passes this mirror of Veyndo's compiler)."""
    e = []
    for k in m:
        if k not in MANIFEST_KEYS:
            e.append("unknown field '%s'" % k)
    for k in ("id", "version", "coreApi", "runtime", "name", "permissions"):
        if k not in m:
            e.append("missing field '%s'" % k)
    if e:
        return e
    app, perms = m["id"], m["permissions"]
    service = m["runtime"] == "service"
    if not IDENT.match(str(app)):
        e.append("id must be 1-32 characters of [a-z0-9_], starting with a letter")
    if not re.match(r"^\d+\.\d+\.\d+$", str(m["version"])):
        e.append("version must be three numbers")
    if m["coreApi"] != "1" or m["runtime"] not in ("declarative", "service"):
        e.append("coreApi must be \"1\" and runtime declarative or service")
    if m.get("category") is not None and m["category"] not in CATEGORIES:
        e.append("unknown category %r" % m["category"])
    if not _label_ok(m["name"]) or not any(str(k).startswith("en") for k in m["name"]):
        e.append("name needs a non-empty English text of at most 100 bytes")
    for p in perms:
        if p not in PERMISSIONS and not re.match(r"^events:[A-Za-z0-9_.*]{1,100}$", str(p)):
            e.append("unknown permission %r" % p)
    if len(set(perms)) != len(perms):
        e.append("permissions must be unique")
    for key, limit in LIMITS.items():
        if len(m.get(key) or []) > limit:
            e.append("at most %d %s" % (limit, key))

    entities = dict((x.get("name"), x) for x in m.get("entities") or [])
    if len(entities) != len(m.get("entities") or []):
        e.append("entity names must be unique")
    indexed = 0
    for name, ent in entities.items():
        w = "entities.%s" % name
        if not IDENT.match(str(name)):
            e.append(w + ": name is not an identifier")
        fields = ent.get("fields") or []
        if not 1 <= len(fields) <= 16:
            e.append(w + ": 1 to 16 fields")
        seen = set()
        for f in fields:
            fw, kind = "%s.%s" % (w, f.get("name")), f.get("kind")
            if not IDENT.match(str(f.get("name"))) or f.get("name") in RESERVED_FIELDS or f.get("name") in seen:
                e.append(fw + ": field name is reserved, repeated or not an identifier")
            seen.add(f.get("name"))
            if kind not in FIELD_KINDS:
                e.append(fw + ": unknown kind %r" % kind)
            for k in f:
                if k not in ("name", "kind", "label", "translatable", "required", "indexed", "unique", "references",
                             "coreReference", "choices", "validation"):
                    e.append(fw + ": unknown field '%s'" % k)
            if f.get("translatable") and kind != "string":
                e.append(fw + ": only a string can be translatable")
            if (f.get("indexed") or f.get("unique")) and (kind in ("json", "money", "richtext", "relations")
                                                          or f.get("translatable")):
                e.append(fw + ": this kind cannot be indexed or unique")
            indexed += bool(f.get("indexed") or f.get("unique"))
            if f.get("references") is not None:
                if kind not in ("string", "relations") or f["references"] not in entities:
                    e.append(fw + ": references must name an entity of the package, on a string or relations field")
                elif ent.get("publicRead") and not entities[f["references"]].get("publicRead"):
                    e.append(fw + ": a public entity may only reference a public entity")
            if kind == "relations" and (f.get("references") is None or f.get("translatable") or f.get("indexed")
                                        or f.get("unique") or f.get("coreReference") or f.get("choices")):
                e.append(fw + ": relations need references and nothing else")
            if f.get("coreReference") is not None:
                if (f["coreReference"] not in ("product", "customer", "order", "b2bCompany", "b2bUnit", "salesChannel")
                        or kind != "string" or not f.get("indexed") or not f.get("required") or f.get("translatable")
                        or f.get("references") is not None or f.get("choices")):
                    e.append(fw + ": a core reference is a required, indexed, plain string")
                if ent.get("publicRead") and f["coreReference"] != "product":
                    e.append(fw + ": a public entity may only reference products")
            if f.get("choices") is not None:
                ch = f["choices"]
                if kind != "string" or f.get("translatable") or f.get("references") is not None or len(ch) > 100 \
                        or any(not IDENT.match(str(c.get("value"))) or not _label_ok(c.get("label")) for c in ch):
                    e.append(fw + ": choices belong to a plain string; values are identifiers with labels")
        ext = ent.get("extends")
        if ext is not None:
            anchor = next((f for f in fields if f.get("name") == ext.get("field")), None)
            core = {"company": "b2bCompany"}.get(ext.get("object"), ext.get("object"))
            if (ext.get("version") != 1 or ext.get("object") not in ("product", "customer", "order", "company")
                    or anchor is None or anchor.get("coreReference") != core or not anchor.get("unique")
                    or ent.get("publicRead") or "data.read" not in perms):
                e.append(w + ": extends needs a unique core-reference anchor, a private entity and data.read")
    if indexed > 64:
        e.append("at most 64 indexed or unique fields in a package")

    actions = dict((a.get("name"), a) for a in m.get("actions") or [])
    if len(actions) != len(m.get("actions") or []):
        e.append("action names must be unique")
    for name, a in actions.items():
        w, h = "actions.%s" % name, a.get("handler")
        for k in a:
            if k not in ("name", "description", "handler", "entity", "inputSchema", "outputSchema", "public",
                         "readOnly", "flowAllowed", "permission", "requiredPermissions", "mcp"):
                e.append(w + ": unknown field '%s'" % k)
        if not IDENT.match(str(name)) or h not in HANDLERS:
            e.append(w + ": name is not an identifier or the handler is unknown")
        if not isinstance(a.get("description"), str) or len(a["description"].encode("utf-8")) > 300:
            e.append(w + ": description of at most 300 bytes required")
        schema = a.get("inputSchema")
        if not isinstance(schema, dict) or schema.get("type") != "object" or schema.get("additionalProperties") is not False:
            e.append(w + ": inputSchema must be a closed object")
        else:
            _schema(schema, e, w + ".inputSchema")
        ent = entities.get(a.get("entity"))
        if a.get("entity") is not None and ent is None:
            e.append(w + ": unknown entity")
        if h in ("list", "save", "submit") and ent is None:
            e.append(w + ": this handler needs an entity")
        public = bool(a.get("public"))
        if public and (a.get("permission") or a.get("requiredPermissions")):
            e.append(w + ": a public action takes no permission")
        for scope in [a.get("permission")] + list(a.get("requiredPermissions") or []):
            if scope is not None and scope not in SCOPES:
                e.append(w + ": unknown team scope %r" % scope)
        if len(a.get("requiredPermissions") or []) > 8:
            e.append(w + ": at most 8 required permissions")
        if public and (h in ("save", "configurations", "emit") or (h in ("list", "save") and ent and not ent.get("publicRead"))):
            e.append(w + ": this action cannot be public")
        if h == "emit" and ("events.publish" not in perms or a.get("readOnly")):
            e.append(w + ": emit needs events.publish and is never read-only")
        if h in ("service", "job") and not service:
            e.append(w + ": needs the service runtime")
        if ent and ent.get("extends"):
            obj = ent["extends"].get("object")
            scopes = {"product": ["catalog.read"], "customer": ["customers.read", "customers.pii"],
                      "order": ["orders.read", "customers.pii"], "company": ["b2b.read"]}.get(obj, [])
            write = {"product": "catalog.write", "customer": "customers.write", "order": "orders.write",
                     "company": "b2b.manage"}.get(obj)
            held = [a.get("permission")] + list(a.get("requiredPermissions") or [])
            if h not in ("list", "save") or public or any(s not in held for s in scopes + ([write] if h == "save" else [])):
                e.append(w + ": actions on an extension are private list or save with the object's scopes")
    for name, ent in entities.items():
        if ent.get("extends") and not any(a.get("handler") == "list" and a.get("entity") == name for a in actions.values()):
            e.append("entities.%s: an extension needs a list action" % name)

    def read_only(a):
        return bool(a.get("readOnly")) or a.get("handler") in ("list", "configurations")

    views = dict((v.get("id"), v) for v in m.get("views") or [])
    surfaces = m.get("surfaces") or []
    seen = set()
    for s in surfaces:
        w, loc, path = "surfaces.%s" % s.get("id"), s.get("location"), str(s.get("uiPath") or "")
        for k in s:
            if k not in ("id", "location", "label", "uiPath", "actions", "permission"):
                e.append(w + ": unknown field '%s'" % k)
        if not IDENT.match(str(s.get("id"))) or s.get("id") in seen or loc not in LOCATIONS:
            e.append(w + ": id is repeated or not an identifier, or the location is unknown")
        seen.add(s.get("id"))
        if not _label_ok(s.get("label")):
            e.append(w + ": label required")
        if not 1 <= len(path) <= 160 or any(not re.match(r"^[A-Za-z0-9._-]+$", seg) or seg in (".", "..")
                                            for seg in path.split("/")):
            e.append(w + ": uiPath is not a clean relative path")
        native = path.startswith("native/")
        if (not service or loc == "storefront.block") and not native:
            e.append(w + ": this surface must show a native view")
        if native and path[7:] not in views:
            e.append(w + ": no view '%s'" % path[7:])
        admin = str(loc).startswith("admin.")
        if ("admin.slot" if admin else "storefront.slot") not in perms:
            e.append(w + ": needs the permission %s" % ("admin.slot" if admin else "storefront.slot"))
        if s.get("permission") is not None and (not admin or s["permission"] not in SCOPES):
            e.append(w + ": permission is a team scope on an admin surface")
        if len(s.get("actions") or []) > 24:
            e.append(w + ": at most 24 actions")
        for name in s.get("actions") or []:
            if name not in actions or (not admin and not actions[name].get("public")):
                e.append(w + ": action '%s' is undeclared, or private on a storefront surface" % name)
    for vid, v in views.items():
        w = "views.%s" % vid
        blocks = v.get("blocks") or []
        if not IDENT.match(str(vid)) or v.get("layout") not in ("stack", "grid", "form") or len(blocks) > 32:
            e.append(w + ": id, layout or number of blocks is invalid")
        shown = [s for s in surfaces if s.get("uiPath") == "native/%s" % vid]
        ids = set()
        for b in blocks:
            bw, kind = "%s.%s" % (w, b.get("id")), b.get("kind")
            if not IDENT.match(str(b.get("id"))) or b.get("id") in ids or kind not in BLOCK_KINDS:
                e.append(bw + ": id is repeated or not an identifier, or the kind is unknown")
            ids.add(b.get("id"))
            if not _label_ok(b.get("title")):
                e.append(bw + ": title required, at most 100 bytes")
            if b.get("text") is not None and not _label_ok(b["text"], 2000, False):
                e.append(bw + ": text of at most 2000 bytes")
            if kind in PLAIN_BLOCKS:
                if any(b.get(k) for k in ("entity", "readAction", "writeAction", "contextBinding")):
                    e.append(bw + ": this block takes no entity, action or binding")
            else:
                read, write = actions.get(b.get("readAction")), actions.get(b.get("writeAction"))
                if b.get("entity") not in entities or not read or read.get("handler") != "list" \
                        or read.get("entity") != b.get("entity"):
                    e.append(bw + ": needs an entity and a list action on it")
                if kind == "form" and (not write or write.get("handler") != "save" or write.get("entity") != b.get("entity")):
                    e.append(bw + ": a form needs a save action on its entity")
                if kind != "form" and b.get("writeAction") and not (kind == "table" and b.get("inlineEdit")):
                    e.append(bw + ": only a form writes")
                for name in (b.get("readAction"), b.get("writeAction")):
                    if name and any(name not in (s.get("actions") or []) for s in shown):
                        e.append(bw + ": action '%s' is missing on a surface that shows the view" % name)
            for st in (b.get("handlers") or {}).get("click", []) + (b.get("handlers") or {}).get("change", []):
                if st.get("op") == "call" and (st.get("action") not in actions
                                               or any(st.get("action") not in (s.get("actions") or []) for s in shown)):
                    e.append(bw + ": handler calls an action the surface does not carry")
            cb = b.get("contextBinding")
            if cb is not None:
                core = {"productId": "product", "customerId": "customer", "orderId": "order",
                        "companyId": "b2bCompany", "unitId": "b2bUnit"}.get(cb.get("key"))
                ent = entities.get(b.get("entity")) or {}
                if not core or not any(f.get("name") == cb.get("field") and f.get("coreReference") == core
                                       for f in ent.get("fields") or []):
                    e.append(bw + ": the binding must name a core reference of the block's entity")
                mounts = {"product": ("admin.product", "admin.product.general", "admin.product.tab", "product.detail"),
                          "customer": ("admin.customer",), "b2bCompany": ("admin.b2b.company",),
                          "b2bUnit": ("admin.b2b.unit",)}.get(core, ("admin.order", "admin.order.general"))
                if any(s.get("location") not in mounts for s in shown):
                    e.append(bw + ": the binding needs a matching editor mount")

    keys = set()
    for s in m.get("settings") or []:
        if not IDENT.match(str(s.get("key"))) or s.get("key") in keys or s.get("kind") not in SETTING_KINDS \
                or not _label_ok(s.get("label")) or any(k not in ("key", "label", "kind", "required") for k in s):
            e.append("settings.%s: key, kind or label is invalid" % s.get("key"))
        keys.add(s.get("key"))

    events = m.get("events") or []
    if events and not service:
        e.append("events need the service runtime")
    for ev in events:
        if not re.match(r"^[A-Za-z0-9_.*]{1,100}$", str(ev)):
            e.append("events: %r is not an event name" % ev)
            continue
        family = ev.split(".")[0]
        own = ev.startswith("app.%s." % app)
        if not ("events:" + ev in perms or "events:%s.*" % family in perms or (own and "events:self" in perms)
                or ("events.read" in perms and family in ("order", "consumer"))):
            e.append("events: %s needs the permission events:%s" % (ev, ev))
    delivery = m.get("eventDelivery")
    if delivery is not None:
        if not events or not 1 <= delivery.get("batchSize", 1) <= 25 or any(k not in ("url", "batchSize") for k in delivery):
            e.append("eventDelivery needs events and a batch size of 1 to 25")
        if delivery.get("url") is not None and ("events.send" not in perms
                                                or not re.match(r"^https://[^/?#@]+(/[^?#]*)?$", str(delivery["url"]))):
            e.append("eventDelivery.url needs events.send and a plain https address")
    text = (m.get("presentation") or {}).get("description")
    if text is not None and not _label_ok(text, 1200):
        e.append("presentation.description: texts of at most 1200 bytes")
    return e
