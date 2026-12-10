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

import json
import re

from . import liftxml, schemas
from . import shopware as sw
from .compile import compile_graph
from .patch import apply_ops
from .decompile import (SCRIPT_ROUTE, _describe_app_node, _entity_guess, _kebab, inline_constants, reroute,
                        script_hook, twig_constants, twig_routes, twig_unguarded)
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
# The first-level keys of Shopware's own Administration texts (administration/src/app/snippet/en.json, 6.7).
CORE_ADMIN_SNIPPETS = frozenset((
    "global", "locale", "sidebar", "help-center", "mt-text-editor-toolbar-button-link", "sw-text-editor-toolbar",
    "sw-text-editor-toolbar-button-link", "sw-text-editor-toolbar-button-cms-data-mapping", "sw-tree", "sw-tree-item",
    "sw-sidebar-collapse", "sw-category-tree-field", "sw-error", "sw-not-found", "sw-property-search", "sw-property-assignment",
    "sw-language-info", "sw-language-switch", "sw-inheritance-warning", "sw-license-violation", "sw-sales-channel-switch",
    "sw-config-form-renderer", "sw-image-slider", "sw-confirm-modal", "sw-rule-modal", "sw-select-rule-create",
    "sw-shortcut-overview", "sw-discard-changes-modal", "sw-maintain-currencies-modal", "sw-privileges",
    "sw-custom-field-set-renderer", "sw-rating-stars", "sw-app", "sw-wizard", "sw-base-filter", "sw-boolean-filter",
    "sw-date-filter", "sw-existence-filter", "sw-filter-panel", "sw-sidebar-filter-panel", "sw-empty-state",
    "sw-restricted-rules", "sw-ai-copilot-warning", "sw-in-app-purchase-checkout", "sw-datepicker", "sw-context-button",
    "sw-vector-field", "sw-model-editor", "sw-request-consent-modal", "sw-ui-shell-update-2026-modal"))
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
    "wordpress.extension": "The WooCommerce extension's PHP and the WordPress runtime it calls. Moves to the app backend with the bridge that fires its hooks.",
    "magento.module": "The Magento 2 module's PHP and the Magento runtime it calls. Moves to the app backend with the bridge that runs it.",
    "port.bridge": "The port contract and the manifest of the carried extensions. Moves to the app backend with the bridge.",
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


def _target(ref, me, by_class):
    if ref.startswith("entity:"):
        # an entity named outright (#[ManyToOne(entity: 'customer')]): the plugin's own, renamed, or Shopware's
        return by_class.get(ref) or ref[7:]
    return me if ref in ("self", "static") else (by_class.get(ref) or _entity_guess(ref))


class _Everything(object):
    """Stands for the routes of a Shopware version whose routes are not known: nothing is foreign to it."""

    def __contains__(self, name):
        return True


def _stub_script(route, hook, declared):
    """The script behind a rerouted link. It says what stood there and answers 501, so the page around the
    link works and the missing part says what it is."""
    cls, r = declared or (None, {})
    was = "%s::%s" % (cls, r.get("method")) if cls else "a controller that is not part of this extension"
    lines = [
        "{# Generated by ZX. This endpoint stands in for a route of the plugin.",
        "",
        "   Route   %s%s" % (route, "   %s %s" % ("|".join(r.get("methods") or ["ANY"]), r.get("path")) if cls else ""),
        "   Was     %s" % was,
        "   Now     /storefront/script/%s   path('%s', {hook: '%s'})" % (hook, SCRIPT_ROUTE, hook),
        "",
        "   The app's templates link here already; what the route took in its path arrives as query",
        "   parameters (hook.query). Until the controller's work is written below, the endpoint answers 501. #}",
        "{% do hook.setResponse(services.response.json({ 'message': '" + route + " is not written yet' }, 501)) %}",
        "",
    ]
    return "\n".join(lines).encode("utf-8")


def unsafe_associations(g, renamed, by_class):
    """Associations of the plugin's entities that a custom entity must not carry. -> {(entity, field): why}

    Shopware builds both ends of every custom-entity association itself: declaring A -> B makes it attach the
    reverse side to B. If B leads back to A, that never ends. Shopware accepts such an app, and from then on
    every request of the shop crashes. A plugin declares both directions as a matter of course, so one of them
    goes: the parent's one-to-many stays, and the child's many-to-one is the reverse side Shopware adds.
    """
    own, known = set(renamed.values()), set(sw.symbols()["entities"])
    drop, edges = {}, []
    for n in g.by_kind("php.entity-definition"):
        ent = n.config.get("entity") or {}
        if not ent.get("name"):
            continue
        me = renamed[ent["name"]]
        for f in ent.get("fields", []):
            if f["type"] not in ASSOC or not f.get("storage") or not f.get("refs"):
                continue
            target = _target(f["refs"][0], me, by_class)
            if target == me:
                drop[(me, f["storage"])] = "refers to its own entity, which crashes the shop"
            elif target not in own and target not in known:
                drop[(me, f["storage"])] = ("refers to %s, which is not an entity of %s or of this extension; "
                                            "Shopware refuses the installation" % (target, sw.version()))
            elif target in own:
                edges.append((0 if ASSOC[f["type"]] == "one-to-many" else 1, len(edges), me, f["storage"], target))
    leads = {}

    def reaches(a, b, seen=None):
        seen = seen or set()
        if a == b:
            return True
        seen.add(a)
        return any(reaches(c, b, seen) for c in leads.get(a, ()) if c not in seen)

    for _, _, me, field, target in sorted(edges):
        if reaches(target, me):
            drop[(me, field)] = ("is the reverse side of an association %s already declares; Shopware adds it "
                                 "itself, and declaring both crashes the shop" % target)
        else:
            leads.setdefault(me, set()).add(target)
    return drop


_COMPONENT = re.compile(r'([ \t]*)<component\b([^>]*)>(.*?)</component>([ \t]*\r?\n?)', re.S)
# what a field a merchant fills in consists of; a component with other elements is a widget with settings of its own
_PLAIN_FIELD = frozenset(("name", "label", "placeholder", "helpText", "required", "disabled", "copyable", "bordered"))
_CARD = re.compile(r'[ \t]*<card\b[^>]*>.*?</card>[ \t]*\r?\n?', re.S)
_FIELD = re.compile(r"<(input-field|component)\b")


def app_config(data, allowed, entities):
    """A plugin's config.xml as an app may ship it: (bytes or None, {field: (component, stand-in or None)}).

    Shopware refuses an app whose config.xml names a component outside a short list, because the component
    would be the extension's own administration code. So a field drawn by such a component
      - becomes an input field, where the component is one of Shopware's that an input field equals,
      - becomes Shopware's entity select, where it picks an entity of the shop,
      - becomes an input field of the type of its default value, where that is a plain value, and a text
        field where it has a label, no default and nothing else an input field has not (the merchant
        types what the component let them pick),
      - and leaves the page otherwise (a component without a label shows something or is a button and
        keeps no value; one with elements of its own is a widget; a default that is a list needs its editor).
    None instead of bytes: no field is left, the app has no settings page."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data, {}
    changes = {}

    def child(body, tag):
        m = re.search(r"<%s>(.*?)</%s>" % (tag, tag), body, re.S)
        return m.group(1).strip() if m else None

    def plain(default):
        if not default or "<" in default or default[:1] in "[{":
            return None
        return ("bool" if default in ("true", "false") else "int" if re.fullmatch(r"-?\d+", default)
                else "float" if re.fullmatch(r"-?\d+\.\d+", default) else "text")

    def tags(body):
        return set(re.findall(r"<([A-Za-z][\w-]*)", body))

    typed = {}       # a component of the plugin -> the type its fields hold, read off one that has a default
    for m in _COMPONENT.finditer(text):
        name = re.search(r'\bname="([^"]*)"', m.group(2))
        if name and plain(child(m.group(3), "defaultValue")):
            typed.setdefault(name.group(1), plain(child(m.group(3), "defaultValue")))

    def one(m):
        lead, attrs, body, trail = m.groups()
        name = re.search(r'\bname="([^"]*)"', attrs)
        name = name.group(1) if name else ""
        if name in allowed:
            return m.group(0)
        field, default, entity = child(body, "name") or "", child(body, "defaultValue"), child(body, "entity")
        rest = re.sub(r'\s*\bname="[^"]*"', "", attrs)
        if name in CONFIG_FIELDS:
            kind = CONFIG_FIELDS[name]
            if name == "sw-number-field" and re.search(r"<numberType>\s*float\s*</numberType>", body):
                kind = "float"
            if name == "sw-tagged-field":
                body = _lines_default(body)
        elif entity and entity in entities:
            select = "sw-entity-multi-id-select" if "multi" in name else "sw-entity-single-select"
            changes[field] = (name, "<component name=\"%s\">" % select)
            return '%s<component name="%s"%s>%s</component>%s' % (lead, select, rest, body, trail)
        elif plain(default) or name in typed:
            kind = typed.setdefault(name, plain(default))
        elif default is None and "label" in tags(body) and tags(body) <= _PLAIN_FIELD:
            kind = "text"        # it has a label and keeps a value of a type nobody states: the merchant types it
        else:
            changes[field] = (name, None)
            return ""
        changes[field] = (name, '<input-field type="%s">' % kind)
        body = re.sub(r"[ \t]*<(bordered|entity|numberType)>.*?</\1>[ \t]*\r?\n?", "", body, flags=re.S)
        return '%s<input-field type="%s"%s>%s</input-field>%s' % (lead, kind, rest, body, trail)

    def card(m):
        after = _COMPONENT.sub(one, m.group(0))
        # a card whose fields are all gone would be an empty box
        return "" if after != m.group(0) and not _FIELD.search(after) else after

    def named(m):
        # <componentName> inside an input field asks for a component just the same; without it the field's type draws it
        if m.group(1).strip() in allowed:
            return m.group(0)
        field = child(text[text.rfind("<input-field", 0, m.start()):m.start()], "name") or ""
        changes[field] = (m.group(1).strip(), "its <input-field>")
        return ""

    out = _CARD.sub(card, text)
    out = re.sub(r"[ \t]*<componentName>(.*?)</componentName>[ \t]*\r?\n?", named, out, flags=re.S)
    # A comment between the cards or above <config>: Shopware reads the document's first node and every
    # child of <config> and of a <tab> as an element, and ends the installation with a TypeError on a comment.
    plain_out, stack = [], []
    for part in re.split(r"(<!--.*?-->|<[^>]+>)", out, flags=re.S):
        if part.startswith("<!--"):
            if not stack or stack[-1] in ("config", "tab"):        # before <config> too: a licence header
                changes.setdefault("", ("a comment between the cards", None))
                if plain_out and not plain_out[-1].strip():
                    plain_out.pop()
                continue
        elif part.startswith("</"):
            stack and stack.pop()
        elif part.startswith("<") and not part.startswith(("<?", "<!")) and not part.endswith("/>"):
            stack.append(re.match(r"<([\w:-]+)", part).group(1))
        plain_out.append(part)
    out = "".join(plain_out)
    if not changes:
        return data, {}
    if not _FIELD.search(out):
        return None, changes
    return out.encode("utf-8"), changes


def _lines_default(body):
    """A list default (`[]`, `["127.0.0.1"]`) as a textarea's text, one word per line; none for an empty list."""
    def lines(d):
        try:
            words = json.loads(d.group(1))
        except ValueError:
            return d.group(0)
        if not isinstance(words, list):
            return d.group(0)
        return "" if not words else "<defaultValue>%s</defaultValue>" % "\n".join(str(w) for w in words)
    return re.sub(r"<defaultValue>\s*(\[.*?\])\s*</defaultValue>", lines, body, flags=re.S)


def _is_translation(n):
    return ("entity-translation" in (n.config.get("roles") or [])
            or any(str(e).endswith("EntityTranslationDefinition") for e in n.config.get("extends") or []))


def translation_fields(g):
    """Translation definitions another entity of the plugin names in its TranslationsAssociationField.
    A custom entity has no such definition of its own: its fields are declared translatable on the parent,
    and Shopware makes <parent>_translation with them. -> {translation class: {"parent": name, "fields": {property: field}}}"""
    defs = dict((n.config.get("class"), n) for n in g.by_kind("php.entity-definition") if _is_translation(n))
    out = {}
    for n in g.by_kind("php.entity-definition"):
        ent = n.config.get("entity") or {}
        for f in ent.get("fields", []):
            ref = (f.get("refs") or [None])[0]
            if f["type"] == "TranslationsAssociationField" and ref in defs and ent.get("name"):
                fields = (defs[ref].config.get("entity") or {}).get("fields", [])
                out[ref] = {"parent": ent["name"], "fields": dict((x.get("property"), x) for x in fields if x["type"] in SCALAR)}
    return out


def entity_renames(g):
    """Entity definitions become custom entities. -> ({old name: new name}, {definition class: new name})"""
    renamed, by_class = {}, {}
    for n in g.by_kind("php.entity-definition"):
        name = (n.config.get("entity") or {}).get("name")
        if name:
            renamed[name] = name if name.startswith(("custom_entity_", "ce_")) else "custom_entity_" + name
            by_class[n.config.get("class")] = renamed[name]
            by_class["entity:" + name] = renamed[name]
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


# Administration components a plugin's configuration may use and an app's may not, each with the
# input field of an app that the administration renders the same way, and stores the same value for.
CONFIG_FIELDS = {
    "sw-switch-field": "bool", "sw-checkbox-field": "checkbox", "sw-text-field": "text",
    "sw-textarea-field": "textarea", "sw-password-field": "password", "sw-url-field": "url",
    "sw-colorpicker": "colorpicker", "sw-datepicker": "datetime", "sw-number-field": "int",
    "sw-single-select": "single-select", "sw-multi-select": "multi-select", "sw-select-field": "single-select",
    # a list of free words (IP addresses, roles): one per line in the app; the host hands the plugin the
    # list it expects (Remote\\SystemConfig reads the plugin's own config.xml for which settings are lists)
    "sw-tagged-field": "textarea",
}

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
    unsafe = unsafe_associations(g, renamed, by_class)
    translations = translation_fields(g)
    # Routes the templates link to that Shopware does not have: they were the plugin's controllers.
    known_routes = set(sw.symbols().get("routes") or [])
    linked_routes = set(r for t in g.by_kind("storefront.template") for r in t.config.get("links") or []
                        if r not in known_routes) if known_routes else set()
    if not known_routes:
        known_routes = _Everything()
    stubs = {}       # route name -> hook of the script endpoint that stands in for it

    # -- meta ----------------------------------------------------------------
    comp = (g.first("plugin.meta").config if g.first("plugin.meta") else {})
    extra = comp.get("extra") if isinstance(comp.get("extra"), dict) else {}
    authors = comp.get("authors") if isinstance(comp.get("authors"), list) else []
    author = (authors[0].get("name") if authors and isinstance(authors[0], dict) else "") or extra.get("manufacturer", "") or "unknown"

    def localised(value, fallback):
        out = {"default": fallback}
        if isinstance(value, dict) and value:
            # composer.json is free text: 'de_DE' is common there, a manifest only takes 'de-DE'
            value = dict((str(lang).replace("_", "-"), text) for lang, text in value.items() if isinstance(text, str))
            out["default"] = value.get("en-GB") or (list(value.values()) or [fallback])[0]
            for lang, text in value.items():
                if lang != "en-GB" and re.fullmatch(r"[a-z]{2,3}-[A-Z]{2}", lang):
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
    config_changes = {}       # field name -> (the plugin's component, what stands in for it or None)
    for n in list(g.nodes.values()):
        k, c = n.kind, n.config
        if k == "plugin.meta":
            verdict(n, "auto", "manifest.xml <meta>", "Name, label, version and licence taken from composer.json.")
        elif k in ("config.card", "config.fragment", "config.tab"):
            src = n.files[0] if n.files else None
            if src and not config_done:
                config_done = True
                dst = "Resources/config/config.xml"
                # an app may not name the plugin's own admin components: fields drawn by them change or go
                data, config_changes = app_config(compiled[src], sw.symbols()["configComponents"], sw.symbols().get("entities") or ())
                if data is not None:
                    try:
                        entry = liftxml.lift(app, dst, data, schemas.CONFIG)
                        entry["blob"] = app.put_blob(data)
                        app.files[dst] = entry
                    except XmlUnsupported:
                        holder = app.add("residual", "declarative", "config", {})
                        app.files[dst] = {"blob": app.put_blob(data), "mode": "carried", "node": holder.id}
            changed = [(comp.get("name"), config_changes[comp.get("name")])
                       for comp in aslist(c.get("component")) + aslist(c.get("input-field"))
                       if isinstance(comp, dict) and comp.get("name") in config_changes]
            if k == "config.card" and changed and all(was in CONFIG_FIELDS for _, (was, _) in changed):
                verdict(n, "auto", "Resources/config/config.xml", "Same file format; %s written as the input "
                        "field of the same kind, which apps may use." % ", ".join(sorted(set(was for _, (was, _) in changed))))
            elif k == "config.card" and changed:
                kept = ["%s (%s) is now %s" % (name, was, now) for name, (was, now) in changed if now]
                gone = ["%s (%s)" % (name, was) for name, (was, now) in changed if not now]
                why = "An app's settings page may only use Shopware's fields and %s." % ", ".join(sw.symbols()["configComponents"])
                if kept:
                    why += " Drawn by a field of Shopware instead of the plugin's component: %s." % "; ".join(kept)
                if gone:
                    why += (" Not on the settings page any more, because only the plugin's own administration code can "
                            "draw it: %s. The PHP code still reads these settings: the host answers with the default of "
                            "the plugin's config.xml until a value is stored through the API." % ", ".join(gone))
                verdict(n, "partial", "Resources/config/config.xml", why)
            else:
                verdict(n, "auto", "Resources/config/config.xml", "Same file format in apps and plugins.")
        elif k == "asset.data":
            verdict(n, "remote", "app backend", "Data files read by the PHP code. They move with that code.")
        elif k in ("storefront.template", "i18n.snippets", "theme.config", "storefront.bundle", "asset.static"):
            copy = app.add(k, n.tier, n.id.split(":", 1)[1], dict(c))
            copy.effects = list(n.effects)
            moved = 0
            inlined, missing, rerouted, cut = 0, [], 0, []
            for path in n.files:
                if path.startswith(res):
                    carry(path, "Resources/" + path[len(res):], copy, g.files[path]["mode"])
                    moved += 1
                    regard = False
                    if k == "i18n.snippets" and c.get("scope") == "administration" and path.endswith(".json"):
                        # An app may add texts to the Administration, but not below a key Shopware's own
                        # texts have ('global', 'sw-app', ...): Shopware ends the installation over one.
                        try:
                            texts = json.loads(compiled[path].decode("utf-8"))
                        except ValueError:
                            texts = None
                        core = sorted(key for key in texts if key in CORE_ADMIN_SNIPPETS) if isinstance(texts, dict) else []
                        if core:
                            kept = dict((key, value) for key, value in texts.items() if key not in CORE_ADMIN_SNIPPETS)
                            app.files["Resources/" + path[len(res):]]["blob"] = app.put_blob(
                                (json.dumps(kept, indent=4, ensure_ascii=False) + "\n").encode("utf-8"))
                            cut = sorted(set(cut) | set(core))
                    if k == "storefront.template" and c.get("constants") and path.endswith(".twig"):
                        # An app has no PHP classes: a template that reads one of the plugin's constants
                        # fails every page it is part of. Their values are known, so they are written in.
                        text, inlined = inline_constants(compiled[path].decode("utf-8", "replace"), c["constants"])
                        app.files["Resources/" + path[len(res):]]["blob"] = app.put_blob(text.encode("utf-8"))
                        missing = sorted(name for name, value in c["constants"].items() if value is None)
                        copy.config = dict(copy.config)
                        copy.config.pop("constants", None)
                        if missing:
                            copy.config["constants"] = dict((name, None) for name in missing)
                        regard = True
                    if k == "storefront.template" and path.endswith(".twig"):
                        # Nor has an app routes of its own: a link to one of the plugin's controllers fails the
                        # page. The one route an app can add to is the script endpoint, so the link goes there.
                        own = dict((r, script_hook(r)) for r in c.get("links") or [] if r not in known_routes)
                        if own:
                            dst = "Resources/" + path[len(res):]
                            text, count = reroute(app.blobs[app.files[dst]["blob"]].decode("utf-8", "replace"), own)
                            app.files[dst]["blob"] = app.put_blob(text.encode("utf-8"))
                            copy.config = dict(copy.config, links=twig_routes(text))
                            regard = True
                            rerouted += count
                            stubs.update(own)
                    if regard:
                        # what is still used under a condition, read from the text as it now stands
                        text = app.blobs[app.files["Resources/" + path[len(res):]]["blob"]].decode("utf-8", "replace")
                        left = sorted((set(twig_constants(text)) | set(twig_routes(text))) - twig_unguarded(text))
                        copy.config = dict((key, v) for key, v in copy.config.items() if key != "guarded")
                        if left:
                            copy.config["guarded"] = left
            if not moved:
                del app.nodes[copy.id]
                verdict(n, "dropped", "-", "Files outside the resource folder are not part of an app.")
            elif k == "storefront.template" and missing:
                verdict(n, "manual", "Resources/views/", "Template reads PHP constants whose value could not be "
                        "read from the code (%s). An app has no PHP classes, so every page with this template "
                        "fails until they are replaced." % ", ".join(missing))
            elif k == "storefront.template":
                changes = (["%d PHP constant(s) replaced by their values" % inlined] if inlined else []) + (
                    ["%d link(s) to the plugin's routes pointed at script endpoints, which answer 501 until "
                     "they are written" % rerouted] if rerouted else [])
                verdict(n, "partial", "Resources/views/", "Template is carried%s. Data it reads from PHP "
                        "(page extensions, controller variables) has to be provided by an app script."
                        % (", with " + " and ".join(changes) if changes else ""))
            elif cut:
                verdict(n, "partial", "Resources/", "Carried without the texts below %s: those keys are Shopware's own, and "
                        "Shopware refuses an app that adds to them. The plugin's administration in the frame brings "
                        "its texts itself." % ", ".join(cut))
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
        elif k == "php.entity-definition" and c.get("class") in translations:
            name = (c.get("entity") or {}).get("name")
            if name:
                for op in perms:
                    allow(op, renamed[name])
            verdict(n, "auto", "Resources/entities.xml", "Translations of %s: folded into it as translatable "
                    "fields, which Shopware stores in %s." % (translations[c["class"]]["parent"], renamed.get(name, name)))
        elif k == "php.entity-definition":
            v, why = _entity(app, n, renamed, by_class, unsafe, translations)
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
            linked = sorted(script_hook(r["name"]) for r in c.get("routes") or [] if r.get("name") in linked_routes)
            verdict(n, "manual", "Resources/scripts/", "%d route(s) in scope %s. Port to app script endpoints "
                    "(storefront-*, store-api-*, api-*) or serve them from the app backend.%s"
                    % (len(c.get("routes") or []), ", ".join(scopes),
                       " The templates link to %d of them; a script that answers 501 stands in for each: %s."
                       % (len(linked), ", ".join("storefront-" + h for h in linked)) if linked else ""))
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

    # -- stand-ins for the routes the templates link to --------------------------
    declared = dict((r["name"], (n.config.get("class") or n.id, r)) for n in g.nodes.values()
                    for r in n.config.get("routes") or [] if r.get("name"))
    for route, hook in sorted(stubs.items()):
        rel = "storefront-%s/%s.twig" % (hook, hook)
        if "Resources/scripts/" + rel in app.files:
            continue
        script = app.add("app.script", "sandbox", rel, {"hook": "storefront-" + hook, "file": rel,
                                                        "services": ["response"]})
        script.effect("script:hook:storefront-" + hook)
        app.files["Resources/scripts/" + rel] = {"blob": app.put_blob(_stub_script(route, hook, declared.get(route))),
                                                 "mode": "described", "node": script.id}
        script.files.append("Resources/scripts/" + rel)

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


def _entity(app, n, renamed, by_class, unsafe=None, translations=None):
    """Emit a custom entity for an entity definition. -> (verdict, why)."""
    ent = n.config.get("entity") or {}
    name = ent.get("name")
    if not name:
        return "manual", "The entity name could not be read statically."
    fields, skipped, assoc, aware, strings, taken = X("fields"), [], 0, False, [], set()
    unsafe = unsafe or {}
    required_fk = set(f.get("storage") for f in ent.get("fields", [])
                      if f["type"] == "FkField" and "Required" in f.get("flags", []))
    translated = {}
    for f in ent.get("fields", []):
        ref = (f.get("refs") or [None])[0]
        if f["type"] == "TranslationsAssociationField" and ref in (translations or {}):
            translated.update(translations[ref]["fields"])
    for f in ent.get("fields", []):
        t, flags = f["type"], f.get("flags", [])
        translatable = False
        if t == "TranslatedField" and f.get("property") in translated:
            # the value lives in the translation definition: its type and column, declared translatable here
            f, translatable = translated[f["property"]], True
            t, flags = f["type"], f.get("flags", []) + [x for x in flags if x == "ApiAware"]
        if t in IMPLICIT:
            continue
        if f.get("storage") in ("id", "created_at", "updated_at") or (t in SCALAR and f.get("storage") in taken):
            # Shopware adds these three columns to every custom entity, and a name can be a column once:
            # with either twice the installation ends in the database ("column already exists").
            continue
        if t in SCALAR and f.get("storage"):
            taken.add(f["storage"])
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
            if translatable:
                attrs["translatable"] = "true"
            if SCALAR[t] == "text" and "AllowHtml" in flags:
                # Without it Shopware strips every tag. With it the markup is kept, but always sanitized:
                # a custom entity has no AllowHtml(false).
                attrs["allow-html"] = "true"
            fields.children.append(X(SCALAR[t], attrs))
            if SCALAR[t] == "string":
                strings.append(f["storage"])
        elif t in ASSOC and f.get("storage") and (renamed[name], f["storage"]) in unsafe:
            why = unsafe[(renamed[name], f["storage"])]
            fk = f.get("property")
            if (ASSOC[t] in ("many-to-one", "one-to-one") and not why.startswith("is the reverse side")
                    and fk and _FIELD_NAME.match(str(fk)) and fk not in strings):
                # The association cannot be declared, but the id it stores is still a value worth keeping:
                # a plain field. The shop does not join on it; a backend that knows the definition can.
                fields.children.append(X("string", {"name": fk, "store-api-aware": "false"}))
                why += "; its key %s is kept as a plain field" % fk
            skipped.append("%s %s (%s)" % (t, f["storage"], why))
        elif t in ASSOC and f.get("storage") and f.get("refs"):
            target = _target(f["refs"][0], renamed[name], by_class)
            attrs = {"name": f["storage"], "reference": target,
                     "store-api-aware": "true" if "ApiAware" in flags else "false"}
            if ASSOC[t] in ("many-to-one", "one-to-one"):
                fk = f.get("property")
                attrs["on-delete"] = "cascade" if fk in required_fk else "set-null"
                if fk in required_fk:
                    attrs["required"] = "true"
            elif ASSOC[t] == "one-to-many":
                # Shopware refuses a cascade from one of its own tables into a custom entity.
                attrs["on-delete"] = "cascade" if target.startswith(("custom_entity_", "ce_")) else "set-null"
            fields.children.append(X(ASSOC[t], attrs))
            assoc += 1
        else:
            skipped.append("%s %s" % (t, f.get("storage", "")))
    cfg = {"name": renamed[name], "fields": enc(fields)}
    if aware and strings:
        # Shopware accepts custom fields only on an entity that names a string field as its label.
        cfg["custom-fields-aware"] = "true"
        cfg["label-property"] = next((s for s in strings if s in ("name", "label", "title")), strings[0])
    elif aware:
        skipped.append("CustomFields (Shopware needs a string field as the entity's label for that)")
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
