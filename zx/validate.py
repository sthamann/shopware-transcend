"""Static checks on a graph. Findings are appended to graph.diagnostics."""
from __future__ import annotations

import json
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


def _version(text):
    parts = [int(x) for x in re.findall(r"\d+", text)[:4]]
    return tuple(parts + [0] * (4 - len(parts)))


def _one(term, have):
    """One Composer constraint without `||`: `~6.7.0`, `^6.6`, `>=6.5 <6.8`, `6.7.*`, `*`."""
    for part in term.replace(",", " ").split():
        m = re.match(r"^(>=|<=|>|<|==|=|!=|~|\^)?v?([\d.*x]+)(?:-[\w.]+)?(?:@\w+)?$", part)
        if part in ("*", "") or not m:
            continue
        op, raw = m.group(1) or "", m.group(2)
        if "*" in raw or "x" in raw:
            fixed = [x for x in raw.split(".") if x not in ("*", "x")]
            if list(have[:len(fixed)]) != [int(x) for x in fixed]:
                return False
            continue
        v, n = _version(raw), len(raw.split("."))
        if op == "~":
            upper = list(v[:max(n - 1, 1)])
            upper[-1] += 1
            if not (have >= v and have < tuple(upper + [0] * (4 - len(upper)))):
                return False
        elif op == "^":
            lead = next((i for i, x in enumerate(v) if x), 3)
            upper = list(v[:lead + 1])
            upper[-1] += 1
            if not (have >= v and have < tuple(upper + [0] * (4 - len(upper)))):
                return False
        elif not {">=": have >= v, "<=": have <= v, ">": have > v, "<": have < v, "!=": have != v}.get(op, have[:n] == v[:n]):
            return False
    return True


def allows(constraint, version):
    """Whether a Composer version constraint admits the version (6.7.17.0)."""
    have = _version(version)
    return any(_one(term.strip(), have) for term in str(constraint).split("||"))


def _requirement(g):
    """A plugin that its composer.json keeps from the Shopware version it is checked against: Shopware
    refuses to install it there, as a plugin, whatever ZX makes of it."""
    meta = g.first("plugin.meta")
    need = ((meta.config.get("require") or {}) if meta else {}).get("shopware/core")
    version = (sw.symbols().get("source") or {}).get("version") or ""
    if isinstance(need, str) and re.match(r"^\d", version) and not allows(need, version):
        g.diag("warning", "SHOPWARE_VERSION_EXCLUDED",
               "composer.json requires shopware/core %s, which excludes %s: as a plugin it does not install "
               "there. The app has no such check; test it on that version." % (need, version), node=meta.id)


def validate(g):
    setup = g.first("app.setup")
    _shopware(g)
    _requirement(g)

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
    own = set(n.config.get("name") for n in g.by_kind("app.custom-entity"))
    # a many-to-many field gets a mapping entity of its own, <entity>_<field> (custom_entity_basket_customers)
    for n in g.by_kind("app.custom-entity"):
        fields = n.config.get("fields") if isinstance(n.config.get("fields"), dict) else {}
        for item in aslist(fields.get("many-to-many")):
            if isinstance(item, dict) and item.get("@name") and n.config.get("name"):
                own.add("%s_%s" % (n.config["name"], item["@name"]))
    # Shopware gives an app all four privileges on the custom entities it defines; only what belongs to
    # the shop or to others has to be asked for. (Seen in the role a 6.7 shop creates for the app.)
    held = list(sw.granted(perms.config if perms else {})) + [
        "%s:%s" % (entity, op) for entity in sorted(e for e in own if e)
        for op in ("read", "create", "update", "delete")]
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
        _custom_entities(g, sym, own)
        _scripts(g, held, own)
        _seo_urls(g)
        _theme(g, sym)
        for n in g.by_kind("app.shipping-method"):
            g.diag("info", "SHIPPING_WITHOUT_PRICE",
                   "Shipping method '%s' has no price: a manifest cannot declare one. Shopware blocks the method "
                   "in checkout ('no shipping costs found') until the merchant adds a price."
                   % n.config.get("identifier"), node=n.id)
        for n in g.by_kind("storefront.template"):
            # Outside of every condition the template fails wherever the other extension is missing; under one
            # it may have asked first, so that is a warning.
            guarded = set(n.config.get("guarded") or [])
            foreign = sorted(name for name in (n.config.get("constants") or {})
                             if not name.startswith(("Shopware\\", "Symfony\\", "Twig\\", "Doctrine\\")))
            for level, names in (("error", [x for x in foreign if x not in guarded]),
                                 ("warning", [x for x in foreign if x in guarded])):
                if names:
                    g.diag(level, "TEMPLATE_PHP_CONSTANT",
                           "%s reads PHP constants of classes an app does not have: %s. %s"
                           % (n.config.get("template"), ", ".join(names),
                              "Shopware answers every page that contains the template with HTTP 500 ('Constant ... "
                              "is undefined')." if level == "error" else
                              "They stand under a condition; where that holds and the extension they belong to is "
                              "not installed, the page fails with HTTP 500 ('Constant ... is undefined')."), node=n.id)
        known = set(sym.get("routes") or [])
        for n in g.by_kind("storefront.template"):
            guarded = set(n.config.get("guarded") or [])
            foreign = [r for r in n.config.get("links") or [] if known and r not in known]
            for level, names in (("error", [r for r in foreign if r not in guarded]),
                                 ("warning", [r for r in foreign if r in guarded])):
                if names:
                    g.diag(level, "TEMPLATE_UNKNOWN_ROUTE",
                           "%s builds a URL for %s, which Shopware %s does not have and an app cannot add. %s An app's "
                           "own endpoints are scripts: path('frontend.script_endpoint', {hook: ...})."
                           % (n.config.get("template"), ", ".join(names), sw.version(),
                              "Shopware answers the page with HTTP 500 ('Unable to generate a URL for the named "
                              "route')." if level == "error" else
                              "The link stands under a condition; where that holds and no other extension adds the "
                              "route, the page fails with HTTP 500 ('Unable to generate a URL for the named route')."),
                           node=n.id)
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


_ASSOCIATIONS = ("many-to-one", "one-to-one", "one-to-many", "many-to-many")
_SQL_NAME = re.compile(r"^[a-zA-Z0-9_$\x7f-\xff]+$")


def _custom_entities(g, sym, own):
    """What Shopware checks when it installs custom entities, and what it does not check but dies of."""
    leads, order = {}, []
    for n in g.by_kind("app.custom-entity"):
        name, fields = n.config.get("name") or "", n.config.get("fields")
        fields = fields if isinstance(fields, dict) else {}
        order.append((name, n))
        names = dict((item["@name"], tag) for tag, items in fields.items() if tag[:1] not in "@#_"
                     for item in aslist(items) if isinstance(item, dict) and item.get("@name"))
        bad = [x for x in [name] + sorted(names) if not _SQL_NAME.match(x)]
        if bad:
            g.diag("error", "CUSTOM_ENTITY_NAME",
                   "Entity '%s' uses names that are not SQL identifiers: %s. Shopware refuses the installation."
                   % (name, ", ".join(bad)), node=n.id)
        if str(n.config.get("custom-fields-aware")) == "true":
            label = n.config.get("label-property")
            if names.get(label) != "string":
                g.diag("error", "CUSTOM_ENTITY_LABEL",
                       "Entity '%s' is custom-fields-aware, so label-property has to name one of its string fields; "
                       "it is %s. Shopware refuses the installation."
                       % (name, "'%s'" % label if label else "missing"), node=n.id)
        for tag in _ASSOCIATIONS:
            for item in aslist(fields.get(tag)):
                if not isinstance(item, dict):
                    continue
                ref, field = item.get("@reference") or "", item.get("@name")
                custom = ref.startswith(("custom_entity_", "ce_"))
                if ref in own:
                    leads.setdefault(name, []).append(ref)
                elif ref not in sym["entities"]:
                    g.diag("warning" if custom else "error", "CUSTOM_ENTITY_REFERENCE",
                           "Field '%s' of '%s' refers to %s, which is not an entity of %s or of this app. Shopware "
                           "refuses the installation ('Association reference table \"%s\" not found') and, until "
                           "the leftover is removed, the installation of every other app as well."
                           % (field, name, ref, sw.version(), ref), node=n.id)
                if tag == "one-to-many" and not custom and (item.get("@on-delete") == "cascade"
                                                            or str(item.get("@reverse-required")) == "true"):
                    g.diag("error", "CUSTOM_ENTITY_CASCADE",
                           "Field '%s' of '%s' is a one-to-many to %s with on-delete=\"cascade\" or reverse-required. "
                           "Shopware allows neither towards its own tables and refuses the installation."
                           % (field, name, ref), node=n.id)

    def path(start, goal, seen):
        for nxt in leads.get(start, ()):
            if nxt == goal:
                return [start, nxt]
            if nxt not in seen:
                seen.add(nxt)
                rest = path(nxt, goal, seen)
                if rest:
                    return [start] + rest
        return None

    reported = set()
    for name, n in order:
        circle = path(name, name, set())
        if circle and not reported & set(circle):
            reported |= set(circle)
            g.diag("error", "CUSTOM_ENTITY_CYCLE",
                   "Custom entities refer to each other in a circle: %s. Shopware adds the reverse side of every "
                   "association itself, so one direction is enough. It accepts this app as valid and installs it; "
                   "from then on every request of the shop crashes (segmentation fault, HTTP 503)."
                   % " -> ".join(circle), node=n.id)


_STORE_CALL = re.compile(r"services\.store\.\w+\(\s*['\"]([A-Za-z0-9_]+)['\"]")
_REPOSITORY_CALL = re.compile(r"services\.repository\.\w+\(\s*['\"]([A-Za-z0-9_]+)['\"]")
_RESPONSE_BLOCK = re.compile(r"\{%-?\s*block\s+response\b")
_TWIG_ROOT = re.compile(r"\{\{-?\s*([A-Za-z_]\w*)")


def _bytes(g, path):
    """A package file as it was read, or None for a file ZX holds in typed form only."""
    blob = (g.files.get(path) or {}).get("blob")
    return g.blobs.get(blob) if blob else None


def _scripts(g, held, own):
    """What an app script may do. Each rule is what a Shopware 6.7 shop answered when a script broke it."""
    for n in g.by_kind("app.script"):
        name, hook = n.config.get("file"), n.config.get("hook", "")
        raw = _bytes(g, "Resources/scripts/%s" % name)
        if raw is None:
            continue
        text = raw.decode("utf-8", "replace")
        for entity in sorted(set(_STORE_CALL.findall(text))):
            if entity in own or entity.startswith(("custom_entity_", "ce_")):
                g.diag("error", "SCRIPT_STORE_CUSTOM_ENTITY",
                       "Script %s reads %s through services.store. Shopware offers custom entities only through "
                       "services.repository; the script fails with 'Definition for entity \"%s\" does not exist'."
                       % (name, entity, entity), node=n.id)
        for entity in sorted(set(_REPOSITORY_CALL.findall(text))):
            if "%s:read" % entity not in held:
                g.diag("error", "SCRIPT_PERMISSION",
                       "Script %s reads %s through services.repository, but the app does not hold %s:read. "
                       "Shopware answers with 403 'Missing privilege'." % (name, entity, entity), node=n.id)
        if hook.startswith("store-api-") and not _RESPONSE_BLOCK.search(text):
            g.diag("error", "SCRIPT_WITHOUT_RESPONSE",
                   "Script %s is a Store API endpoint but has no {%% block response %%}. Shopware answers every "
                   "call with 'Required function \"response\" missing in script'." % name, node=n.id)


def _camel(name):
    parts = [p for p in re.split(r"[_\-\s]+", name or "") if p]
    return "".join(p if i == 0 else p[:1].upper() + p[1:] for i, p in enumerate(parts))


def _seo_urls(g):
    hooks = set(n.config.get("hook") for n in g.by_kind("app.script"))
    for n in g.by_kind("app.storefront"):
        entity_urls = [u for u in aslist(n.config.get("entity-seo-url")) if isinstance(u, dict)]
        for url in [u for u in aslist(n.config.get("seo-url")) if isinstance(u, dict)] + entity_urls:
            hook = "storefront-%s" % (url.get("hook") or url.get("name"))
            if hook not in hooks:
                g.diag("warning", "SEO_URL_WITHOUT_SCRIPT",
                       "SEO URL '%s' leads to the script hook %s, but the app has no script in Resources/scripts/%s/. "
                       "The URL answers with an empty page (HTTP 204)." % (url.get("name"), hook, hook), node=n.id)
        for url in entity_urls:
            variable = _camel(url.get("entity"))
            wrong = sorted(set(r for r in _TWIG_ROOT.findall(str(url.get("default-template") or "")) if r != variable))
            if wrong:
                g.diag("error", "SEO_URL_VARIABLE",
                       "The SEO URL template of '%s' uses %s. Shopware gives the template one variable, the entity "
                       "as '%s' (its name in camel case); with any other the path is not generated."
                       % (url.get("name"), ", ".join(wrong), variable), node=n.id)


def _theme(g, sym):
    """An app with a theme.json is a theme, and Shopware treats it as one."""
    raw = _bytes(g, "Resources/theme.json")
    node = g.first("theme.config")
    if raw is None or node is None:
        return
    try:
        theme = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        g.diag("error", "THEME_JSON", "Resources/theme.json is not JSON; Shopware cannot read the theme.", node=node.id)
        return
    if not isinstance(theme, dict):
        return
    g.diag("info", "THEME_APP",
           "The app has a theme.json, so Shopware treats it as a theme: its styles, scripts, storefront snippets "
           "and template overrides apply only in sales channels the merchant assigns this theme to.", node=node.id)
    missing = []
    for key in ("style", "script"):
        for entry in aslist(theme.get(key)):
            path = entry if isinstance(entry, str) else (list(entry)[0] if isinstance(entry, dict) and entry else "")
            if path and not path.startswith("@") and "Resources/" + path not in g.files:
                missing.append(path)
    if missing:
        g.diag("error", "THEME_FILE_MISSING",
               "theme.json lists files the package does not contain: %s. Shopware cannot compile the theme "
               "('Unable to resolve file')." % ", ".join(missing), node=node.id)
    if sym.get("themeSnippets"):
        fields = ((theme.get("config") or {}) if isinstance(theme.get("config"), dict) else {})
        old = sorted(name for group in ("fields", "blocks", "sections", "tabs")
                     for name, item in (fields.get(group) or {}).items()
                     if isinstance(item, dict) and ("label" in item or "helpText" in item))
        if old:
            g.diag("info", "THEME_LABELS_DEPRECATED",
                   "theme.json still carries label or helpText for: %s. %s converts them on every install and "
                   "logs a warning; they belong in Resources/app/administration/snippet/<locale>.json under "
                   "sw-theme.<theme name>." % (", ".join(old), sw.version()), node=node.id)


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
