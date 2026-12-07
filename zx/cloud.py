"""Placement: project a graph onto the cloud-safe tiers.

A plugin graph is turned into an app graph. Every source node gets a verdict:

  auto      moved completely; nothing to do
  partial   moved, but something about it needs a look (stated in `why`)
  remote    declared in the app; its logic has to run in an app backend
  manual    an app mechanism exists, the port has to be written
  blocked   apps have no mechanism for this
  dropped   not part of the runtime

The projection is itself a ZX graph, so it can be saved, edited and compiled
like any other. Nothing here invents behaviour: where logic cannot move, the
plan says so and the backend contract lists what has to be implemented.
"""
from __future__ import annotations

import re

from . import liftxml, schemas
from . import shopware as sw
from .compile import compile_graph
from .patch import apply_ops
from .decompile import _describe_app_node, _entity_guess, _kebab
from .ir import Graph
from .validate import validate
from .xmlcodec import X, XmlUnsupported, aslist, enc

VERDICTS = ("auto", "partial", "remote", "manual", "blocked", "dropped")
_RANK = dict((v, i) for i, v in enumerate(("dropped", "auto", "partial", "remote", "manual", "blocked")))

SCALAR = {"StringField": "string", "LongTextField": "text", "IntField": "int", "FloatField": "float",
          "BoolField": "bool", "JsonField": "json", "DateTimeField": "date", "DateField": "date",
          "EmailField": "email", "PriceField": "price"}
IMPLICIT = ("IdField", "CreatedAtField", "UpdatedAtField", "VersionField", "ReferenceVersionField",
            "FkField", "TranslationsAssociationField", "CreatedByField", "UpdatedByField")
ASSOC = {"ManyToOneAssociationField": "many-to-one", "OneToManyAssociationField": "one-to-many",
         "ManyToManyAssociationField": "many-to-many", "OneToOneAssociationField": "one-to-one"}
LIFECYCLE_EVENT = {"install": "app.installed", "postInstall": "app.installed", "update": "app.updated",
                   "postUpdate": "app.updated", "activate": "app.activated",
                   "deactivate": "app.deactivated", "uninstall": "app.deleted"}
_ENTITY_EVENT = re.compile(r"^([a-z0-9_]+)\.(written|deleted)$")
_BUSINESS = ("checkout.", "state_enter.", "state_leave.", "newsletter.", "contact_form.", "customer.recovery.",
             "user.recovery.", "product_export.", "review_form.", "mail.")
SUPPORT = {
    "php.service": "Supporting service. Moves to the app backend together with the logic that uses it.",
    "php.class": "Supporting class. Moves to the app backend together with the logic that uses it.",
    "php.struct": "Data class. Moves to the app backend together with the logic that uses it.",
    "php.event": "Event class. Becomes an internal event of the app backend.",
    "php.exception": "Exception class. Moves to the app backend.",
    "php.contract": "Interface, trait or enum. Moves to the app backend.",
    "php.script": "PHP file without a class. Moves to the app backend.",
    "php.message-handler": "Queue handler. Runs on the app backend's own queue.",
    "php.task-handler": "Scheduled job. Runs on a scheduler in the app backend.",
    "php.scheduled-task": "Scheduled job. Runs on a scheduler in the app backend.",
    "php.command": "Console command. Apps have no CLI; offer it as a backend job.",
    "php.payment-handler": "Declare a <payment-method> with pay-url; the handler logic runs in the app backend.",
    "php.flow-action": "Declare the action in Resources/flow.xml with a url; its logic runs in the app backend.",
    "native.vendor": "Bundled Composer dependencies. Install them in the app backend.",
}
MANUAL = {
    "php.cart-processor": "Port to an app script in Resources/scripts/cart/.",
    "php.rule": "Port to a <rule-condition> with a script in Resources/scripts/rule-conditions/.",
    "php.cms-resolver": "Declare the block in Resources/cms.xml; data resolving has to come from an app script.",
    "php.entity-extension": "Use a custom field set, or a custom entity with an association to the core entity.",
    "residual": "Not understood by the decompiler. Review these files by hand.",
}
BLOCKED = {
    "php.twig-extension": "Apps cannot register Twig extensions.",
}


def entity_renames(g):
    """Entity definitions become custom entities. -> ({old name: new name}, {definition class: new name})"""
    renamed, by_class = {}, {}
    for n in g.by_kind("php.entity-definition"):
        name = (n.config.get("entity") or {}).get("name")
        if name:
            renamed[name] = name if name.startswith(("custom_entity_", "ce_")) else "custom_entity_" + name
            by_class[n.config.get("class")] = renamed[name]
    return renamed, by_class


def own_events(g):
    """Events the extension dispatches itself; they never leave the backend."""
    found = set()
    for n in g.nodes.values():
        events = n.config.get("events")
        for value in events if isinstance(events, list) else []:
            if isinstance(value, dict) and value.get("via") == "constant":
                found.add(value["event"])
    return found


def project(g, backend="https://app-backend.invalid"):
    """-> (app graph, plan, backend contract)."""
    backend = backend.rstrip("/")
    if g.meta.get("origin") == "shopware-app":
        plan = [{"node": n.id, "kind": n.kind, "verdict": "dropped" if n.tier == "inert" else "auto",
                 "target": n.kind, "why": "Already an app capability."} for n in g.nodes.values()]
        return g, plan, {"backend": None, "webhooks": [], "jobs": [], "code": []}

    app = Graph(g.meta.get("name") or "App", "shopware-app")
    app.meta["version"] = g.meta.get("version", "")
    app.meta["projectedFrom"] = g.meta.get("sourceDigest", "")
    app.files["manifest.xml"] = liftxml.empty_entry(
        schemas.MANIFEST, {"xsi:noNamespaceSchemaLocation": schemas.MANIFEST_XSD}, {"xsi": schemas.XSI})
    res = g.meta.get("resources", "src/Resources/")
    compiled = compile_graph(g)
    plan = []
    contract = {"backend": backend, "registration": backend + "/register", "webhooks": [], "jobs": [],
                "adminModules": [], "code": []}
    hooks = {}       # event -> webhook contract entry
    perms = {"read": [], "create": [], "update": [], "delete": []}

    def verdict(node, v, target, why):
        plan.append({"node": node.id, "kind": node.kind, "verdict": v, "target": target, "why": why})

    def manifest_node(kind, name, cfg):
        n = app.add(kind, schemas.MANIFEST.by_kind[kind][2].tier, name, cfg)
        n.files.append("manifest.xml")
        return n

    def carry(src, dst, node, mode="carried"):
        app.files[dst] = {"blob": app.put_blob(compiled[src]), "mode": mode, "node": node.id}
        node.files.append(dst)

    def allow(op, entity):
        if entity not in perms[op]:
            perms[op].append(entity)

    def webhook(event, handler=None):
        """Declare a webhook, with the privileges Shopware demands for it."""
        if event not in hooks:
            name = re.sub(r"[^a-z0-9]+", "-", event.lower()).strip("-")
            url = "%s/webhook/%s" % (backend, name)
            manifest_webhooks.append((name, url, event))
            hooks[event] = {"event": event, "url": url, "handlers": []}
            contract["webhooks"].append(hooks[event])
            for priv in sw.hookable(event) or []:
                entity, _, op = priv.rpartition(":")
                if op in perms:
                    allow(op, entity)
        if handler:
            hooks[event]["handlers"].append(handler)

    manifest_webhooks, manifest_admin = [], []
    internal = own_events(g)
    renamed, by_class = entity_renames(g)

    # -- meta ----------------------------------------------------------------
    comp = (g.first("plugin.meta").config if g.first("plugin.meta") else {})
    extra = comp.get("extra") if isinstance(comp.get("extra"), dict) else {}
    authors = comp.get("authors") if isinstance(comp.get("authors"), list) else []
    author = (authors[0].get("name") if authors and isinstance(authors[0], dict) else "") or extra.get("manufacturer", "") or "unknown"

    def localised(value, fallback):
        out = {"default": fallback}
        if isinstance(value, dict) and value:
            out["default"] = value.get("en-GB") or list(value.values())[0]
            for lang, text in value.items():
                if lang != "en-GB":
                    out[lang] = text
        elif isinstance(value, str) and value:
            out["default"] = value
        return out

    lic = comp.get("license")
    meta = manifest_node("app.meta", app.meta["name"], {
        "name": app.meta["name"],
        "label": localised(extra.get("label"), app.meta["name"]),
        "description": localised(extra.get("description") or comp.get("description"), ""),
        "author": author,
        "copyright": extra.get("copyright") or "(c) " + author,
        "version": app.meta["version"] or "1.0.0",
        "license": lic[0] if isinstance(lic, list) and lic else (lic or "proprietary"),
    })
    if res + "config/plugin.png" in compiled:
        meta.config["icon"] = "Resources/config/plugin.png"
        meta.config = dict((k, meta.config[k]) for k in
                           ("name", "label", "description", "author", "copyright", "version", "icon", "license"))
        carry(res + "config/plugin.png", "Resources/config/plugin.png", meta, "described")
    setup = manifest_node("app.setup", "setup", {"registrationUrl": contract["registration"]})

    # -- node by node --------------------------------------------------------
    config_done = False
    for n in list(g.nodes.values()):
        k, c = n.kind, n.config
        if k == "plugin.meta":
            verdict(n, "auto", "manifest.xml <meta>", "Name, label, version and licence taken from composer.json.")
        elif k in ("config.card", "config.fragment", "config.tab"):
            src = n.files[0] if n.files else None
            if src and not config_done:
                config_done = True
                dst = "Resources/config/config.xml"
                try:
                    entry = liftxml.lift(app, dst, compiled[src], schemas.CONFIG)
                    entry["blob"] = app.put_blob(compiled[src])
                    app.files[dst] = entry
                except XmlUnsupported:
                    holder = app.add("residual", "declarative", "config", {})
                    app.files[dst] = {"blob": app.put_blob(compiled[src]), "mode": "carried", "node": holder.id}
            foreign = sorted(set(
                comp.get("component") for comp in aslist(c.get("component"))
                if isinstance(comp, dict) and comp.get("component") not in sw.symbols()["configComponents"]))
            if k == "config.card" and foreign:
                verdict(n, "manual", "Resources/config/config.xml", "Uses %s. Apps may only use %s; replace "
                        "the component or Shopware refuses the app." % (
                            ", ".join(foreign), ", ".join(sw.symbols()["configComponents"])))
            else:
                verdict(n, "auto", "Resources/config/config.xml", "Same file format in apps and plugins.")
        elif k == "asset.data":
            verdict(n, "remote", "app backend", "Data files read by the PHP code. They move with that code.")
        elif k in ("storefront.template", "i18n.snippets", "theme.config", "storefront.bundle", "asset.static"):
            copy = app.add(k, n.tier, n.id.split(":", 1)[1], dict(c))
            copy.effects = list(n.effects)
            moved = 0
            for path in n.files:
                if path.startswith(res):
                    carry(path, "Resources/" + path[len(res):], copy, g.files[path]["mode"])
                    moved += 1
            if not moved:
                del app.nodes[copy.id]
                verdict(n, "dropped", "-", "Files outside the resource folder are not part of an app.")
            elif k == "storefront.template":
                verdict(n, "partial", "Resources/views/", "Template is carried. Data it reads from PHP "
                        "(page extensions, controller variables) has to be provided by an app script.")
            else:
                verdict(n, "auto", "Resources/", "Carried unchanged.")
        elif k == "admin.bundle":
            modules = [e.split(":", 2)[2] for e in n.effects if e.startswith("admin:module:")]
            overrides = [e.split(":", 2)[2] for e in n.effects if e.startswith(("admin:override:", "admin:extend:"))]
            parents = [e.split(":", 2)[2] for e in n.effects if e.startswith("admin:nav-parent:")]
            for name in modules:
                manifest_admin.append((name, "%s/admin/%s" % (backend, name), parents[0] if parents else "sw-extension"))
                contract["adminModules"].append({"name": name, "source": "%s/admin/%s" % (backend, name)})
            if overrides:
                verdict(n, "blocked", "-", "Overrides core administration components in-process (%s). Apps "
                        "cannot; rebuild these as Meteor Admin SDK extensions." % ", ".join(overrides))
            else:
                verdict(n, "manual", "manifest.xml <admin>", "Module declared as an iframe. Its UI has to be "
                        "served by the app backend and use the Meteor Admin SDK.")
        elif k == "php.entity-definition":
            v, why = _entity(app, n, renamed, by_class)
            name = (c.get("entity") or {}).get("name")
            if name:
                for op in perms:
                    allow(op, renamed[name])
            verdict(n, v, "Resources/entities.xml", why)
        elif k in ("php.entity-translation", "php.entity-mapping"):
            verdict(n, "partial", "Resources/entities.xml", "Folded into the custom entity (translatable "
                    "fields, many-to-many). Check the generated fields.")
        elif k in ("php.entity", "php.collection"):
            verdict(n, "auto", "-", "Not needed: custom entities use generic entity classes.")
        elif k == "php.migration":
            tables = [t.split(" ", 1)[1] for t in (c.get("migration") or {}).get("tables", [])]
            if tables and all(t in renamed or any(t.startswith(e + "_") for e in renamed) for t in tables):
                verdict(n, "auto", "Resources/entities.xml", "Schema is created by Shopware from the custom "
                        "entity. Existing rows need a one-off data migration (tables are renamed).")
            else:
                verdict(n, "manual", "-", "Changes tables that are not custom entities (%s)."
                        % (", ".join(tables) or "unknown"))
        elif k == "php.subscriber":
            worst, notes = "remote", []
            for ev in c.get("events") or []:
                name = ev.get("event", "?")
                handler = {"class": c.get("class"), "method": ev.get("method"), "priority": ev.get("priority", 0)}
                if name in internal:
                    notes.append("%s is the plugin's own event and stays inside the backend" % name)
                elif sw.hookable(name) is not None:
                    webhook(name, handler)
                elif _ENTITY_EVENT.match(name) and _ENTITY_EVENT.match(name).group(1) in renamed:
                    notes.append("%s: Shopware sends no webhook for custom entities; call the handler from "
                                 "the code that writes the entity" % name)
                    worst = _worse(worst, "manual")
                elif _ENTITY_EVENT.match(name):
                    notes.append("%s: Shopware sends entity webhooks only for %s"
                                 % (name, ", ".join(sw.symbols()["hookableEntities"])))
                    worst = _worse(worst, "blocked")
                elif name.startswith(_BUSINESS):
                    notes.append("%s is not an event %s offers to webhooks" % (name, sw.version()))
                    worst = _worse(worst, "manual")
                elif name.startswith("class:") and name.endswith("PageLoadedEvent"):
                    hook = _kebab(name.split("\\")[-1][:-len("Event")])
                    notes.append("%s: port to an app script in Resources/scripts/%s/" % (name.split("\\")[-1], hook))
                    worst = _worse(worst, "manual")
                elif name.endswith(".loaded") or "search.result" in name:
                    notes.append("%s runs at read time; webhooks are asynchronous, so there is no equivalent" % name)
                    worst = _worse(worst, "blocked")
                elif name.startswith("kernel."):
                    notes.append("%s hooks into the HTTP kernel; apps cannot" % name)
                    worst = _worse(worst, "blocked")
                else:
                    notes.append("%s could not be mapped to a webhook" % name)
                    worst = _worse(worst, "manual")
            notes = sorted(set(notes), key=notes.index)
            verdict(n, worst, "manifest.xml <webhooks>",
                    "Handlers run in the app backend." + (" " + "; ".join(notes) + "." if notes else ""))
        elif k == "php.controller":
            scopes = sorted(set(s for r in c.get("routes") or [] for s in r.get("scope") or [])) or ["?"]
            verdict(n, "manual", "Resources/scripts/", "%d route(s) in scope %s. Port to app script endpoints "
                    "(storefront-*, store-api-*, api-*) or serve them from the app backend."
                    % (len(c.get("routes") or []), ", ".join(scopes)))
        elif k == "php.decorator":
            target = c.get("decorates", "?")
            hint = ""
            if "Price" in target:
                hint = " For prices, the product-pricing and cart app script hooks are the closest mechanism."
            verdict(n, "blocked", "-", "Decorates %s. Apps cannot decorate services.%s" % (target, hint))
        elif k == "php.plugin-class":
            events = sorted(set(LIFECYCLE_EVENT[m] for m in c.get("lifecycle") or [] if m in LIFECYCLE_EVENT))
            for ev in events:
                webhook(ev, {"class": c.get("class"), "method": "lifecycle", "priority": 0})
            verdict(n, "remote" if events else "auto", "manifest.xml <webhooks>",
                    "Lifecycle code becomes handlers for %s." % ", ".join(events) if events
                    else "No lifecycle code; the manifest replaces the plugin class.")
        elif k in ("php.di-fragment", "php.di-config"):
            verdict(n, "dropped", "-", "Service container configuration. Apps have no container; the backend "
                    "keeps its own.")
        elif k in BLOCKED:
            verdict(n, "blocked", "-", BLOCKED[k])
        elif k in MANUAL:
            verdict(n, "manual", "-", MANUAL[k])
        elif k in SUPPORT:
            verdict(n, "remote", "app backend", SUPPORT[k])
        elif n.tier == "inert":
            verdict(n, "dropped", "-", "Tests, tooling or documentation; not part of the runtime.")
        else:
            verdict(n, "manual", "-", "No placement rule for this capability yet.")

        if k.startswith("php.") or k == "native.vendor":
            for e in n.effects:
                parts = e.split(":", 2)
                if (parts[0] == "dal" and len(parts) == 3 and parts[1] in ("read", "write", "delete")
                        and parts[2] != "scheduled_task"):
                    entity = renamed.get(parts[2], parts[2])
                    for op in {"read": ["read"], "write": ["create", "update"], "delete": ["delete"]}[parts[1]]:
                        allow(op, entity)
            if k == "php.scheduled-task" and c.get("task"):
                contract["jobs"].append(dict(c["task"], **{"class": c.get("class")}))
            if plan[-1]["verdict"] in ("remote", "manual", "blocked"):
                contract["code"].append({"class": c.get("class") or n.id, "kind": k, "files": n.files,
                                         "effects": [e for e in n.effects if not e.startswith("dal:")]})

    # -- manifest sections, in schema order ------------------------------------
    for name, source, parent in manifest_admin:
        # <module> needs a parent: the menu entry the plugin's module sat under, else Extensions.
        manifest_node("app.admin-module", name, {"name": name, "source": source, "parent": parent,
                                                 "label": {"default": name}})
    if any(perms.values()):
        manifest_node("app.permissions", "permissions", dict((op, v) for op, v in perms.items() if v))
    for name, url, event in manifest_webhooks:
        manifest_node("app.webhook", name, {"name": name, "url": url, "event": event})
    needs_backend = bool(manifest_webhooks or contract["adminModules"])
    if not needs_backend:
        del app.nodes[setup.id]
        contract["registration"] = None
    for node in list(app.nodes.values()):
        if node.kind.startswith("app."):
            _describe_app_node(node)

    # Work recorded in the bundle: verdicts set by hand or by an agent, and edits to the app itself.
    placement = g.meta.get("placement") or {}
    for p in plan:
        if p["node"] in placement and placement[p["node"]] != p["verdict"]:
            p["why"] = "Set to %s in the document (the projection said %s). %s" % (
                placement[p["node"]], p["verdict"], p["why"])
            p["verdict"] = placement[p["node"]]
    contract["patchLog"] = [list(entry) for entry in apply_ops(app, g.meta.get("appPatch") or [])]
    validate(app)
    return app, plan, contract


def _worse(a, b):
    return a if _RANK[a] >= _RANK[b] else b


_FIELD_NAME = re.compile(r"^[A-Za-z0-9_]+$")


def _entity(app, n, renamed, by_class):
    """Emit a custom entity for an entity definition. -> (verdict, why)."""
    ent = n.config.get("entity") or {}
    name = ent.get("name")
    if not name:
        return "manual", "The entity name could not be read statically."
    fields, skipped, assoc, aware = X("fields"), [], 0, False
    required_fk = set(f.get("storage") for f in ent.get("fields", [])
                      if f["type"] == "FkField" and "Required" in f.get("flags", []))
    for f in ent.get("fields", []):
        t, flags = f["type"], f.get("flags", [])
        if t in IMPLICIT:
            continue
        if f.get("storage") and not _FIELD_NAME.match(str(f["storage"])):
            # Shopware's schema allows letters, digits and underscores; anything else is a name
            # that could not be read from the code (an unresolved constant, an expression).
            skipped.append("%s %s (name not readable)" % (t, f["storage"]))
        elif t in ("CustomFields", "CustomFieldsField"):
            aware = True
        elif t in SCALAR and f.get("storage"):
            # store-api-aware is mandatory in entities.xml; a field is hidden from the Store API unless flagged.
            attrs = {"name": f["storage"], "store-api-aware": "true" if "ApiAware" in flags else "false"}
            if "Required" in flags:
                attrs["required"] = "true"
            fields.children.append(X(SCALAR[t], attrs))
        elif t in ASSOC and f.get("storage") and f.get("refs"):
            ref = f["refs"][0]
            attrs = {"name": f["storage"], "reference": by_class.get(ref) or _entity_guess(ref),
                     "store-api-aware": "true" if "ApiAware" in flags else "false"}
            if ASSOC[t] in ("many-to-one", "one-to-one"):
                fk = f.get("property")
                attrs["on-delete"] = "cascade" if fk in required_fk else "set-null"
                if fk in required_fk:
                    attrs["required"] = "true"
            elif ASSOC[t] == "one-to-many":
                attrs["on-delete"] = "cascade"
            fields.children.append(X(ASSOC[t], attrs))
            assoc += 1
        else:
            skipped.append("%s %s" % (t, f.get("storage", "")))
    cfg = {"name": renamed[name], "fields": enc(fields)}
    if aware:
        cfg["custom-fields-aware"] = "true"
    path = "Resources/entities.xml"
    if path not in app.files:
        app.files[path] = liftxml.empty_entry(
            schemas.ENTITIES, {"xsi:noNamespaceSchemaLocation": schemas.ENTITIES_XSD}, {"xsi": schemas.XSI})
    node = app.add("app.custom-entity", "declarative", renamed[name], cfg)
    node.files.append(path)
    why = "Entity '%s' becomes '%s'." % (name, renamed[name]) if renamed[name] != name else "Entity kept."
    if skipped:
        return "partial", why + " Fields without a custom-entity equivalent: %s." % ", ".join(skipped)
    if assoc:
        return "partial", why + " %d association(s) generated; check reference and on-delete." % assoc
    return "auto", why


def summarise(plan):
    counts = dict((v, 0) for v in VERDICTS)
    for p in plan:
        counts[p["verdict"]] += 1
    runtime = sum(counts[v] for v in VERDICTS if v != "dropped")
    return {"counts": counts, "runtime": runtime,
            "cloudReady": counts["manual"] == 0 and counts["blocked"] == 0}
