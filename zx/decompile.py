"""Decompiler: Shopware app or plugin package -> ZX graph.

Total by construction. Files are claimed in order of how well they are
understood; whatever is left at the end becomes inert or residual nodes that
carry the bytes. A scanner or lifter that fails on a file only lowers that
file's fidelity, it never aborts the decompilation.
"""
from __future__ import annotations

import json
import re

from . import liftxml, phpscan, schemas
from . import shopware as sw
from .ir import Graph, sha, tree_digest
from .phpscan import Arr, const_name
from .validate import validate
from .xmlcodec import XmlUnsupported, aslist


def json_bytes(obj):
    return (json.dumps(obj, indent=4, ensure_ascii=False) + "\n").encode("utf-8")


def detect(files):
    if "manifest.xml" in files:
        return "shopware-app"
    if "composer.json" in files:
        try:
            comp = json.loads(files["composer.json"].decode("utf-8"))
        except ValueError:
            comp = None
        if isinstance(comp, dict) and (comp.get("type") in ("shopware-platform-plugin", "shopware-bundle")
                                       or "shopware-plugin-class" in (comp.get("extra") or {})):
            return "shopware-plugin"
    return "unknown"


class Ctx(object):
    def __init__(self, graph, files):
        self.g = graph
        self.files = files
        self.left = set(files)
        self.di = {}      # class -> service definition read from PHP or YAML configuration
        self.own_entities = set()
        self.constants = {}     # "Fq\\Class::NAME" -> string value, read from the extension's PHP

    def claim(self, path, node, mode):
        if path not in self.left:
            return False
        self.left.discard(path)
        self.g.files[path] = {"blob": self.g.put_blob(self.files[path]), "mode": mode, "node": node.id}
        if path not in node.files:
            node.files.append(path)
        return True

    def lift_xml(self, path, schema, make_node=None):
        if path not in self.left:
            return False
        try:
            entry = liftxml.lift(self.g, path, self.files[path], schema, make_node)
        except XmlUnsupported as e:
            self.g.diag("warning", "LIFT_FALLBACK",
                        "%s was not lifted (%s). Its bytes are carried unchanged." % (path, e), file=path)
            return False
        entry["blob"] = self.g.put_blob(self.files[path])
        self.g.files[path] = entry
        self.left.discard(path)
        return True

    def under(self, prefix):
        return sorted(p for p in self.left if p.startswith(prefix))

    def text(self, path):
        return self.files[path].decode("utf-8", "replace")


def decompile(files, name="", archive_root=""):
    kind = detect(files)
    g = Graph(name, kind)
    from . import port as _port
    origin = _port.origin(files)
    if origin:
        g.meta["from"] = origin
    g.meta["sourceDigest"] = tree_digest(files)
    g.meta["archiveRoot"] = archive_root
    ctx = Ctx(g, files)
    if kind == "shopware-app":
        _lift_app(ctx)
    elif kind == "shopware-plugin":
        _lift_plugin(ctx)
    else:
        g.diag("warning", "UNKNOWN_PACKAGE",
               "No manifest.xml and no Shopware composer.json found. Files are classified generically.")
    _lift_rest(ctx)
    validate(g)
    return g


# == apps ===================================================================
def _lift_app(ctx):
    g, res = ctx.g, "Resources/"
    ctx.lift_xml("manifest.xml", schemas.MANIFEST)
    meta = g.first("app.meta")
    if meta:
        g.meta["name"] = meta.config.get("name") or g.meta["name"]
        g.meta["version"] = meta.config.get("version", "")
        icon = meta.config.get("icon")
        if icon:
            ctx.claim(icon, meta, "described")
    ctx.lift_xml(res + "config/custom-fields.xml", schemas.CUSTOM_FIELDS)
    ctx.lift_xml(res + "entities.xml", schemas.ENTITIES)
    ctx.lift_xml(res + "config/admin-ui.xml", schemas.ADMIN_UI)
    ctx.lift_xml(res + "flow.xml", schemas.FLOW)
    ctx.lift_xml(res + "flow-action.xml", schemas.FLOW_LEGACY)
    ctx.lift_xml(res + "cms.xml", schemas.CMS)
    ctx.lift_xml(res + "mcp.xml", schemas.MCP)
    # Each CMS block ships a preview and a stylesheet for the administration.
    for node in g.by_kind("app.cms-block"):
        for path in ctx.under("%scms/blocks/%s/" % (res, node.config.get("name"))):
            ctx.claim(path, node, "described")
    if "manifest.local.xml" in ctx.left:
        local = g.add("app.local-manifest", "inert", "manifest.local.xml", {"file": "manifest.local.xml"})
        local.notes.append("Development override of manifest.xml. Shopware prefers it when it is present.")
        ctx.claim("manifest.local.xml", local, "carried")
    _lift_resources(ctx, res)
    for node in list(g.nodes.values()):
        _describe_app_node(node)


def _host(url):
    m = re.match(r"https?://([^/:?#]+)", url or "")
    return m.group(1) if m else ""


def _describe_app_node(n):
    c, k = n.config, n.kind
    urls = []
    if k == "app.webhook":
        n.effect("event:subscribe:" + c.get("event", "?"))
        urls.append(c.get("url"))
    elif k == "app.permissions":
        for op, eff in (("read", "read"), ("create", "write"), ("update", "write"), ("delete", "delete")):
            for entity in aslist(c.get(op)):
                n.effect("dal:%s:%s" % (eff, entity))
        for entity in aslist(c.get("crud")):
            n.effect("dal:read:" + entity, "dal:write:" + entity, "dal:delete:" + entity)
        for priv in aslist(c.get("permission")):
            n.effect("acl:grant:" + priv)
    elif k == "app.custom-entity":
        n.effect("dal:define:" + c.get("name", "?"))
    elif k == "app.custom-field-set":
        n.effect("customfield:set:" + c.get("name", "?"))
        related = c.get("related-entities")
        if isinstance(related, dict):
            for entity in related:
                if entity[:1] not in "@#_":
                    n.effect("dal:extend:" + entity)
    elif k == "app.action-button":
        n.effect("admin:action:%s.%s.%s" % (c.get("entity"), c.get("view"), c.get("action")))
        urls.append(c.get("url"))
    elif k == "app.admin-module":
        n.effect("admin:module:" + c.get("name", "?"))
        urls.append(c.get("source"))
    elif k in ("app.main-module", "app.base-app-url"):
        urls += [c.get("source"), c.get("url")]
    elif k == "app.setup":
        urls.append(c.get("registrationUrl"))
    elif k == "app.payment-method":
        n.effect("checkout:payment:" + c.get("identifier", "?"))
        urls += [v for key, v in c.items() if key.endswith("-url")]
    elif k == "app.tax-provider":
        n.effect("checkout:tax:" + c.get("identifier", "?"))
        urls.append(c.get("process-url"))
    elif k == "app.shipping-method":
        n.effect("checkout:shipping:" + c.get("identifier", "?"))
    elif k == "app.gateways":
        n.effect("checkout:gateway")
        urls += [v for v in c.values() if isinstance(v, str)]
    elif k == "app.flow-action":
        meta = c.get("meta") or {}
        n.effect("flow:action:" + meta.get("name", "?"))
        urls.append(meta.get("url"))
    elif k == "app.flow-trigger":
        n.effect("flow:trigger:" + c.get("name", "?"))
    elif k == "app.cms-block":
        n.effect("cms:block:" + c.get("name", "?"))
    elif k == "app.rule-condition":
        n.effect("rule:condition:" + c.get("identifier", "?"))
    elif k == "app.cookie":
        n.effect("storefront:cookie:" + c.get("cookie", "?"))
    elif k == "app.storefront":
        for seo in aslist(c.get("seo-url")) + aslist(c.get("entity-seo-url")):
            n.effect("storefront:seo-url:" + seo.get("name", "?"))
            if seo.get("entity"):
                n.effect("dal:read:" + seo["entity"])
    elif k == "app.document-type":
        n.effect("document:type:" + c.get("identifier", "?"))
    elif k == "app.requirements":
        for flag in aslist(c.get("requirements")):
            n.effect("shop:require:" + flag)
    elif k == "app.entity-admin-ui":
        n.effect("admin:entity-ui:" + c.get("name", "?"))
    elif k in ("app.mcp-tool", "app.mcp-prompt", "app.mcp-resource"):
        n.effect("mcp:%s:%s" % (k.rsplit("-", 1)[1], c.get("name", "?")))
        for priv in aslist((c.get("required-privileges") or {}).get("privilege")):
            n.effect("acl:require:" + priv)
        urls.append(c.get("url"))
    for url in urls:
        if isinstance(url, str) and _host(url):
            n.effect("net:out:" + _host(url))


# == resources shared by apps and plugins ====================================
_TWIG_EXTENDS = re.compile(r"\{%-?\s*(?:sw_extends|extends)\s+(?:\{\s*template:\s*)?['\"]([^'\"]+)['\"]")
_TWIG_BLOCK = re.compile(r"\{%-?\s*block\s+([A-Za-z0-9_]+)")
_IS_DEFINED = re.compile(r"\s*is\s+(?:not\s+)?defined\b")
_TWIG_CONSTANT = re.compile(r"""constant\(\s*(['"])((?:\\.|[^'"\\])+?::[A-Za-z_][A-Za-z0-9_]*)\1\s*\)""")


def _constant_name(written):
    """'Swag\\\\PayPal\\\\X::Y' as it stands in a template -> Swag\\PayPal\\X::Y"""
    return written.replace("\\\\", "\\").lstrip("\\")


def twig_constants(text):
    """The PHP class constants a template reads with constant('Class::NAME'), in order of first use.
    `constant('Class::NAME') is defined` asks whether there is one and reads nothing."""
    out = []
    for m in _TWIG_CONSTANT.finditer(text):
        name = _constant_name(m.group(2))
        if name not in out and not _IS_DEFINED.match(text, m.end()):
            out.append(name)
    return out




def constant_values(index):
    """{"Fq\\Class::NAME": value} of the classes in `index` (fqcn -> (path, class, file)), for the values that
    can be known without running PHP: a literal, another constant (`self::A`, one of a parent or of an
    interface), and strings joined with a dot. An enum's case counts with its value."""
    out, busy = {}, set()

    def owner(fq, name, seen=()):
        """The class that declares the constant: the class itself, a parent, an interface."""
        if fq in seen or fq not in index:
            return None
        cls = index[fq][1]
        if name in cls.consts:
            return fq
        for up in list(cls.extends) + list(cls.implements):
            found = owner(index[fq][2].resolve(up) if up not in index else up, name, seen + (fq,))
            if found:
                return found
        return None

    def ref(fq, text):
        """'self::A' or 'Other::A', as written in class fq -> value."""
        head, _, name = text.partition("::")
        if not name:
            return None
        target = fq if head.lower() in ("self", "static") else index[fq][2].resolve(head)
        if head.lower() == "parent":
            target = next((index[fq][2].resolve(u) if u not in index else u for u in index[fq][1].extends), None)
        if target and name == "class":
            return target.lstrip("\\")              # `X::class`: the class's name, as Symfony names its event
        at = owner(target, name) if target else None
        if at:
            return value(at, name)
        # one of Shopware's own (`ProductEvents::PRODUCT_WRITTEN_EVENT`), where its value is known
        known = (sw.symbols().get("eventConstants") or {}).get("%s::%s" % (target, name)) if target else None
        return known if isinstance(known, str) else None

    def joined(fq, toks):
        """'a' . self::B . 'c' -> the string, where every part is a string, a whole number or a constant."""
        parts, i, n = [], 0, len(toks)
        while i < n:
            t, v = toks[i]
            if t == "str":
                got, i = v, i + 1
            elif t == "num" and re.fullmatch(r"\d+", v):
                got, i = v, i + 1
            elif t == "id" and i + 2 < n and toks[i + 1] == ("op", "::") and toks[i + 2][0] == "id":
                got, i = ref(fq, v + "::" + toks[i + 2][1]), i + 3
            else:
                return None
            if isinstance(got, bool) or not isinstance(got, (str, int)):
                return None
            parts.append(str(got))
            if i < n:
                if toks[i] != ("op", "."):
                    return None
                i += 1
        return "".join(parts) if len(parts) > 1 else None

    def value(fq, name):
        key = fq + "::" + name
        if key in out or key in busy:
            return out.get(key)
        busy.add(key)
        raw, got = index[fq][1].consts[name], None
        if isinstance(raw, (str, int, float, bool)):
            got = raw
        elif isinstance(raw, dict) and raw.get("$const") and "$expr" not in raw:
            got = ref(fq, raw["$const"])
        elif isinstance(raw, dict) and ("$concat" in raw or isinstance(raw.get("$expr"), str)):
            got = joined(fq, index[fq][1].const_tokens.get(name) or [])
        busy.discard(key)
        if got is not None:
            out[key] = got
        return got

    for fq in index:
        for name in index[fq][1].consts:
            try:
                value(fq, name)
            except (KeyError, RecursionError):
                pass
    # a constant read through a class that inherits it: 'Child::NAME' where the parent declares NAME
    for fq in index:
        seen, todo = set(), list(index[fq][1].extends) + list(index[fq][1].implements)
        while todo:
            up = todo.pop()
            up = up if up in index else index[fq][2].resolve(up)
            if up in seen or up not in index:
                continue
            seen.add(up)
            for name in index[up][1].consts:
                if up + "::" + name in out:
                    out.setdefault(fq + "::" + name, out[up + "::" + name])
            todo += list(index[up][1].extends) + list(index[up][1].implements)
    return out


def inline_constants(text, values):
    """Replace constant('Class::NAME') by the value where `values` has one. -> (text, how many replaced)"""
    count = [0]

    def put(m):
        value = values.get(_constant_name(m.group(2)))
        if isinstance(value, bool):
            value = "true" if value else "false"
        elif isinstance(value, (int, float)):
            value = repr(value)
        elif isinstance(value, str):
            value = "'%s'" % value.replace("\\", "\\\\").replace("'", "\\'")
        else:
            return m.group(0)
        count[0] += 1
        return value
    return _TWIG_CONSTANT.sub(put, text), count[0]


_TWIG_OPEN = re.compile(r"\{[{%#]")
_TWIG_ROUTE = re.compile(r"""\b(path|url|seoUrl)\(\s*(['"])([A-Za-z0-9_.\-]+)\2""")
SCRIPT_ROUTE = "frontend.script_endpoint"       # /storefront/script/{hook}: the one route an app can add to


def _twig_spans(text):
    """(start, end) of every {{ ... }} and {% ... %} of a template. Comments and the text between are left out:
    url('logo.png') in a style attribute is CSS, not a route."""
    out, i, n = [], 0, len(text)
    while True:
        m = _TWIG_OPEN.search(text, i)
        if not m:
            return out
        if m.group(0) == "{#":
            j = text.find("#}", m.end())
            i = n if j < 0 else j + 2
            continue
        close = "}}" if m.group(0) == "{{" else "%}"
        j, depth, quote = m.end(), 0, None
        while j < n:
            ch = text[j]
            if quote:
                if ch == "\\":
                    j += 1
                elif ch == quote:
                    quote = None
            elif ch in "'\"":
                quote = ch
            elif ch in "([{":
                depth += 1
            elif ch in ")]}" and depth:
                depth -= 1
            elif text.startswith(close, j):
                break
            j += 1
        out.append((m.start(), min(j + 2, n)))
        i = j + 2


_TWIG_TAG = re.compile(r"\{%-?\s*(\w+)")


def twig_unguarded(text):
    """The constants and routes a template uses outside of every {% if %}: nothing stands between them and the
    page. Inside a condition the template may be asking first whether the other extension is there
    ({% if b2bSuite %}), and `constant('X') is defined` is Twig's own way of asking."""
    out, depth = set(), 0
    for start, end in _twig_spans(text):
        tag = _TWIG_TAG.match(text, start)
        word = tag.group(1) if tag else ""
        if word == "endif":
            depth = max(0, depth - 1)
        if depth == 0:
            for m in _TWIG_CONSTANT.finditer(text, start, end):
                if not _IS_DEFINED.match(text, m.end()):
                    out.add(_constant_name(m.group(2)))
            out.update(m.group(3) for m in _TWIG_ROUTE.finditer(text, start, end))
        if word == "if":
            depth += 1
    return out


def _arguments(text, at):
    """The arguments of the call whose "(" stands at `at`. -> ([argument, ...], index behind ")") or None"""
    args, depth, quote, start, i = [], 0, None, at + 1, at + 1
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                args.append(text[start:i].strip())
                return (args, i + 1) if ch == ")" else None
            depth -= 1
        elif ch == "," and depth == 0:
            args.append(text[start:i].strip())
            start = i + 1
        i += 1
    return None


def twig_routes(text):
    """The routes a template builds a URL for - path('name'), url('name'), seoUrl('name') - in order of first use."""
    out = []
    for start, end in _twig_spans(text):
        for m in _TWIG_ROUTE.finditer(text, start, end):
            if m.group(3) not in out:
                out.append(m.group(3))
    return out


def script_hook(route):
    """frontend.frosh.share-basket.save -> frosh-share-basket-save: the script endpoint that stands in for a route."""
    name = route[len("frontend."):] if route.startswith("frontend.") else route
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def reroute(text, hooks):
    """Point path('name', params) at the script endpoint `hooks` names for the route. -> (text, how many)

    path('a.b', {id: x})  ->  path('frontend.script_endpoint', ({id: x})|merge({'hook': 'a-b'}))
    The parameters stay: what was part of the route's path arrives in the script as query parameters."""
    out, last, count = [], 0, 0
    for start, end in _twig_spans(text):
        for m in _TWIG_ROUTE.finditer(text, start, end):
            hook = hooks.get(m.group(3))
            found = _arguments(text[:end], text.index("(", m.start())) if hook and m.start() >= last else None
            if not found:
                continue
            args, behind = found
            params = "{'hook': '%s'}" % hook
            if len(args) > 1 and args[1]:
                params = "(%s)|merge(%s)" % (args[1], params)
            out.append(text[last:m.start()])
            out.append("%s(%s)" % (m.group(1), ", ".join(["'%s'" % SCRIPT_ROUTE, params] + args[2:])))
            last = behind
            count += 1
    out.append(text[last:])
    return "".join(out), count


_TWIG_NEST = re.compile(r"\{%-?\s*(block\s+([A-Za-z0-9_]+)([^%]*)|endblock)")


def top_blocks(text):
    """Blocks at the top level of a template. In a template that extends
    another, only these replace something; blocks nested inside are new."""
    out, depth = [], 0
    for m in _TWIG_NEST.finditer(text):
        if m.group(2):
            if depth == 0 and m.group(2) not in out:
                out.append(m.group(2))
            if not m.group(3).strip(" -"):      # {% block x 'short form' %} has no endblock
                depth += 1
        else:
            depth = max(0, depth - 1)
    return out
_SCRIPT_READ = re.compile(r"services\.(?:repository|store)\.(?:search|ids|aggregate)\(\s*['\"]([a-z0-9_]+)['\"]")
_SCRIPT_WRITE = re.compile(r"['\"]?entity['\"]?\s*:\s*['\"]([a-z0-9_]+)['\"]")
_SCRIPT_SERVICE = re.compile(r"\bservices\.([a-zA-Z]+)")
_JS = [
    (re.compile(r"Module\.register\(\s*['\"]([\w-]+)['\"]"), "admin:module:"),
    (re.compile(r"Component\.override\(\s*['\"]([\w-]+)['\"]"), "admin:override:"),
    (re.compile(r"Component\.extend\(\s*['\"][\w-]+['\"]\s*,\s*['\"]([\w-]+)['\"]"), "admin:extend:"),
    (re.compile(r"Component\.register\(\s*['\"]([\w-]+)['\"]"), "admin:register:"),
    (re.compile(r"registerCmsElement\(\s*\{[^}]*?name:\s*['\"]([\w-]+)['\"]", re.S), "cms:element:"),
    (re.compile(r"registerCmsBlock\(\s*\{[^}]*?name:\s*['\"]([\w-]+)['\"]", re.S), "cms:block:"),
    (re.compile(r"PluginManager\.register\(\s*['\"]([\w-]+)['\"]"), "storefront:plugin:"),
    (re.compile(r"PluginManager\.override\(\s*['\"]([\w-]+)['\"]"), "storefront:override:"),
    (re.compile(r"\bparent:\s*['\"](sw-[\w-]+)['\"]"), "admin:nav-parent:"),
]
_SDK = re.compile(r"@shopware-ag/(meteor-admin-sdk|admin-extension-sdk)")
_JS_SOURCE = (".js", ".ts", ".vue", ".mjs", ".jsx", ".tsx")


def _lift_resources(ctx, res):
    g = ctx.g
    ctx.lift_xml(res + "config/config.xml", schemas.CONFIG)

    for path in ctx.under(res + "scripts/"):
        rel = path[len(res + "scripts/"):]
        hook = rel.split("/")[0] if "/" in rel else "(root)"
        node = g.add("app.script", "sandbox", rel, {"hook": hook, "file": rel})
        text = ctx.text(path)
        if hook != "include":
            node.effect("script:hook:" + hook)
        for entity in _SCRIPT_READ.findall(text):
            node.effect("dal:read:" + entity)
        if "services.writer" in text:
            for entity in _SCRIPT_WRITE.findall(text):
                node.effect("dal:write:" + entity)
        node.config["services"] = sorted(set(_SCRIPT_SERVICE.findall(text)))
        ctx.claim(path, node, "described")

    assets = []
    for path in ctx.under(res + "views/"):
        rel = path[len(res + "views/"):]
        if not path.endswith(".twig"):
            if rel.startswith("components/"):
                assets.append(path)
            continue
        text = ctx.text(path)
        ext = _TWIG_EXTENDS.search(text)
        blocks = _TWIG_BLOCK.findall(text)
        node = g.add("storefront.template", "sandbox", rel, {"template": rel, "blocks": blocks})
        node.config["area"] = rel.split("/")[0] if "/" in rel else ""
        used = twig_constants(text)
        if used:
            # PHP constants read by the template; the value where the extension's own code defines it.
            node.config["constants"] = dict((name, ctx.constants.get(name)) for name in used)
        linked = twig_routes(text)
        if linked:
            node.config["links"] = linked
        guarded = sorted(set(used + linked) - twig_unguarded(text))
        if guarded:
            node.config["guarded"] = guarded        # used only under a condition
        if ext:
            node.config["extends"] = ext.group(1)
            node.config["overrides"] = top_blocks(text)
            node.effect("twig:extend:" + ext.group(1))
            for b in blocks:
                node.effect("twig:block:%s#%s" % (ext.group(1), b))
        else:
            node.effect("twig:define:" + rel)
        ctx.claim(path, node, "described")
    if assets:
        # Scripts and styles that sit next to Twig components; Shopware builds them with the storefront.
        node = g.add("storefront.component-assets", "sandbox", "components",
                     {"root": res + "views/components/", "files": len(assets)})
        for path in assets:
            ctx.claim(path, node, "described")

    for path in ctx.under(res + "snippet/"):
        if not path.endswith(".json"):
            continue
        rel = path[len(res + "snippet/"):]
        cfg = {"file": rel}
        m = re.search(r"([a-z]{2}-[A-Z]{2})", rel)
        if m:
            cfg["locale"] = m.group(1)
        try:
            cfg["keys"] = _count_leaves(json.loads(ctx.text(path)))
        except ValueError:
            cfg["keys"] = None
        ctx.claim(path, g.add("i18n.snippets", "declarative", rel, cfg), "described")

    # what the Administration shows for the app: Shopware imports these on install (no build step, no code)
    for path in ctx.under(res + "app/administration/snippet/"):
        if not path.endswith(".json"):
            continue
        rel = path[len(res + "app/"):]
        cfg = {"file": rel, "scope": "administration"}
        m = re.search(r"([a-z]{2}-[A-Z]{2})", rel)
        if m:
            cfg["locale"] = m.group(1)
        try:
            cfg["keys"] = _count_leaves(json.loads(ctx.text(path)))
        except ValueError:
            cfg["keys"] = None
        ctx.claim(path, g.add("i18n.snippets", "declarative", rel, cfg), "described")

    if res + "theme.json" in ctx.left:
        cfg = {}
        try:
            theme = json.loads(ctx.text(res + "theme.json"))
            cfg = {"name": theme.get("name"), "views": theme.get("views"),
                   "configFields": len(((theme.get("config") or {}).get("fields") or {}))}
        except (ValueError, AttributeError):
            pass
        ctx.claim(res + "theme.json", g.add("theme.config", "declarative", "theme", cfg), "described")

    for sub, kind, tier in (("app/storefront/", "storefront.bundle", "sandbox"),
                            ("app/administration/", "admin.bundle", "native")):
        paths = ctx.under(res + sub)
        if not paths:
            continue
        node = g.add(kind, tier, sub.strip("/").split("/")[-1], {"root": res + sub, "files": len(paths)})
        sdk = False
        for path in paths:
            if path.endswith(_JS_SOURCE) and "/node_modules/" not in path and len(ctx.files[path]) < 400000:
                text = ctx.text(path)
                sdk = sdk or bool(_SDK.search(text))
                for rx, prefix in _JS:
                    for name in rx.findall(text):
                        node.effect(prefix + name)
            ctx.claim(path, node, "described")
        if kind == "admin.bundle":
            node.config["usesAdminSdk"] = sdk
            in_process = [e for e in node.effects if e.startswith(("admin:override:", "admin:extend:",
                                                                   "admin:register:", "admin:module:"))]
            if sdk and not in_process:
                node.tier = "sandbox"

    paths = ctx.under(res + "public/")
    if paths:
        node = g.add("asset.static", "declarative", "public", {"root": res + "public/", "files": len(paths)})
        for path in paths:
            ctx.claim(path, node, "carried")


def _count_leaves(obj):
    if isinstance(obj, dict):
        return sum(_count_leaves(v) for v in obj.values())
    return 1


# == plugins ================================================================
_FRAMEWORK = ("Shopware\\", "Symfony\\", "Twig\\", "Doctrine\\")
ROLE_BY_BASE = {
    "EntityDefinition": "entity-definition", "EntityTranslationDefinition": "entity-translation",
    "MappingEntityDefinition": "entity-mapping", "EntityExtension": "entity-extension",
    "MigrationStep": "migration", "EventSubscriberInterface": "subscriber",
    "StorefrontController": "controller", "AbstractController": "controller",
    "ScheduledTask": "scheduled-task", "ScheduledTaskHandler": "task-handler", "Command": "command",
    "CartProcessorInterface": "cart-processor", "CartDataCollectorInterface": "cart-processor",
    "AbstractPaymentHandler": "payment-handler", "FlowAction": "flow-action", "Rule": "rule",
    "AbstractExtension": "twig-extension", "AbstractCmsElementResolver": "cms-resolver",
    "Entity": "entity", "EntityCollection": "collection", "Struct": "struct",
    "Event": "event", "ShopwareEvent": "event",
}
ROLE_BY_TAG = {
    "kernel.event_subscriber": "subscriber", "kernel.event_listener": "subscriber",
    "shopware.entity.definition": "entity-definition", "shopware.entity.extension": "entity-extension",
    "controller.service_arguments": "controller", "shopware.scheduled.task": "scheduled-task",
    "messenger.message_handler": "message-handler", "console.command": "command",
    "shopware.cart.processor": "cart-processor", "shopware.cart.collector": "cart-processor",
    "shopware.payment.method": "payment-handler", "shopware.payment.method.sync": "payment-handler",
    "shopware.payment.method.async": "payment-handler", "shopware.payment.method.prepared": "payment-handler",
    "flow.action": "flow-action", "shopware.rule.definition": "rule", "twig.extension": "twig-extension",
    "shopware.cms.data_resolver": "cms-resolver",
}
ROLE_BY_ATTR = {"AsMessageHandler": "message-handler", "AsCommand": "command",
                "AsEventListener": "subscriber", "Route": "controller"}
ROLE_PRIORITY = ["plugin-class", "entity-definition", "entity-translation", "entity-mapping",
                 "entity-extension", "migration", "payment-handler", "cart-processor", "flow-action",
                 "rule", "cms-resolver", "twig-extension", "controller", "subscriber", "task-handler",
                 "scheduled-task", "message-handler", "command", "decorator", "entity", "collection",
                 "event", "struct", "exception"]
LIFECYCLE = ("install", "postInstall", "update", "postUpdate", "activate", "deactivate", "uninstall",
             "build", "boot", "executeComposerCommands", "enrichPrivileges")
EVENT_CLASSES = {
    "CheckoutOrderPlacedEvent": "checkout.order.placed",
    "CustomerRegisterEvent": "checkout.customer.register",
    "GuestCustomerRegisterEvent": "checkout.customer.guest_register",
    "CustomerLoginEvent": "checkout.customer.login",
    "CustomerLogoutEvent": "checkout.customer.logout",
    "CustomerBeforeLoginEvent": "checkout.customer.before.login",
    "CustomerDeletedEvent": "checkout.customer.deleted",
    "CustomerDoubleOptInRegistrationEvent": "checkout.customer.double_opt_in_registration",
    "CustomerAccountRecoverRequestEvent": "customer.recovery.request",
    "OrderPaymentMethodChangedEvent": "checkout.order.payment_method.changed",
    "NewsletterRegisterEvent": "newsletter.register",
    "NewsletterConfirmEvent": "newsletter.confirm",
    "ContactFormEvent": "contact_form.send",
    "UserRecoveryRequestEvent": "user.recovery.request",
}
_EVENT_SUFFIX = ("_search_result_loaded", "_id_search_result_loaded", "_aggregation_result_loaded",
                 "_partial_loaded", "_written", "_deleted", "_loaded")


def _snake(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _kebab(name):
    return _snake(name).replace("_", "-")


def _normpath(path):
    out = []
    for part in path.split("/"):
        if part == "..":
            out and out.pop()
        elif part not in ("", "."):
            out.append(part)
    return "/".join(out)


def _make_service(graph, entry, tag, cfg):
    cls = (cfg.get("class") or cfg.get("id") or "service").lstrip("\\")
    nid = "php:" + cls
    node = graph.nodes.get(nid)
    if node is not None and "service" not in node.config:
        node.config["service"] = cfg
        return nid, "service", False
    if node is not None:
        nid = "%s#%s" % (nid, cfg.get("id", "service"))
    node = graph.add("php.service", "native", cls, {"class": cls, "service": cfg}, id=nid)
    return node.id, "service", True


def _lift_plugin(ctx):
    g = ctx.g
    comp, psr4, plugin_class = None, [], ""
    try:
        comp = json.loads(ctx.text("composer.json"))
    except ValueError as e:
        g.diag("warning", "LIFT_FALLBACK", "composer.json is not valid JSON (%s); carried unchanged." % e,
               file="composer.json")
    if isinstance(comp, dict):
        meta = g.add("plugin.meta", "declarative", comp.get("name", "composer"), comp)
        meta.files.append("composer.json")
        g.files["composer.json"] = {"mode": "lifted", "emitter": "json", "node": meta.id,
                                    "regen": sha(json_bytes(comp)),
                                    "blob": g.put_blob(ctx.files["composer.json"])}
        ctx.left.discard("composer.json")
        extra = comp.get("extra") if isinstance(comp.get("extra"), dict) else {}
        plugin_class = str(extra.get("shopware-plugin-class", "")).lstrip("\\")
        g.meta["name"] = plugin_class.split("\\")[-1] or g.meta["name"]
        g.meta["version"] = str(comp.get("version", ""))
        autoload = comp.get("autoload") if isinstance(comp.get("autoload"), dict) else {}
        for ns, dirs in (autoload.get("psr-4") or {}).items():
            for d in aslist(dirs):
                d = str(d).strip("/")
                psr4.append(d + "/" if d else "")
    roots = psr4 or ["src/"]
    res = next((d + "Resources/" for d in roots if any(p.startswith(d + "Resources/") for p in ctx.files)),
               "src/Resources/")
    g.meta["resources"] = res

    ctx.lift_xml(res + "config/services.xml", schemas.SERVICES, _make_service)
    # files services.xml imports (`<import resource="services/repositories.xml"/>`, globs too), and theirs
    todo, done = [res + "config/services.xml"], set()
    while todo:
        path = todo.pop(0)
        if path in done or path not in ctx.files:
            continue
        done.add(path)
        base = path.rsplit("/", 1)[0]
        for ref in re.findall(r"<import\b[^>]*\bresource=\"([^\"]+)\"", ctx.text(path)):
            if not ref.endswith(".xml") or ref.startswith(("/", "@")):
                continue
            pattern = re.compile("^" + re.escape(_normpath(base + "/" + ref)).replace("\\*\\*/", "(?:.*/)?").replace("\\*", "[^/]*") + "$")
            for found in sorted(p for p in ctx.files if pattern.match(p)):
                if found not in done:
                    ctx.lift_xml(found, schemas.SERVICES, _make_service)
                    todo.append(found)

    index, scanned = {}, []
    for path in sorted(ctx.left):
        if not path.endswith(".php") or not any(path.startswith(d) for d in roots):
            continue
        if path.startswith("vendor/") or "/vendor/" in path or _inert_kind(path):
            continue
        if path.startswith(res) and not path.startswith(res + "config/"):
            continue
        try:
            pf = phpscan.scan(ctx.text(path))
        except Exception as e:  # a scanner defect must not cost totality
            g.diag("warning", "SCAN_FAILED", "%s could not be scanned (%s); carried unchanged." % (path, e),
                   file=path)
            continue
        scanned.append((path, pf))
        for cls in pf.classes:
            index.setdefault(cls.fqcn, (path, cls, pf))
    consts = constant_values(index)
    ctx.own_entities = set(v for k, v in consts.items() if k.endswith("::ENTITY_NAME") and isinstance(v, str))
    ctx.constants = consts
    # Service definitions written in PHP or YAML: read first, they decide roles.
    for path, pf in list(scanned):
        if pf.classes:
            continue
        try:
            found = phpscan.di_services(pf)
        except Exception:
            found = []
        is_config = path.startswith(res + "config/") or any(
            u.startswith("Symfony\\Component\\DependencyInjection") for u in pf.uses.values())
        if not (found or is_config):
            continue
        scanned.remove((path, pf))
        node = g.add("php.di-config", "native", path, {"file": path, "format": "php", "services": len(found)})
        ctx.claim(path, node, "described")
        for svc in found:
            _register_di(ctx, svc, path)
    for path in ctx.under(""):
        if path.endswith((".yaml", ".yml")) and (path.startswith(res + "config/") or "/DependencyInjection/" in path):
            found = phpscan.di_yaml_services(ctx.text(path))
            node = g.add("php.di-config", "native", path, {"file": path, "format": "yaml", "services": len(found)})
            ctx.claim(path, node, "described")
            for svc in found:
                _register_di(ctx, svc, path)

    done = set()
    for path, pf in scanned:
        try:
            done.add(_php_node(ctx, path, pf, index, consts, plugin_class).id)
        except Exception as e:
            g.diag("warning", "SCAN_FAILED", "%s could not be described (%s); carried unchanged." % (path, e),
                   file=path)
    for node in list(g.nodes.values()):
        if "service" in node.config and node.id not in done:
            repos, roles, _ = _service_info(node)
            if "decorator" in roles:
                node.kind = "php.decorator"
            _dal(node, repos, set())
            node.notes.append("Service definition only; its class is not part of this package.")

    for path in ctx.under(res + "config/"):
        if path.endswith((".yaml", ".yml", ".php")) or path.endswith("routes.xml"):
            node = g.add("php.di-config", "native", path, {"file": path})
            node.notes.append("Symfony configuration; carried, not lifted.")
            ctx.claim(path, node, "described")
    _lift_resources(ctx, res)


def _register_di(ctx, svc, path):
    cls = svc.get("class") or svc.get("id")
    if not cls:
        return
    info = {"id": svc["id"], "source": path}
    for key in ("decorates", "tags", "refs"):
        if svc.get(key):
            info[key] = svc[key]
    ctx.di.setdefault(cls, info)


def _service_info(node):
    """Read the node's service definition (lifted XML, or PHP/YAML described
    under "di"): dependencies, repositories, roles from tags."""
    svc, repos, roles = node.config.get("service") or {}, set(), []
    refs, tags, decorates = [], [], svc.get("decorates")

    def args(holder):
        for a in aslist(holder.get("argument")):
            if isinstance(a, dict) and a.get("@type") == "service" and a.get("@id"):
                refs.append(a["@id"])

    args(svc)
    for call in aslist(svc.get("call")):
        if isinstance(call, dict):
            args(call)
    for tag in aslist(svc.get("tag")):
        tags.append(tag.get("@name") if isinstance(tag, dict) else tag)
    di = node.config.get("di") or {}
    refs += di.get("refs", [])
    tags += di.get("tags", [])
    decorates = decorates or di.get("decorates")

    for sid in refs:
        if sid == ".inner":
            continue
        node.dep("service:" + sid)
        if sid.endswith(".repository"):
            entity = sid[:-len(".repository")]
            # sales_channel.product.repository is the storefront view of product
            repos.add(entity[len("sales_channel."):] if entity.startswith("sales_channel.") else entity)
    for name in tags:
        if name in ROLE_BY_TAG:
            roles.append(ROLE_BY_TAG[name])
        elif name:
            node.effect("di:tag:" + str(name))
    if decorates:
        roles.append("decorator")
        node.config["decorates"] = decorates
        node.effect("service:decorate:" + decorates)
    return repos, roles, bool(refs)


def _dal(node, repos, methods):
    read = methods & {"search", "searchIds", "aggregate"}
    write = methods & {"create", "update", "upsert", "merge", "clone"}
    for entity in sorted(repos):
        if read or not (write or "delete" in methods):
            node.effect("dal:read:" + entity)
        if write:
            node.effect("dal:write:" + entity)
        if "delete" in methods:
            node.effect("dal:delete:" + entity)


def _bases(cls, index):
    out, todo, seen = [], list(cls.extends + cls.implements), set()
    while todo:
        b = todo.pop(0)
        if b in seen:
            continue
        seen.add(b)
        out.append(b)
        if b in index:
            todo += index[b][1].extends + index[b][1].implements
    return out


def _php_node(ctx, path, pf, index, consts, plugin_class):
    g = ctx.g
    effects, methods, tables = phpscan.scan_effects(pf)
    if not pf.classes:
        node = g.add("php.script", "native", path, {"file": path})
        node.effect(*effects)
        ctx.claim(path, node, "described")
        return node
    cls = pf.classes[0]
    nid = "php:" + cls.fqcn
    node = g.nodes.get(nid)
    if node is None or any(f.endswith(".php") for f in node.files):
        node = g.add("php.class", "native", cls.fqcn, {}, id=nid)
    cfg = node.config
    cfg["class"], cfg["type"] = cls.fqcn, cls.kind
    if cls.extends:
        cfg["extends"] = cls.extends
    if cls.implements:
        cfg["implements"] = cls.implements
    if len(pf.classes) > 1:
        cfg["also"] = [c.fqcn for c in pf.classes[1:]]

    roles = []
    for b in _bases(cls, index):
        short = b.split("\\")[-1]
        if b == "Shopware\\Core\\Framework\\Plugin":
            roles.append("plugin-class")
        elif b in index:
            continue
        elif short in ROLE_BY_BASE and (b.startswith(_FRAMEWORK) or "\\" not in b):
            roles.append(ROLE_BY_BASE[short])
        elif short.endswith("PaymentHandlerInterface"):
            roles.append("payment-handler")
        elif short.endswith("Exception"):
            roles.append("exception")
        if b not in index and b.startswith(_FRAMEWORK):
            node.dep("class:" + b)
    if plugin_class and cls.fqcn == plugin_class:
        roles.append("plugin-class")
    declared = None      # the arguments of #[Entity('name')]: the class is its own entity definition
    for name, args in cls.attrs:
        if name.split("\\")[-1] in ROLE_BY_ATTR:
            roles.append(ROLE_BY_ATTR[name.split("\\")[-1]])
        if pf.resolve(name) == _ATTRIBUTE + "Entity":
            roles.append("entity-definition")
            declared = args
    repos, explicit = set(), False
    if cls.fqcn in ctx.di:
        cfg["di"] = ctx.di[cls.fqcn]
    if "service" in cfg or "di" in cfg:
        repos, tagged, explicit = _service_info(node)
        roles += tagged
    routes = phpscan.routes_of(cls)
    if routes:
        roles.append("controller")
    roles = sorted(set(roles), key=lambda r: ROLE_PRIORITY.index(r) if r in ROLE_PRIORITY else 99)
    if roles:
        cfg["roles"] = roles
        node.kind = "php." + roles[0]
    elif cls.kind != "class":
        node.kind = "php.contract"
    elif "service" in cfg or "di" in cfg:
        node.kind = "php.service"

    if "subscriber" in roles:
        cfg["events"] = ([] if cls.abstract else _events(cls, pf, consts, index)) + _listener_tags(cfg, cls)
        for e in cfg["events"]:
            node.effect("event:subscribe:" + e["event"])
    if routes:
        cfg["routes"] = routes
        for r in routes:
            node.effect("route:define:" + r["path"])
    if roles and roles[0] in ("entity-definition", "entity-translation", "entity-mapping"):
        cfg["entity"] = _attribute_entity(cls, pf, declared, consts) if declared is not None else _entity(cls, pf, consts)
        if cfg["entity"].get("name"):
            node.effect("dal:define:" + cfg["entity"]["name"])
    if "entity-extension" in roles:
        target = None
        if "getDefinitionClass" in cls.methods:
            target = const_name(phpscan.returned_value(cls.methods["getDefinitionClass"]))
        if target and target.endswith("::class"):
            cfg["extendsEntity"] = _entity_guess(pf.resolve(target[:-7]))
            node.effect("dal:extend:" + cfg["extendsEntity"])
            cfg["fields"] = _fields(cls.methods.get("extendFields"), pf, consts, cls.fqcn)
    if "migration" in roles:
        ts = phpscan.returned_value(cls.methods["getCreationTimestamp"]) if "getCreationTimestamp" in cls.methods else None
        cfg["migration"] = {"timestamp": ts if isinstance(ts, int) else None,
                            "tables": sorted(set("%s %s" % t for t in tables))}
    for op, table in tables:
        node.effect("sql:schema:" + table)
    if "scheduled-task" in roles:
        name = phpscan.returned_value(cls.methods["getTaskName"]) if "getTaskName" in cls.methods else None
        interval = phpscan.returned_value(cls.methods["getDefaultInterval"]) if "getDefaultInterval" in cls.methods else None
        cfg["task"] = {"name": name if isinstance(name, str) else None,
                       "interval": interval if isinstance(interval, int) else None}
    if "plugin-class" in roles:
        cfg["lifecycle"] = [m for m in LIFECYCLE if m in cls.methods]

    # Constructor types only count when the service is autowired; explicit
    # <argument> elements are the more precise source.
    autowired = not explicit
    ctor = cls.methods.get("__construct")
    for typ, var in (ctor.params if ctor and autowired else []):
        short = typ.split("\\")[-1]
        if short in ("EntityRepository", "EntityRepositoryInterface", "SalesChannelRepository") and var.endswith("Repository"):
            guess = _snake(var[1:-len("Repository")])
            if guess in sw.symbols()["entities"] or guess in ctx.own_entities:
                repos.add(guess)
            else:
                # $paymentRepository says little: it may be payment_method, or an entity of another extension.
                node.effect("dal:unresolved:" + guess)
                node.notes.append("Uses a repository injected as %s; its entity could not be determined." % var)
        elif typ.startswith(_FRAMEWORK):
            node.dep("service:" + typ)
    _dal(node, repos, methods)
    node.effect(*effects)
    for fq in pf.uses.values():
        if fq.startswith("Shopware\\"):
            node.dep("class:" + fq)
    ctx.claim(path, node, "described")
    return node


def _listener_tags(cfg, cls):
    """Events a service listens to by its tags in services.xml (`kernel.event_listener` with `event`,
    `method` and `priority`): Symfony calls `method`, else `on` + the event's name in camel case, else
    `__invoke`."""
    svc = cfg.get("service") or {}
    tags = svc.get("tag") if isinstance(svc.get("tag"), list) else [svc.get("tag")] if svc.get("tag") else []
    out = []
    for t in tags:
        if not isinstance(t, dict) or t.get("@name") != "kernel.event_listener" or not t.get("@event"):
            continue
        event = str(t["@event"])
        method = t.get("@method")
        if not method:
            camel = "on" + "".join(p[:1].upper() + p[1:] for p in re.split(r"[._]", event.split("\\")[-1]) if p)
            method = camel if camel in cls.methods else "__invoke"
        prio = t.get("@priority")
        prio = int(prio) if isinstance(prio, str) and re.match(r"^-?\d+$", prio) else (prio if isinstance(prio, int) else 0)
        out.append({"event": event, "method": str(method), "priority": prio, "via": "tag"})
    return out


def _events(cls, pf, consts, index=None):
    out = []
    # getSubscribedEvents may be the parent's (an abstract subscriber with `static::ENTITY . '.written'`):
    # read where it is written, `static::` as this class, `self::` as the class that wrote it
    owner, owner_pf, method = cls, pf, cls.methods.get("getSubscribedEvents")
    seen = set()
    while method is None and index and owner.extends and owner.extends[0] not in seen:
        parent = owner.extends[0].lstrip("\\")    # resolved by the scanner
        seen.add(owner.extends[0])
        if parent not in index:
            break
        _, owner, owner_pf = index[parent]
        method = owner.methods.get("getSubscribedEvents")
    val = phpscan.returned_value(method) if method else None
    if isinstance(val, Arr):
        for key, v in val:
            name, via = _event_name(key, cls, owner_pf, consts, owner, index)
            handlers = []
            if isinstance(v, str):
                handlers = [(v, 0)]
            elif isinstance(v, Arr):
                vals = v.values()
                groups = [vals] if vals and isinstance(vals[0], str) else [h.values() for h in vals if isinstance(h, Arr)]
                for h in groups:
                    if h and isinstance(h[0], str):
                        handlers.append((h[0], h[1] if len(h) > 1 and isinstance(h[1], int) else 0))
            for meth, prio in handlers or [("?", 0)]:
                out.append({"event": name, "method": meth, "priority": prio, "via": via})
    elif method:
        out.append({"event": "?", "method": "?", "priority": 0, "via": "dynamic"})
    holders = [(cls.attrs, "__invoke")] + [(m.attrs, m.name) for m in cls.methods.values()]
    for attrs, meth in holders:
        for name, args in attrs:
            if name.split("\\")[-1] == "AsEventListener":
                pos = args.positional()
                handler = args.get("method") if isinstance(args.get("method"), str) else meth
                declared = args.get("event", pos[0] if pos else None)
                target = cls.methods.get(handler)
                if declared is None and target and target.params and "\\" in target.params[0][0]:
                    # Symfony takes the event from the type of the handler's first parameter.
                    declared = {"$const": "\\" + target.params[0][0] + "::class"}
                ev, via = _event_name(declared, cls, pf, consts)
                prio = args.get("priority") if isinstance(args.get("priority"), int) else 0
                out.append({"event": ev, "method": handler, "priority": prio, "via": via})
    return out


def _event_name(key, cls, pf, consts, owner=None, index=None):
    """-> (event name, how it was established). `static::` is `cls`, `self::` the class that wrote the
    expression (`owner`, a parent of `cls` or `cls` itself)."""
    owner = owner or cls
    if isinstance(key, str):
        return key, "literal"
    if isinstance(key, dict) and "$expr" in key:
        return _event_call(key["$expr"], cls, pf, consts, owner, index)
    if isinstance(key, dict) and "$concat" in key:
        # `Definition::ENTITY_NAME . '.written'`: each part a literal or a constant that resolves to one
        out = []
        for part in key["$concat"]:
            if isinstance(part, (str, int)):
                out.append(str(part))
                continue
            name, via = _event_name(part, cls, pf, consts, owner, index)
            if name.startswith("class:") or via == "known-class":
                c = const_name(part) or ""
                if c.endswith("::class"):           # `'subscription.' . X::class`: the class's own name
                    h = c[:-len("::class")]
                    name, via = (cls.fqcn if h.lower() == "static" else owner.fqcn if h.lower() == "self" else pf.resolve(h)).lstrip("\\"), "literal"
            if via not in ("literal", "constant", "known-constant", "shopware-constant", "inferred-constant") or name.startswith(("class:", "const:")) or name == "?":
                name = _entity_constant(part, cls, pf)
                if name is None:
                    return "?", "dynamic"
            out.append(name)
        return "".join(out), "concatenated"
    c = const_name(key)
    if not c or "::" not in c:
        return "?", "dynamic"
    holder, member = c.rsplit("::", 1)
    fq = cls.fqcn if holder.lower() == "static" else owner.fqcn if holder.lower() == "self" else pf.resolve(holder)
    short = fq.split("\\")[-1]
    if member == "class":
        if short in EVENT_CLASSES:
            return EVENT_CLASSES[short], "known-class"
        return "class:" + fq, "class"
    if isinstance(consts.get(fq + "::" + member), str):
        return consts[fq + "::" + member], "constant"
    known = (sw.symbols().get("eventConstants") or {}).get(fq + "::" + member)
    if isinstance(known, str):
        return known, "shopware-constant"
    if short == "KernelEvents":
        return "kernel." + member.lower(), "known-constant"
    if member == "EVENT_NAME" and short in EVENT_CLASSES:
        return EVENT_CLASSES[short], "known-class"
    if short.endswith("Events"):
        base = (member[:-len("_EVENT")] if member.endswith("_EVENT") else member).lower()
        for suffix in _EVENT_SUFFIX:
            if base.endswith(suffix):
                return base[:-len(suffix)] + suffix.replace("_", "."), "inferred-constant"
    return "const:%s::%s" % (fq, member), "symbolic"


_CALL = re.compile(r"^\\?\s*([\\\w]+(?:\s*\\\s*\w+)*)\s*::\s*(\w+)\s*\(\s*(.*?)\s*\)$")


def _event_call(text, cls, pf, consts, owner, index):
    """An event named by a call: `ExtensionDispatcher::post(X::NAME)` (Shopware's extension points:
    the extension's name and `.pre`, `.post` or `.error`), or a static method of the plugin that
    returns a literal (`self::getName()` of a flow action)."""
    m = _CALL.match(text.strip())
    if not m:
        return "?", "dynamic"
    holder, method, arg = m.group(1).replace(" ", ""), m.group(2), m.group(3).replace(" ", "")
    fq = cls.fqcn if holder.lower() == "static" else owner.fqcn if holder.lower() == "self" else pf.resolve(holder)
    if fq.split("\\")[-1] == "ExtensionDispatcher" and method in ("pre", "post", "error"):
        if "::" not in arg:
            return "?", "dynamic"
        name, via = _event_name({"$const": arg}, cls, pf, consts, owner, index)
        if name == "?" or name.startswith(("class:", "const:")):
            return "?", "dynamic"
        return name + "." + method, "extension-point"
    target = cls if fq == cls.fqcn else owner if fq == owner.fqcn else (index or {}).get(fq, (None, None, None))[1]
    seen = set()
    while target is not None and method not in target.methods and target.extends and target.fqcn not in seen:
        seen.add(target.fqcn)
        target = (index or {}).get(target.extends[0].lstrip("\\"), (None, None, None))[1]
    if target is not None and method in target.methods and not arg:
        val = phpscan.returned_value(target.methods[method])
        if isinstance(val, str):
            return val, "method"
    return "?", "dynamic"


def _entity_constant(part, cls, pf):
    """`XDefinition::ENTITY_NAME` of a definition of Shopware, whose value is not in the plugin: the
    entity's name from Shopware's table of entities, else from the definition's class name."""
    c = const_name(part)
    if not c or not c.endswith("::ENTITY_NAME"):
        return None
    owner = c.rsplit("::", 1)[0]
    fq = cls.fqcn if owner.lower() in ("self", "static") else pf.resolve(owner)
    if not fq.split("\\")[-1].endswith("Definition"):
        return None
    return _entity_guess(fq)


def _entity_guess(fqcn):
    short = fqcn.split("\\")[-1]
    return _snake(short[:-len("Definition")] if short.endswith("Definition") else short)


def _field_name(text, pf, consts, own=None):
    """'tax_id' stays; 'LanguageDefinition::ENTITY_NAME' becomes the value of that constant."""
    if "::" not in text:
        return text
    owner, member = text.rsplit("::", 1)
    fq = own if own and owner.lower() in ("self", "static") else pf.resolve(owner)
    if isinstance((consts or {}).get(fq + "::" + member), str):
        return consts[fq + "::" + member]
    return _entity_guess(fq) if member == "ENTITY_NAME" else text


def _fields(method, pf, consts=None, own=None):
    out = []
    for f in (phpscan.fields_of(method) if method else []):
        strings = [_field_name(a, pf, consts, own) for a in f["args"]
                   if isinstance(a, str) and not a.endswith("::class")]
        refs = [pf.resolve(a[:-7]) for a in f["args"] if isinstance(a, str) and a.endswith("::class")]
        field = {"type": f["type"]}
        if strings:
            field["storage"] = strings[0]
            field["property"] = strings[1] if len(strings) > 1 else strings[0]
        if refs:
            field["refs"] = refs
        if f["flags"]:
            field["flags"] = f["flags"]
        out.append(field)
    return out


def _entity(cls, pf, consts):
    name = cls.consts.get("ENTITY_NAME")
    if not isinstance(name, str) and "getEntityName" in cls.methods:
        v = phpscan.returned_value(cls.methods["getEntityName"])
        c = const_name(v)
        if isinstance(v, str):
            name = v
        elif c and "::" in c:
            owner, member = c.rsplit("::", 1)
            fq = cls.fqcn if owner.lower() in ("self", "static") else pf.resolve(owner)
            name = consts.get(fq + "::" + member)
    return {"name": name if isinstance(name, str) else None,
            "fields": _fields(cls.methods.get("defineFields"), pf, consts, cls.fqcn)}


_ATTRIBUTE = "Shopware\\Core\\Framework\\DataAbstractionLayer\\Attribute\\"
_ATTRIBUTE_TYPE = {"UUID": "IdField", "STRING": "StringField", "TEXT": "LongTextField", "INT": "IntField", "FLOAT": "FloatField",
                   "BOOL": "BoolField", "DATETIME": "DateTimeField", "DATE": "DateField", "JSON": "JsonField", "PRICE": "PriceField",
                   "EMAIL": "EmailField"}
_ATTRIBUTE_ASSOC = {"ManyToOne": "ManyToOneAssociationField", "OneToOne": "OneToOneAssociationField",
                    "OneToMany": "OneToManyAssociationField", "ManyToMany": "ManyToManyAssociationField"}


def _snake(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def _attribute_entity(cls, pf, declared, consts):
    """An entity declared with attributes (#[Entity('name')] on the class, #[Field], #[ForeignKey], #[ManyToOne]
    on its properties), in the terms of a definition class: the same fields defineFields() would list.
    A reference names an entity, not a class: "entity:customer"."""
    def arg(args, key, position=None):
        for k, v in args:
            if k == key:
                return v
        plain = args.positional()
        return plain[position] if position is not None and position < len(plain) else None

    def text(v):
        if isinstance(v, str):
            return v
        c = const_name(v)
        if c and "::" in c:
            owner, member = c.rsplit("::", 1)
            fq = cls.fqcn if owner.lower() in ("self", "static") else pf.resolve(owner)
            return consts.get(fq + "::" + member) if isinstance(consts.get(fq + "::" + member), str) else None
        return None

    fields = []
    for prop, info in cls.props.items():
        attrs = dict((pf.resolve(name)[len(_ATTRIBUTE):], args) for name, args in info["attrs"]
                     if pf.resolve(name).startswith(_ATTRIBUTE))
        if not attrs:
            continue
        flags = []
        if "PrimaryKey" in attrs:
            flags.append("PrimaryKey")
        if "PrimaryKey" in attrs or "Required" in attrs or (not info["nullable"] and not set(attrs) & set(_ATTRIBUTE_ASSOC)):
            flags.append("Required")
        field = None
        for short, kind in _ATTRIBUTE_ASSOC.items():
            if short in attrs:
                target = text(arg(attrs[short], "entity", 0))
                field = {"type": kind, "storage": prop, "refs": ["entity:" + target] if target else []}
                if short in ("ManyToOne", "OneToOne"):
                    field["property"] = text(arg(attrs[short], "column")) or _snake(prop) + "_id"
                elif short == "OneToMany":
                    field["property"] = text(arg(attrs[short], "ref", 1)) or ""
                if arg(attrs[short], "api") is True:
                    flags.append("ApiAware")
        if field is None and "ForeignKey" in attrs:
            target = text(arg(attrs["ForeignKey"], "entity", 0))
            field = {"type": "FkField", "storage": _snake(prop), "property": prop, "refs": ["entity:" + target] if target else []}
        elif field is None and "Translations" in attrs:
            field = {"type": "TranslationsAssociationField", "storage": prop}
        elif field is None and "CustomFields" in attrs:
            field = {"type": "CustomFields", "storage": _snake(prop), "property": prop}
        elif field is None and "Field" in attrs:
            kind = const_name(arg(attrs["Field"], "type", 0)) or ""
            kind = kind.rsplit("::", 1)[-1] if "::" in kind else text(arg(attrs["Field"], "type", 0)) or ""
            field = {"type": _ATTRIBUTE_TYPE.get(kind.upper(), "%sField" % kind.title().replace("_", "")),
                     "storage": _snake(prop), "property": prop}
            if arg(attrs["Field"], "api") is True:
                flags.append("ApiAware")
            if arg(attrs["Field"], "translated") is True:
                flags.append("Translated")
        if field is None:
            continue
        if flags:
            field["flags"] = flags
        fields.append(field)
    return {"name": text(arg(declared, "name", 0)), "fields": fields, "attribute": True}


# == everything else ==========================================================
_INERT = [
    (re.compile(r"(^|/)(tests?|Tests?|__tests__|__mocks__)/"), "dev.tests"),
    (re.compile(r"^(\.github|\.gitlab|\.circleci|\.ddev|\.devcontainer|bin|build)/|^\.[^/]+$|"
                r"(^|/)(phpstan|phpunit|psalm|ecs|rector|infection|\.php-cs-fixer|\.php_cs|Makefile|makefile|"
                r"composer\.lock|package-lock\.json|\.eslintrc|\.prettierrc|jest\.config|stryker)[^/]*$"),
     "dev.tooling"),
    (re.compile(r"(^|/)(README|CHANGELOG|LICEN[SC]E|UPGRADE|CONTRIBUTING|SECURITY|NOTICE)[^/]*$|\.md$|^docs?/",
                re.I), "meta.docs"),
]
_DATA = (".json", ".csv", ".txt", ".xsd")
_STATIC = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".woff", ".woff2", ".ttf", ".eot")


def _inert_kind(path):
    for rx, kind in _INERT:
        if rx.search(path):
            return kind
    return None


def _lift_rest(ctx):
    g, groups = ctx.g, {}
    for path in sorted(ctx.left):
        if path.startswith("vendor/"):
            key = ("native.vendor", "native", "vendor")
        elif path.startswith(("port/wordpress/", "port/woo/")) and g.meta.get("from"):
            # a WooCommerce extension carried by the port bridge (zx/woo.py, zx/port.py): its PHP and the WordPress runtime
            key = ("wordpress.extension", "native", "wordpress")
        elif path.startswith("port/magento/") and g.meta.get("from"):
            # a Magento 2 module carried by the port bridge (zx/magento.py, zx/port.py): its PHP and the Magento runtime
            key = ("magento.module", "native", "magento")
        elif path.startswith("port/") and g.meta.get("from"):
            # the port contract (zx/portkit) and the manifest of the extensions (port/ports.json)
            key = ("port.bridge", "native", "port")
        elif _inert_kind(path):
            key = (_inert_kind(path), "inert", _inert_kind(path).split(".")[1])
        elif path.lower().endswith(_STATIC):
            key = ("asset.static", "declarative", "files")
        elif path.lower().endswith(_DATA):
            key = ("asset.data", "declarative", "data")
        else:
            key = ("residual", "opaque", path.split("/")[0] if "/" in path else "(root)")
        groups.setdefault(key, []).append(path)
    for (kind, tier, name), paths in groups.items():
        node = g.add(kind, tier, name, {"files": len(paths)})
        if kind == "native.vendor":
            node.config["packages"] = sorted(set("/".join(p.split("/")[1:3]) for p in paths if p.count("/") >= 3))
            node.effect("code:bundled-dependencies")
        if kind == "residual":
            node.notes.append("Not understood. Carried byte for byte; treated as native code when placing.")
        if kind == "wordpress.extension":
            node.notes.append("The WooCommerce extension, byte for byte, and the WordPress runtime it calls. The bridge's "
                              "classes in src/Bridge fire its hooks; port/woo/<slug>/descriptor.json says which hook is carried where.")
            node.effect("code:wordpress-extension")
        if kind == "magento.module":
            node.notes.append("The Magento 2 module, byte for byte, and the Magento runtime it calls. The bridge's classes "
                              "in src/Bridge run its totals collectors, observers and plugins; port/magento/<module>/descriptor.json says which is carried where.")
            node.effect("code:magento-module")
        if kind == "port.bridge":
            node.notes.append("The port contract (zx/portkit: request, result, the four bridge services) and port/ports.json, "
                              "the extensions this plugin carries (schema transcend.port/1).")
            node.effect("code:port-bridge")
        for path in paths:
            ctx.claim(path, node, "carried")
