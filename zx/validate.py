"""Static checks on a graph. Findings are appended to graph.diagnostics."""
from __future__ import annotations

import re

from . import shopware as sw
from .xmlcodec import aslist

RISKS = {
    "code:eval": "evaluates code at runtime",
    "process:exec": "starts operating-system processes",
    "code:unserialize": "unserialises data (object injection risk)",
    "di:dynamic": "fetches services by name at runtime, so its dependencies cannot be listed completely",
    "http:globals": "reads PHP superglobals instead of the request object",
    "sql:raw": "runs SQL directly, bypassing the data abstraction layer",
}
_ENTITY_EVENT = re.compile(r"^([a-z0-9_]+)\.(written|deleted)$")


def validate(g):
    setup = g.first("app.setup")
    _shopware(g)

    if g.meta.get("origin") == "shopware-app":
        # An MCP URL that starts with "/" is answered by the shop itself, not by a backend.
        remote = [n for n in g.nodes.values() if n.tier == "remote" and n.kind != "app.setup"
                  and not (n.kind.startswith("app.mcp-") and str(n.config.get("url") or "").startswith("/"))]
        if remote and not (setup and setup.config.get("registrationUrl")):
            g.diag("warning", "REMOTE_WITHOUT_SETUP",
                   "%d capabilities call a backend, but the manifest has no <setup> registration."
                   % len(remote))
    if setup and setup.config.get("secret"):
        g.diag("warning", "SECRET_IN_MANIFEST",
               "The manifest contains an app secret. Shopware allows that for development only.",
               node=setup.id)

    for n in g.by_kind("app.custom-entity"):
        name = n.config.get("name", "")
        if not name.startswith(("custom_entity_", "ce_")):
            g.diag("error", "ENTITY_PREFIX",
                   "Custom entity '%s' must start with custom_entity_ or ce_." % name, node=n.id)

    scripts = set(n.config.get("file") for n in g.by_kind("app.script"))
    for n in g.by_kind("app.rule-condition"):
        script = n.config.get("script")
        if script and "rule-conditions/" + script not in scripts:
            g.diag("warning", "MISSING_SCRIPT",
                   "Rule condition '%s' refers to script '%s', which is not in the package."
                   % (n.config.get("identifier"), script), node=n.id)

    seen = {}
    for n in g.nodes.values():
        routes = n.config.get("routes")
        for r in routes if isinstance(routes, list) else []:
            for method in (r.get("methods") or ["ANY"]):
                key = (r.get("path"), method)
                if key in seen and seen[key] != n.id:
                    g.diag("error", "DUPLICATE_ROUTE", "The route %s %s is defined twice (%s and %s)."
                           % (method, r.get("path"), seen[key], n.id), node=n.id)
                seen[key] = n.id

    for prefix, label in (("dal:define:", "entity"),):
        seen = {}
        for n in g.nodes.values():
            for e in n.effects:
                if e.startswith(prefix):
                    if e in seen and seen[e] != n.id:
                        g.diag("error", "DUPLICATE_" + label.upper(),
                               "The %s '%s' is defined twice (%s and %s)."
                               % (label, e[len(prefix):], seen[e], n.id), node=n.id)
                    seen[e] = n.id

    for n in g.nodes.values():
        for e in n.effects:
            if e in RISKS:
                g.diag("warning", "RISK_" + e.replace(":", "_").upper(),
                       "%s %s." % (n.config.get("class") or n.id, RISKS[e]), node=n.id)
        for ev in n.config.get("events", []) if isinstance(n.config.get("events"), list) else []:
            if isinstance(ev, dict) and ev.get("via") in ("dynamic", "symbolic"):
                g.diag("info", "EVENT_UNRESOLVED",
                       "%s subscribes to an event whose name could not be read statically (%s)."
                       % (n.config.get("class") or n.id, ev.get("event")), node=n.id)

    for path, entry in g.files.items():
        if entry.get("blob") and entry["blob"] not in g.blobs:
            g.diag("error", "MISSING_BLOB", "The bytes of %s are not in the bundle." % path, file=path)


def _shopware(g):
    """The rules Shopware applies when it installs an app, and the names that
    exist in the Shopware version ZX was built against (zx/shopware)."""
    sym = sw.symbols()
    perms = g.first("app.permissions")
    held = sw.granted(perms.config if perms else {})
    own = set(n.config.get("name") for n in g.by_kind("app.custom-entity"))
    is_app = g.meta.get("origin") == "shopware-app"

    if is_app:
        for path in sw.unread(g.files):
            g.diag("warning", "FILE_NOT_READ",
                   "%s: %s has no such file format and does not read the file; what it declares is missing "
                   "in that shop." % (path, sw.version()), file=path)

    for n in g.by_kind("app.webhook"):
        event = n.config.get("event", "")
        need = sw.hookable(event)
        if need is None:
            entity = event.rsplit(".", 1)[0] if event.endswith((".written", ".deleted")) else None
            if entity and (entity in sym["entities"] or entity in own):
                g.diag("error", "NOT_HOOKABLE",
                       "Webhook '%s' listens to %s, but Shopware sends entity webhooks only for: %s."
                       % (n.config.get("name"), event, ", ".join(sym["hookableEntities"])), node=n.id)
            else:
                g.diag("warning", "UNKNOWN_EVENT",
                       "Webhook '%s' listens to %s, which is not an event of %s. Shopware refuses webhooks "
                       "for events it does not offer." % (n.config.get("name"), event, sw.version()), node=n.id)
            continue
        missing = [p for p in need if p not in held]
        if missing:
            g.diag("error", "WEBHOOK_PERMISSION",
                   "Webhook '%s' listens to %s but the app does not hold %s."
                   % (n.config.get("name"), event, ", ".join(missing)), node=n.id)

    for n in g.by_kind("app.mcp-tool"):
        need = aslist((n.config.get("required-privileges") or {}).get("privilege"))
        missing = [p for p in need if p not in held]
        if missing:
            g.diag("error", "MCP_PERMISSION",
                   "MCP tool '%s' requires %s, which is not declared in <permissions>."
                   % (n.config.get("name"), ", ".join(missing)), node=n.id)

    if perms:
        for op in ("read", "create", "update", "delete", "crud"):
            for entity in aslist(perms.config.get(op)):
                if entity not in sym["entities"] and entity not in own:
                    g.diag("warning", "UNKNOWN_ENTITY",
                           "<%s>%s</%s>: no entity of that name in %s or in this app. It exists only "
                           "where another extension defines it." % (op, entity, op, sw.version()), node=perms.id)

    if is_app:
        for n in g.by_kind("config.card"):
            for comp in aslist(n.config.get("component")):
                name = comp.get("component") if isinstance(comp, dict) else None
                if name and name not in sym["configComponents"]:
                    g.diag("error", "CONFIG_COMPONENT",
                           "The configuration uses the component '%s'. Apps may only use: %s."
                           % (name, ", ".join(sym["configComponents"])), node=n.id)
        meta = g.first("app.meta")
        if meta:
            label = meta.config.get("label") if isinstance(meta.config.get("label"), dict) else {}
            for key in ("description", "privacyPolicyExtensions"):
                value = meta.config.get(key)
                for lang in value if isinstance(value, dict) else []:
                    if lang != "default" and lang not in label:
                        g.diag("error", "MISSING_TRANSLATION",
                               "<%s> is given in %s but <label> is not." % (key, lang), node=meta.id)
        for n in g.by_kind("app.script"):
            hook = n.config.get("hook", "")
            if not sw.script_hook(hook):
                g.diag("warning", "UNKNOWN_SCRIPT_HOOK",
                       "Script %s is in '%s', which is not a script hook of %s. Shopware never runs it."
                       % (n.config.get("file"), hook, sw.version()), node=n.id)
        for n in g.by_kind("storefront.template"):
            if n.config.get("area") not in sym["appViewDirs"]:
                g.diag("info", "TEMPLATE_NOT_LOADED",
                       "%s is outside Resources/views/{%s}; Shopware does not load it from an app."
                       % (n.config.get("template"), ",".join(sym["appViewDirs"])), node=n.id)

    for n in g.by_kind("app.requirements"):
        for flag in aslist(n.config.get("requirements")):
            if flag not in sym["requirements"]:
                g.diag("warning", "UNKNOWN_REQUIREMENT",
                       "Requirement <%s/> is not known to %s and is ignored." % (flag, sw.version()), node=n.id)

    for n in g.by_kind("app.flow-trigger"):
        for aware in aslist(n.config.get("aware")):
            short = aware.split("\\")[-1]
            if short[:1].lower() + short[1:] not in sym["flowAware"]:
                g.diag("warning", "UNKNOWN_AWARE",
                       "Flow event '%s' is %s, which %s does not know."
                       % (n.config.get("name"), aware, sw.version()), node=n.id)

    fields = {}
    for n in g.by_kind("app.custom-entity"):
        names = set()
        for tag, items in (n.config.get("fields") or {}).items():
            if tag[:1] in "@#_":
                continue
            for item in aslist(items):
                if isinstance(item, dict) and item.get("@name"):
                    names.add(item["@name"])
        fields[n.config.get("name")] = names
    for n in g.by_kind("app.entity-admin-ui"):
        name = n.config.get("name")
        if name not in fields:
            g.diag("error", "ADMIN_UI_ENTITY",
                   "admin-ui.xml configures '%s', which is not an entity of entities.xml." % name, node=n.id)
            continue
        wrong = sorted(set(r for r in _refs(n.config) if r not in fields[name]))
        if wrong:
            g.diag("error", "ADMIN_UI_REFERENCE",
                   "admin-ui.xml of '%s' refers to fields the entity does not have: %s."
                   % (name, ", ".join(wrong)), node=n.id)

    for n in g.by_kind("storefront.template"):
        parent = n.config.get("extends") or ""
        if not parent.startswith("@Storefront/"):
            continue
        offered = sw.blocks_of(parent)
        if offered is None:
            g.diag("warning", "UNKNOWN_TEMPLATE",
                   "%s extends %s, which does not exist in %s. It renders only where another extension "
                   "provides that template." % (n.config.get("template"), parent, sw.version()), node=n.id)
            continue
        dead = [b for b in n.config.get("overrides") or [] if b not in offered]
        if dead:
            g.diag("warning", "UNKNOWN_TWIG_BLOCK",
                   "%s overrides blocks that %s does not have in %s, so they never render: %s."
                   % (n.config.get("template"), parent, sw.version(), ", ".join(dead)), node=n.id)


def _refs(value):
    """Every ref="..." below an admin-ui element."""
    out = []
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "@ref":
                out.append(v)
            else:
                out += _refs(v)
    elif isinstance(value, list):
        for v in value:
            out += _refs(v)
    return out
