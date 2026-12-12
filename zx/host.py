"""The PHP host: a plugin's own PHP, run outside the shop, and the app that reaches it.

`zx backend` writes a backend whose handlers are stubs: the declarations arrive, the work is still to be
written. `zx host` writes a backend that needs no porting, because it runs the plugin's PHP as it is:

  <Name>.host/      the plugin's source, untouched, and a runtime that answers what that source asks
                    Shopware for (repositories, cart, configuration, router) through the shop's APIs
  <Name>.host-app/  the app for the shop: what `zx cloud` projects, plus the bridge that brings a
                    storefront request to the host and its answer back

The bridge, because an app has exactly one synchronous, signed way from a storefront request to its
server that carries the customer's cart and context: the context gateway.

  browser   -> /storefront/script/<route>        a script per route of the plugin; renders a waiting page
  browser   -> /gateway/context {route, input}   Shopware calls the host with cart and context, signed
  host         runs the plugin's controller; writes its answer into a ticket (custom entity) in the shop
  browser   -> /storefront/script/zx-finish-<app>  a script reads the ticket and gives the real response:
                                                 renders the view, redirects, or answers JSON

The browser carries only a ticket number. What is rendered comes from the host over the Admin API.
"""
from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET

from . import shopware as sw
from .cloud import _target, entity_renames, project
from .compile import compile_graph
from .decompile import decompile, script_hook

KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hostkit")
WIRE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "buskit", "ZxBus", "src", "Wire")   # shared with the shop's bus
XSI = "http://www.w3.org/2001/XMLSchema-instance"
MANIFEST_ORDER = ["meta", "setup", "admin", "storefront", "permissions", "allowed-hosts", "custom-fields", "webhooks",
                  "cookies", "payments", "shipping-methods", "rule-conditions", "tax", "gateways", "documents",
                  "requirements"]
FINISH = "zx-finish"       # the hook is this and the app's name: two hosted apps in one shop would both answer one hook
# What the runtime itself asks the shop for, whatever the plugin does.
RUNTIME_GRANTS = ("sales_channel_domain:read", "system_config:read", "context_gateway")
# what Shopware's administration reads when it starts, before any module of the plugin is shown
ADMIN_GRANTS = ("locale:read", "language:read", "currency:read", "sales_channel:read", "sales_channel_type:read")
# what the replay of the shop's mails reads: the shop's log of them, and the flow that sent one
MAIL_GRANTS = ("log_entry:read", "flow:read", "flow_sequence:read")
SKIP = re.compile(r"(^|/)(\.git|node_modules|tests?|Tests?|\.github|var)(/|$)")


def snake(name):
    return re.sub(r"[^a-z0-9]+", "_", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()).strip("_")


def finish_hook(app_name):
    """The script hook that turns a ticket into the response. One per app: a shop runs a hook's scripts of
    every app, and the script of another app would not find the ticket and answer that there is none."""
    return "%s-%s" % (FINISH, snake(app_name).replace("_", "-"))


def ticket_entity(app_name):
    """The custom entity that carries a controller's answer from the host to the script. One per app."""
    return "ce_zxt_" + snake(app_name)[:44]


def storefront_routes(g):
    """The plugin's storefront routes. -> [{name, hook, path, methods, class, method}]"""
    out, seen = [], set()
    for n in g.by_kind("php.controller"):
        for r in n.config.get("routes") or []:
            if "storefront" not in (r.get("scope") or []) or not r.get("name") or r["name"] in seen:
                continue
            seen.add(r["name"])
            out.append({"name": r["name"], "hook": script_hook(r["name"]), "path": r.get("path") or "",
                        "methods": r.get("methods") or [], "class": n.config.get("class") or n.id,
                        "method": r.get("method") or ""})
    return sorted(out, key=lambda r: r["name"])


# -- what the plugin's code will read ------------------------------------------------

_PATH = re.compile(r"""['"]([A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z][A-Za-z0-9]*)*)['"]""")
_LOADS = re.compile(r"(?:addAssociations?|getAssociation|Filter|FieldSorting|Aggregation|addFields|addGroupField)\s*\(")
# the same in the administration's JavaScript: criteria.addAssociation('a.b'), Criteria.equals('a.b', ...)
_JS_LOADS = re.compile(r"(?:addAssociations?|getAssociation|Criteria\.[a-zA-Z]+)\s*\(")


def reads(g, files):
    """Entities the plugin's criteria reach: -> sorted privileges like 'media:read'.

    A plugin asks for `lineItems.product.cover.media` and Shopware joins four tables. As an app, the same
    search needs the right to read each entity on that way. The ways are in the code as literals; they are
    walked here from every entity the plugin works with, along the plugin's own definitions and Shopware's.
    The criteria of its administration count too: the host runs them as the app.
    """
    renamed, by_class = entity_renames(g)
    known = dict((entity, dict(ways)) for entity, ways in (sw.symbols().get("associations") or {}).items())
    mine = set()
    for n in g.nodes.values():
        entity = (n.config.get("entity") or {}) if n.kind in ("php.entity-definition", "php.entity-mapping") else {}
        if not entity.get("name"):
            continue
        mine.add(entity["name"])
        ways = known.setdefault(entity["name"], {})
        for f in entity.get("fields") or []:
            if f.get("type", "").endswith("AssociationField") and f.get("storage") and f.get("refs"):
                ways[f["storage"]] = _target(f["refs"][0], entity["name"], by_class_plain(g, by_class))
    starts = set(mine)
    for n in g.nodes.values():
        for e in n.effects:
            parts = e.split(":", 2)
            if parts[0] == "dal" and len(parts) == 3:
                starts.add(parts[2])
    found = set()
    for path, data in files.items():
        script = "/app/administration/src/" in path and path.endswith((".js", ".ts", ".vue"))
        if not path.endswith(".php") and not script:
            continue
        text = data.decode("utf-8", "replace")
        for call in (_JS_LOADS if script else _LOADS).finditer(text):
            for literal in _PATH.findall(text[call.end():call.end() + 400].split(";")[0]):
                for start in starts:
                    at = start
                    for step in literal.split("."):
                        at = known.get(at, {}).get(step)
                        if at is None:
                            break
                        found.add(at)
    return sorted("%s:read" % renamed.get(e, e) for e in found if e not in mine)


_CTOR = re.compile(r"function\s+__construct\s*\((.*?)\)\s*\{", re.S)
_USE = re.compile(r"^use\s+([\w\\]+)(?:\s+as\s+(\w+))?;", re.M)
_DI_ARG = re.compile(r"""<argument\b[^>]*\btype="service"[^>]*\bid="([^"]+)"|service\(\s*['"]?([\w\\.]+?)(?:::class)?['"]?\s*\)""")


# Services of Shopware the host does not run as they are: it has its own in their place (the cart through
# the Store API, the configuration from its copy, writes through the Admin API; hostkit/src/Linker.php).
# What Shopware's own class would read does not count for them.
HOST_REPLACES = frozenset((
    "Shopware\\Core\\Checkout\\Cart\\SalesChannel\\CartService",
    "Shopware\\Core\\System\\SystemConfig\\SystemConfigService",
    "Shopware\\Core\\Framework\\DataAbstractionLayer\\Write\\EntityWriter",
    "Shopware\\Core\\Framework\\DataAbstractionLayer\\Write\\EntityWriterInterface",
    "Shopware\\Core\\System\\StateMachine\\StateMachineRegistry",
    "Shopware\\Core\\Content\\Mail\\Service\\MailSender",
    "Shopware\\Core\\Content\\Mail\\Service\\AbstractMailSender",
))


def service_reads(files):
    """Shopware's services the plugin is built with (its constructors' parameter types, the services
    its container files name) -> the read privileges those services need. The host runs Shopware's own
    class (ProductReviewLoader) with the app's rights; what it reads is in Shopware's table, by version."""
    table = sw.symbols().get("serviceReads") or {}
    used = set()
    for path, data in files.items():
        text = data.decode("utf-8", "replace")
        if path.endswith(".php"):
            uses = dict((m.group(2) or m.group(1).split("\\")[-1], m.group(1)) for m in _USE.finditer(text))
            for ctor in _CTOR.finditer(text):
                for typ in re.findall(r"([\\\w]+)\s+\$\w+", ctor.group(1)):
                    name = typ.lstrip("\\")
                    used.add(uses.get(name, name))
        if path.endswith((".xml", ".php")) and ("/config/" in path or "DependencyInjection" in path):
            for m in _DI_ARG.finditer(text):
                used.add((m.group(1) or m.group(2) or "").lstrip("\\"))
    found = set()
    for sid in used - HOST_REPLACES:
        found.update(table.get(sid) or [])
        if sid.endswith(".repository") and re.match(r"^[a-z][a-z0-9_]*\.repository$", sid):
            found.add(sid[:-len(".repository")])     # a repository it is given, in a collection too (a port bridge's)
    out = set("%s:read" % e for e in found)
    if "port/kit/Shop.php" in files:
        if "shipping_method" in found:
            out.add("shipping_method_price:read")     # Zx\\Port\\Shop reads the shipping methods with their prices
        if "order" in found:
            out.add("order:update")                   # Zx\\Port\\Bridge\\OrderPlaced writes the ports' data on the order
    return sorted(out)


def by_class_plain(g, by_class):
    """Definition class -> the plugin's own entity name (entity_renames maps to the custom entity)."""
    renamed, _ = entity_renames(g)
    back = dict((v, k) for k, v in renamed.items())
    return dict((cls, back.get(name, name)) for cls, name in by_class.items())


# -- the bridge inside the shop ---------------------------------------------------

def _enter(app, route):
    return """{# Generated by ZX. This endpoint is the plugin's route

       %(name)s   %(methods)s %(path)s
       %(cls)s::%(method)s

   The controller is not rewritten: it runs as it is in the app's PHP host. A script cannot call the host,
   so this one only answers a request that came by link or form with a page that waits; the page asks the
   shop's context gateway, which calls the host with the customer's cart and context. Requests made by
   JavaScript never get here: the bridge in base.html.twig sends them to the gateway directly. #}
{%% do hook.setResponse(services.response.render('@%(app)s/storefront/zx/run.html.twig', {
    'zxRun': { 'hook': '%(hook)s', 'query': hook.query, 'form': hook.request, 'method': services.request.method }
})) %%}
""" % {"name": route["name"], "methods": "|".join(route["methods"]) or "ANY", "path": route["path"],
       "cls": route["class"], "method": route["method"], "app": app, "hook": route["hook"]}


HYDRATE_DEPTH = 12


def _hydrate(var, depth):
    """A Twig expression for `var` with every {'@zx': key} in it replaced by the entity loaded under that key.
    Twig has no recursion in expressions, so the walk is written out, level by level."""
    if depth == 0:
        return var
    inner = "z%d" % depth
    return "(%s is iterable ? (%s['@zx'] is defined ? zxLoaded[%s['@zx']]|default(null) : %s|map(%s => %s)) : %s)" % (
        var, var, var, var, inner, _hydrate(inner, depth - 1), var)


def _finish(app, ticket):
    return """{# Generated by ZX. Turns the answer of a controller that ran in the app's PHP host into the response.

   The host wrote the answer into a ticket over the Admin API; the browser only knows the ticket's number.
   A ticket is read once and deleted. #}
{%% set id = hook.query.ticket|default('') %%}
{%% set found = id matches '/^[0-9a-f]{32}$/' ? services.repository.search('%(ticket)s', { 'ids': [id] }).first : null %%}
{%% if not found %%}
    {%% do hook.setResponse(services.response.json({ 'message': 'This answer was collected already, or the host did not answer.' }, 404)) %%}
{%% else %%}
    {%% set a = found.answer %%}
    {%% do services.writer.delete('%(ticket)s', [{ 'id': found.id }]) %%}
    {%% set flashes = a.flashes|default([]) %%}
    {%% if a.type == 'redirect' %%}
        {%% set to = a.parameters|default({}) %%}
        {%% if flashes %%}
            {%% set to = to|merge({ 'zxFlash': flashes|map(f => f.type ~ ':' ~ f.message) }) %%}
        {%% endif %%}
        {%% do hook.setResponse(services.response.redirect(a.route, to)) %%}
    {%% elseif a.type == 'render' %%}
        {# Shopware's own entities came as references: its templates want the objects. Load them here. #}
        {%% set zxLoaded = {} %%}
        {%% for load in a.loads|default([]) %%}
            {%% set zxFound = load.via == 'store' ? services.store.search(load.entity, load.criteria) : services.repository.search(load.entity, load.criteria) %%}
            {%% for item in zxFound %%}
                {%% set zxLoaded = zxLoaded|merge({ (load.via ~ ':' ~ load.entity ~ ':' ~ item.id): item }) %%}
            {%% endfor %%}
        {%% endfor %%}
        {%% set zxGiven = a.parameters|default({}) %%}
        {%% set zxGiven = %(hydrate)s %%}
        {%% do hook.setResponse(services.response.render(a.view, zxGiven|merge({ 'zxFlashes': flashes }))) %%}
    {%% elseif a.type == 'json' %%}
        {%% do hook.setResponse(services.response.json(a.data is iterable ? a.data : { 'value': a.data }, a.status|default(200))) %%}
    {%% elseif a.type == 'raw' %%}
        {%% do hook.setResponse(services.response.render('@%(app)s/storefront/zx/raw.html.twig', { 'zxBody': a.body })) %%}
    {%% elseif a.type == 'location' or hook.query.nav is defined %%}
        {%% do hook.setResponse(services.response.render('@%(app)s/storefront/zx/go.html.twig', { 'zxAnswer': a })) %%}
    {%% else %%}
        {%% do hook.setResponse(services.response.json({ 'message': a.message|default('The request failed.') }, a.status|default(500))) %%}
    {%% endif %%}
{%% endif %%}
""" % {"ticket": ticket, "app": app, "hydrate": _hydrate("zxGiven", HYDRATE_DEPTH)}


RUN = """{# Generated by ZX. The page a customer sees for a moment while a controller of the plugin runs in the app's host. #}
{% sw_extends '@Storefront/storefront/base.html.twig' %}

{% block base_main_inner %}
    <div class="container-main">
        <div class="zx-run" data-zx-run="{{ zxRun|json_encode }}" aria-busy="true">
            <div class="d-flex justify-content-center py-5">
                <div class="spinner-border" role="status"><span class="visually-hidden">…</span></div>
            </div>
            <noscript><div class="alert alert-warning" role="alert">JavaScript is needed to open this page.</div></noscript>
        </div>
    </div>
{% endblock %}
"""

RAW = """{# Generated by ZX. A controller that answered with its own markup: it is passed on as it is. #}
{{ zxBody|raw }}
"""

GO = """{# Generated by ZX. A controller that sent the customer to another site, or that failed. #}
{% sw_extends '@Storefront/storefront/base.html.twig' %}

{% block base_main_inner %}
    <div class="container-main">
        {% if zxAnswer.type == 'location' %}
            <div class="py-5" data-zx-go="{{ zxAnswer.url }}">
                <a class="btn btn-primary" href="{{ zxAnswer.url }}" rel="noreferrer">{{ zxAnswer.url }}</a>
            </div>
        {% else %}
            <div class="alert alert-danger my-5" role="alert">{{ zxAnswer.message|default('The request failed.') }}</div>
        {% endif %}
    </div>
{% endblock %}
"""

BRIDGE_JS = r"""
(function () {
    var cfg = window.zxHost;
    if (!cfg || !window.fetch || !window.crypto) { return; }
    var prefix = new URL(cfg.endpoint.replace('__ZX__', ''), location.href).pathname;
    var plain = window.fetch.bind(window);

    function ticket() {
        var bytes = new Uint8Array(16), out = '';
        crypto.getRandomValues(bytes);
        for (var i = 0; i < 16; i++) { out += ('0' + bytes[i].toString(16)).slice(-2); }
        return out;
    }

    // a[b][c]=1 as the server reads it
    function nested(pairs) {
        var out = {};
        pairs.forEach(function (value, key) {
            if (typeof value !== 'string') { return; }
            var path = key.replace(/\]/g, '').split('['), at = out;
            for (var i = 0; i < path.length - 1; i++) {
                var k = path[i] === '' ? Object.keys(at).length : path[i];
                at = at[k] = (typeof at[k] === 'object' && at[k] !== null) ? at[k] : {};
            }
            var last = path[path.length - 1];
            at[last === '' ? Object.keys(at).length : last] = value;
        });
        return out;
    }

    function input(body) {
        if (!body) { return {}; }
        if (typeof body === 'string') {
            try { return JSON.parse(body); } catch (e) { return nested(new URLSearchParams(body)); }
        }
        return (body instanceof FormData || body instanceof URLSearchParams) ? nested(body) : {};
    }

    // Is this address one of the plugin's routes?
    function route(url) {
        var u;
        try { u = new URL(url, location.href); } catch (e) { return null; }
        if (u.origin !== location.origin || u.pathname.indexOf(prefix) !== 0) { return null; }
        var hook = decodeURIComponent(u.pathname.slice(prefix.length));
        return cfg.routes.indexOf(hook) < 0 ? null : { hook: hook, query: nested(u.searchParams) };
    }

    // Ask the gateway to run the route in the host; the answer waits under the ticket.
    function call(hit, method, form, navigation) {
        var id = ticket();
        return plain(cfg.gateway, {
            method: 'POST', credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
            body: JSON.stringify({ appName: cfg.app, zx: { hook: hit.hook, query: hit.query, form: form, method: method,
                ticket: id, base: cfg.base, xhr: !navigation } })
        }).then(function () {
            return cfg.endpoint.replace('__ZX__', cfg.finish) + '?ticket=' + id + (navigation ? '&nav=1' : '');
        });
    }

    window.fetch = function (resource, init) {
        var url = typeof resource === 'string' ? resource : (resource && resource.url);
        var hit = url ? route(url) : null;
        if (!hit) { return plain(resource, init); }
        var method = ((init && init.method) || (resource && resource.method) || 'GET').toUpperCase();
        return call(hit, method, input(init && init.body), false).then(function (finish) {
            return plain(finish, { credentials: 'same-origin', headers: { 'X-Requested-With': 'XMLHttpRequest' } });
        });
    };

    var open = XMLHttpRequest.prototype.open, send = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (method, url) {
        var hit = route(url);
        this.__zx = hit ? { hit: hit, method: String(method).toUpperCase() } : null;
        return open.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function (body) {
        var request = this, zx = this.__zx;
        if (!zx) { return send.call(this, body); }
        call(zx.hit, zx.method, input(body), false).then(function (finish) {
            open.call(request, 'GET', finish, true);
            request.setRequestHeader('X-Requested-With', 'XMLHttpRequest');
            send.call(request, null);
        }, function () { send.call(request, body); });
    };

    function arrived() {
        var waiting = document.querySelector('[data-zx-run]');
        if (waiting) {
            var run = JSON.parse(waiting.getAttribute('data-zx-run'));
            var asObject = function (v) { return (v && typeof v === 'object' && !Array.isArray(v)) ? v : {}; };
            call({ hook: run.hook, query: asObject(run.query) }, run.method || 'GET', asObject(run.form), true)
                .then(function (finish) { location.replace(finish); });
        }
        var away = document.querySelector('[data-zx-go]');
        if (away) { location.replace(away.getAttribute('data-zx-go')); }
        var said = document.getElementById('zx-flashes');
        if (said) {
            var bag = document.querySelector('.flashbags');
            if (!bag) {
                bag = document.createElement('div');
                bag.className = 'flashbags container';
                var main = document.querySelector('main') || document.body;
                main.insertBefore(bag, main.firstChild);
            }
            bag.appendChild(said.content.cloneNode(true));
            // said once: a reload of this address does not say it again
            var here = new URL(location.href), keys = [];
            here.searchParams.forEach(function (v, k) { if (k.indexOf('zxFlash') === 0) { keys.push(k); } });
            keys.forEach(function (k) { here.searchParams.delete(k); });
            if (keys.length && window.history.replaceState) { history.replaceState(history.state, '', here.toString()); }
        }
    }
    document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', arrived) : arrived();
})();
"""


def _base(app, routes):
    hooks = ", ".join("'%s'" % r["hook"] for r in routes)
    return """{# Generated by ZX. What every page needs for the plugin's routes, which run in the app's PHP host:
   the bridge that takes requests to those routes through the shop's context gateway, and the messages
   its controllers left for the customer. Pages put their messages in different places, so these are
   rendered aside and moved to the page's own place for messages by the bridge. #}
{%% sw_extends '@Storefront/storefront/base.html.twig' %%}

{%% block base_body_script %%}
    {{ parent() }}
    {%% set zxAsked = app.request.query.all %%}
    {%% set zxAsked = zxAsked.zxFlash is defined and zxAsked.zxFlash is iterable ? zxAsked.zxFlash : [] %%}
    {%% if zxFlashes|default([]) or zxAsked %%}
        <template id="zx-flashes">
            {%% for flash in zxFlashes|default([]) %%}
                {%% sw_include '@Storefront/storefront/utilities/alert.html.twig' with {
                    type: flash.type, content: flash.message|trans(flash.parameters|default({}))|sw_sanitize
                } %%}
            {%% endfor %%}
            {%% for entry in zxAsked %%}
                {# from the address: shown only if it names a snippet of this shop #}
                {%% set zxParts = entry is string ? entry|split(':', 2) : [] %%}
                {%% if zxParts|length == 2 and zxParts[0] in ['success', 'info', 'warning', 'danger'] and zxParts[1]|trans != zxParts[1] %%}
                    {%% sw_include '@Storefront/storefront/utilities/alert.html.twig' with {
                        type: zxParts[0], content: zxParts[1]|trans|sw_sanitize
                    } %%}
                {%% endif %%}
            {%% endfor %%}
        </template>
    {%% endif %%}
    <script{%% if cspNonce is defined and cspNonce %%} nonce="{{ cspNonce }}"{%% endif %%}>
        window.zxHost = {{ {
            app: '%(app)s',
            gateway: path('frontend.gateway.context'),
            endpoint: path('frontend.script_endpoint', { hook: '__ZX__' }),
            finish: '%(finish)s',
            base: app.request.attributes.get('sw-storefront-url'),
            routes: [%(hooks)s]
        }|json_encode|raw }};
        {%% verbatim %%}%(js)s{%% endverbatim %%}
    </script>
{%% endblock %%}
""" % {"app": app, "hooks": hooks, "js": BRIDGE_JS, "finish": finish_hook(app)}


_BLOCK = re.compile(r"{%-?\s*(block\s+(\w+)|endblock)\b[^%]*%}")


def _into_block(template, name, block):
    """Add a block to a template that may define a block of that name already: then ours goes into it, last."""
    depth, inside = 0, None
    for m in _BLOCK.finditer(template):
        if m.group(2):
            if m.group(2) == name and inside is None:
                inside = depth
            depth += 1
        else:
            depth -= 1
            if inside is not None and depth == inside:
                body = block[block.index("{{ parent() }}") + len("{{ parent() }}"):block.rindex("{% endblock %}")]
                return template[:m.start()] + body.rstrip() + "\n" + template[m.start():]
    return template.rstrip() + "\n\n" + block


def bridge_files(app, routes, ticket):
    """Scripts and templates of the bridge. -> {path in the app: bytes}. None for a plugin without routes in
    the storefront: its pages need nothing from the host."""
    files = {}
    if not routes:
        return files
    for r in routes:
        files["Resources/scripts/storefront-%s/%s.twig" % (r["hook"], r["hook"])] = _enter(app, r)
    finish = finish_hook(app)
    files["Resources/scripts/storefront-%s/%s.twig" % (finish, finish)] = _finish(app, ticket)
    files["Resources/views/storefront/zx/run.html.twig"] = RUN
    files["Resources/views/storefront/zx/raw.html.twig"] = RAW
    files["Resources/views/storefront/zx/go.html.twig"] = GO
    files["Resources/views/storefront/base.html.twig"] = _base(app, routes)
    return dict((k, v.encode("utf-8")) for k, v in files.items())


# -- manifest and entities, as files ------------------------------------------------

def _tree(data, root, schema):
    ET.register_namespace("xsi", XSI)
    if data:
        return ET.fromstring(data)
    el = ET.Element(root)
    el.set("{%s}noNamespaceSchemaLocation" % XSI, schema)
    return el


def _xml(root):
    ET.indent(root, "    ")
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8") + b"\n"


def _section(root, name):
    """A top-level section of the manifest, created at its place in the schema's order."""
    found = root.find(name)
    if found is not None:
        return found
    el = ET.Element(name)
    at = len(root)
    for i, child in enumerate(root):
        if child.tag in MANIFEST_ORDER and MANIFEST_ORDER.index(child.tag) > MANIFEST_ORDER.index(name):
            at = i
            break
    root.insert(at, el)
    return el


def admin_modules(files, res):
    """Module of the plugin's administration -> the route it opens with, as the sources say. Without it the
    administration in the frame would start on its dashboard and ask the shop for today's orders."""
    out = {}
    for path in sorted(files):
        if not (path.startswith(res + "/app/administration/src/") and path.endswith((".js", ".ts"))):
            continue
        text = files[path].decode("utf-8", "replace")
        for m in re.finditer(r"Module\.register\(\s*['\"]([\w-]+)['\"]", text):
            rest = text[m.end():]
            nxt = re.search(r"Module\.register\(", rest)
            body = rest[:nxt.start()] if nxt else rest
            nav = re.search(r"navigation\s*:\s*\[.*?\bpath\s*:\s*['\"]([\w.-]+)['\"]", body, re.S)
            # a module without a menu entry of its own is opened from the settings, or by its first route
            nav = nav or re.search(r"settingsItem\s*:\s*[\[{].*?\bto\s*:\s*['\"]([\w.-]+)['\"]", body, re.S)
            first = re.search(r"\broutes\s*:\s*\{\s*['\"]?([\w-]+)['\"]?\s*:", body)
            out[m.group(1)] = nav.group(1) if nav else ("%s.%s" % (m.group(1).replace("-", "."), first.group(1)) if first else None)
    return out


def admin_reads(files, res):
    """Entities of Shopware the plugin's administration reads: repositoryFactory.create('product')."""
    known, found = set(sw.symbols().get("associations") or {}) | set(sw.symbols().get("entities") or []), set()
    for path in files:
        if path.startswith(res + "/app/administration/src/") and path.endswith((".js", ".ts", ".vue")):
            for name in re.findall(r"\.create\(\s*['\"]([a-z][a-z0-9_]*)['\"]", files[path].decode("utf-8", "replace")):
                if name in known:
                    found.add(name + ":read")
    return sorted(found)


_SQL_TABLE = re.compile(r"\b(?:FROM|JOIN)\s+`?([a-z][a-z0-9_]*)`?"
                        r"|->\s*from\(\s*['\"]([a-z][a-z0-9_]*)['\"]"
                        r"|->\s*(?:inner|left|right)?[jJ]oin\(\s*['\"][^'\"]*['\"]\s*,\s*['\"]([a-z][a-z0-9_]*)['\"]")


def sql_reads(files):
    """Tables of Shopware the plugin's SQL names. The host mirrors them through the Admin API, so the app
    must be allowed to read them. Migrations are left out: they run once, on the host's own database."""
    known, found = set(sw.symbols().get("entities") or []), set()
    for path in files:
        if path.endswith(".php") and "/Migration/" not in path:
            for m in _SQL_TABLE.finditer(files[path].decode("utf-8", "replace")):
                name = m.group(1) or m.group(2) or m.group(3)
                if name in known:
                    found.add(name + ":read")
    return sorted(found)


_MIGRATION_WRITE = re.compile(r"(?:\b(?:INSERT|REPLACE)\s+(?:IGNORE\s+)?INTO|\bUPDATE)\s+`?([a-z_][a-z0-9_]*)`?|->(?:insert|update)\(\s*['\"]`?([a-z_][a-z0-9_]*)", re.I)
_MIGRATION_ALTER = re.compile(r"\bALTER\s+TABLE\s+`?([a-z_][a-z0-9_]*)`?", re.I)


def migration_writes(files):
    """Tables of Shopware the plugin's migrations write rows to (a document type, a mail template, a
    flow, a custom field set, ...). The host carries those rows into the shop through the Admin API, as
    the app (MigrationReplay): the app must be allowed to read, create and update them. A row of a
    translation table is written as a translation of its entity. A table the migration only alters
    is read."""
    known, found = set(sw.symbols().get("entities") or []), set()
    for path in files:
        if path.endswith(".php") and "/Migration/" in path:
            for m in _MIGRATION_WRITE.finditer(files[path].decode("utf-8", "replace")):
                name = (m.group(1) or m.group(2) or "").lower()
                for entity in (name, name[:-len("_translation")] if name.endswith("_translation") else None):
                    if entity and entity in known:
                        found.update(entity + ":" + op for op in ("read", "create", "update"))
            # a column or index added to a table of Shopware: the shop adds it (ZX bus); the host reads
            # the table into its copy, which gets the column too
            for m in _MIGRATION_ALTER.finditer(files[path].decode("utf-8", "replace")):
                if m.group(1).lower() in known:
                    found.add(m.group(1).lower() + ":read")
    return sorted(found)


_MAIL_PART = re.compile(r"\b(AbstractMailSender|MailBeforeSentEvent|MailSentEvent|SentMessageEvent|FailedMessageEvent"
                        r"|Mailer\\Event\\MessageEvent)\b")
_MAIL_SENDS = re.compile(r"\b(AbstractMailSender|AbstractMailService|MailerInterface)\b")


def mail_part(files):
    """Does the plugin take part in the shop's mails? -> {"replay": it wraps the sender or listens to the
    events around a mail, "sends": it sends mails itself}. The shop never calls such code in an app; the host
    replays each mail from the shop's log (hostkit/src/Mails.php) and sends through the shop's mail API."""
    out = {"replay": False, "sends": False}
    for path, data in files.items():
        if path.endswith(".php") and "/Migration/" not in path and not SKIP.search(path):
            text = data.decode("utf-8", "replace")
            out["replay"] = out["replay"] or bool(_MAIL_PART.search(text))
            out["sends"] = out["sends"] or bool(_MAIL_SENDS.search(text))
    return out


def assets(files, res, app):
    """What of the plugin's JavaScript is there as a built file, and what only as source."""
    folder = re.sub(r"[^a-z0-9]", "", app.lower())
    kebab = snake(app).replace("_", "-")
    has = lambda prefix: any(p.startswith(prefix) for p in files)
    return {
        "admin": {"source": has(res + "/app/administration/src/"),
                  "built": (res + "/public/administration/.vite/entrypoints.json") in files, "folder": folder},
        "storefront": {"source": any(re.match(re.escape(res) + r"/app/storefront/src/main\.(js|ts)$", p) for p in files),
                       "built": has("%s/app/storefront/dist/storefront/js/%s/" % (res, kebab)), "name": kebab},
    }


def route_acl(g):
    """The privileges the plugin's routes declare (`defaults: {_acl: [...]}`). The shop checks them on
    each route of the plugin, as for its own (route.call); the app calls those routes as itself, so its
    role must hold them: Shopware's as `entity:op`, the plugin's own (`commerce_operations:read`) as
    additional privileges."""
    found = set()
    for n in g.nodes.values():
        for r in n.config.get("routes") or []:
            for p in ((r.get("defaults") or {}).get("_acl") or []):
                if isinstance(p, str) and re.match(r"^[a-z0-9_.-]+:[a-z_]+$", p):
                    found.add(p)
    return sorted(found)


def build_stamp(now=None):
    """Minutes since 2026-01-01 (UTC): a fourth part of the app's version. The shop takes an app's new
    permissions, webhooks and modules only when its version rises (app:refresh); a new build of the
    same plugin version is a higher version (0.88.54 < 0.88.54.495360 < 0.88.55)."""
    import time
    return int(((now if now is not None else time.time()) - 1767225600) // 60)


LIFECYCLE_WEBHOOKS = ("app.activated", "app.updated")


def port_custom_fields(data, source):
    """A port bridge's checkout fields (port/ports.json, zx/portkit/Fields.php): the order custom fields the plugin
    class would create on install, which the host does not run; the app declares them in its manifest."""
    from . import port
    fields = (port.manifest(source) or {}).get("checkoutFields") or []
    if not fields:
        return data
    root = ET.fromstring(data)
    ET.register_namespace("xsi", XSI)
    cf = _section(root, "custom-fields")
    fs = ET.SubElement(cf, "custom-field-set")
    ET.SubElement(fs, "name").text = fields[0]["set"]
    ET.SubElement(fs, "label").text = "Checkout"
    ET.SubElement(ET.SubElement(fs, "related-entities"), "order")
    rows = ET.SubElement(fs, "fields")
    for i, f in enumerate(fields):
        el = ET.SubElement(rows, "datetime" if f["type"] in ("date", "datetime", "timestamp") else "text", {"name": f["name"]})
        ET.SubElement(el, "label").text = "%s (%s)" % (f["key"].replace("_", " ").capitalize(), ", ".join(f["ports"]))
        ET.SubElement(el, "position").text = str(i + 1)
    return _xml(root)


def patch_manifest(data, host, ticket, secret=None, grants=(), admin=None, webhooks=(), stamp=None):
    root = ET.fromstring(data)
    ET.register_namespace("xsi", XSI)
    version = root.find("meta/version")
    if version is not None and re.match(r"^\d+\.\d+\.\d+$", (version.text or "").strip()):
        version.text = "%s.%d" % (version.text.strip(), build_stamp() if stamp is None else stamp)
    modules = root.findall("admin/module")
    for module in modules:
        # the browser loads this address, not the shop: it may differ from the one the shop calls
        module.set("source", "%s/admin/%s" % ((admin or host).rstrip("/"), module.get("name")))
        labels = module.findall("label")
        if len(labels) == 1 and (labels[0].text or "") == module.get("name"):
            module.remove(labels[0])
            for label in root.findall("meta/label"):
                copy = ET.SubElement(module, "label", dict(label.attrib))
                copy.text = label.text
    if modules:
        grants = list(ADMIN_GRANTS) + list(grants)
    setup = _section(root, "setup")
    for tag, value in (("registrationUrl", host + "/register"), ("secret", secret)):
        if value:
            el = setup.find(tag)
            if el is None:
                el = ET.SubElement(setup, tag)
            el.text = value
    permissions = _section(root, "permissions")
    have = set((el.tag, el.text) for el in permissions)
    # the host writes a ticket, the finish script reads and deletes it
    for grant in [ticket + ":" + op for op in ("read", "create", "delete")] + list(RUNTIME_GRANTS) + list(grants):
        entity, _, op = grant.rpartition(":")
        pair = (op, entity) if op in ("read", "create", "update", "delete") and entity else ("permission", grant)
        if pair not in have and ("crud", pair[1]) not in have:
            ET.SubElement(permissions, pair[0]).text = pair[1]
            have.add(pair)
    # the plugin's events as webhooks, and the app's lifecycle: the host runs the plugin's migrations
    # when the app is activated or updated (as Shopware does a plugin's), and learns the shop's schema again
    section = _section(root, "webhooks")
    have = set(el.get("event") for el in section)
    wanted = list(webhooks) + [("zx-" + event.replace(".", "-"), event) for event in LIFECYCLE_WEBHOOKS]
    for name, event in wanted:
        if event not in have:
            ET.SubElement(section, "webhook", {"name": name, "url": "%s/webhook/%s" % (host, name), "event": event})
            have.add(event)
    gateways = _section(root, "gateways")
    context = gateways.find("context")
    if context is None:
        context = ET.Element("context")
        gateways.insert(1 if gateways.find("checkout") is not None else 0, context)
    context.text = host + "/gateway/context"
    return _xml(root)


def mapping_grants(entities_xml):
    """Shopware keeps a many-to-many of a custom entity in an entity of its own, named <entity>_<field>.
    The plugin's code writes it through the mapping definition's repository, so the app must be allowed to."""
    out = []
    for entity in ET.fromstring(entities_xml).findall("entity") if entities_xml else []:
        for field in entity.findall("fields/many-to-many"):
            out += ["%s_%s:%s" % (entity.get("name"), field.get("name"), op) for op in ("read", "create", "delete")]
    return out


def patch_entities(data, ticket):
    root = _tree(data, "entities", "https://raw.githubusercontent.com/shopware/shopware/trunk/src/Core/System/CustomEntity/Xml/entity-1.0.xsd")
    if not any(e.get("name") == ticket for e in root.findall("entity")):
        entity = ET.SubElement(root, "entity", {"name": ticket})
        fields = ET.SubElement(entity, "fields")
        ET.SubElement(fields, "string", {"name": "route", "store-api-aware": "false"})
        ET.SubElement(fields, "json", {"name": "answer", "store-api-aware": "false"})
    return _xml(root)


# -- the host project ---------------------------------------------------------------

def _kit():
    out = {}
    for base, dirs, names in os.walk(KIT):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(names):
            full = os.path.join(base, name)
            rel = os.path.relpath(full, KIT).replace(os.sep, "/")
            with open(full, "rb") as fh:
                out["public/index.php" if rel == "public/index.php" else "runtime/" + rel] = fh.read()
    for name in sorted(os.listdir(WIRE)):
        if name.endswith(".php"):
            with open(os.path.join(WIRE, name), "rb") as fh:
                out["runtime/wire/" + name] = fh.read()
    return out


def _composer(g, app, admin=False):
    comp = g.first("plugin.meta").config if g.first("plugin.meta") else {}
    need = dict((k, v) for k, v in (comp.get("require") or {}).items() if isinstance(v, str))
    version = sw.current()
    line = "~%s" % ".".join(version.split(".")[:3]) if re.match(r"^\d+\.\d+\.\d+", version) else "*"
    need.setdefault("shopware/core", line)
    need.setdefault("shopware/storefront", need["shopware/core"])
    if admin:
        # the administration the plugin's module runs in, as Shopware built it
        need.setdefault("shopware/administration", need["shopware/core"])
    need.setdefault("php", ">=8.2")
    return json.dumps({"name": "zx-host/" + snake(app).replace("_", "-"), "type": "project",
                       "description": "PHP host for the app %s: runs the plugin's own code outside the shop." % app,
                       "require": dict(sorted(need.items())),
                       "config": {"allow-plugins": {"symfony/runtime": True}, "sort-packages": True}},
                      indent=4).encode("utf-8") + b"\n"


DOCKERFILE = b"""# Generated by ZX. The PHP host of the app: the plugin's own code and the runtime that links it to a shop.
FROM php:8.3-cli
RUN apt-get update && apt-get install -y --no-install-recommends git unzip libicu-dev libzip-dev libpng-dev \\
    && docker-php-ext-install intl zip gd pdo_mysql pcntl && rm -rf /var/lib/apt/lists/*
COPY --from=composer:2 /usr/bin/composer /usr/bin/composer
WORKDIR /host
COPY composer.json ./
RUN composer install --no-dev --no-scripts --no-interaction --prefer-dist
COPY . .
# worker processes that each link the plugin once and then serve from memory; scale out with more
# containers behind one address: any worker of any container can take any call
ENV ZX_WORKERS=4
EXPOSE 8000
# APP_SECRET and APP_URL come from the environment.
CMD ["php", "-d", "memory_limit=1G", "runtime/bin/zx", "serve", "0.0.0.0:8000"]
"""


def _readme(app, host, routes, info):
    lines = [
        "# %s: PHP host" % app, "",
        "Generated by `zx host`. This service runs the plugin's own PHP, unchanged (`plugin/`), outside the shop.",
        "What that code asks Shopware for is answered by `runtime/src/Remote`: repositories through the Admin API,",
        "the cart through the Store API, the configuration, the router. The app in `../%s.host-app` is the other half." % app, "",
        "## Run", "",
        "```",
        "composer install",
        "APP_SECRET=... APP_URL=%s php runtime/bin/zx serve 0.0.0.0:8000 --workers=4" % host,
        "```", "",
        "`APP_SECRET` is the secret of the app; a shop signs its registration with it.",
        "`ZX_DEV=1` puts the reason of a failure into the answer and logs every call.",
        "`ZX_DATABASE_URL=mysql://user:password@host:3306/prefix` gives the plugin's SQL a MySQL of the host's own:",
        "one database per app and shop, in which the tables a statement names are mirrored from the shop before it runs.", "",
        "## Look", "",
        "```",
        "php runtime/bin/zx link      # how each service of the plugin was linked: remote, copy, trap",
        "php runtime/bin/zx routes    # the plugin's routes and where they are reached",
        "php runtime/bin/zx shops     # registered shops",
        "php runtime/bin/zx tasks     # run the plugin's scheduled tasks that are due (put this into cron)",
        "php runtime/bin/zx mails <shop-id>           # replay the shop's mails since the last time (tasks does it too)",
        "php runtime/bin/zx run <shop-id> <command>   # one of the plugin's console commands, against a shop",
        "php runtime/bin/zx sql <shop-id> \"SELECT ...\"   # SQL as the plugin's code would run it; several: one transaction",
        "```", "",
        "## Storefront routes", "",
        "| Route | Was | Now |", "|---|---|---|",
    ]
    for r in routes:
        lines.append("| `%s` | `%s %s` | `/storefront/script/%s` |" % (r["name"], "|".join(r["methods"]) or "ANY", r["path"], r["hook"]))
    lines += ["", "## Entities", "",
              "The plugin's tables are custom entities in the shop. The runtime links the two layouts at run time",
              "(`runtime/src/Remote/SchemaLink.php`) from the plugin's definition and the shop's own schema.", ""]
    for old, new in sorted(info["entities"].items()):
        lines.append("- `%s` is `%s`" % (old, new))
    lines += ["", "## What does not cross", "",
              "- SQL. Without `ZX_DATABASE_URL`, `Doctrine\\DBAL\\Connection` is a trap: the service is built, a query raises",
              "  and names itself. With it, SQL reads a copy. A statement that writes to a table of an entity of the plugin",
              "  runs on the copy, and the rows it deleted, added or changed are then written to the shop (inside a",
              "  transaction: when it commits). A statement that writes to a table of Shopware is refused.",
              "- The administration module runs in Shopware's own administration, served by this host in the shop's",
              "  iframe (`/admin/<module>`, `/bundles/...`, `/api/...`). It acts as the app, not as the person in front of it.",
              "- Services of the shop the host has no counterpart for are traps too. `zx link` lists them.",
              "- Subscribers to events that happen inside a request of the shop (page loaded, search result) are not",
              "  called: nothing synchronous reaches the host at that moment.",
              "- Mails. A decorator of Shopware's mail sender and listeners to the events around a mail are run again",
              "  for every mail the shop sent, from the shop's log (`runtime/src/Mails.php`), after the mail left.",
              "  A mail the plugin sends goes out through the shop's mail API.",
              "- Files. A private filesystem of the plugin is a directory per shop under `ZX_FILES` (default `var/files`).",
              "- Templates are rendered in the shop. They get what the controller passed as data, not as objects.",
              "- `create()` does not fail for a row that exists and `update()` creates a missing one (the sync API upserts).", ""]
    return "\n".join(lines).encode("utf-8")


def host_files(g, app, host, ticket, routes, info):
    comp = g.first("plugin.meta").config if g.first("plugin.meta") else {}
    extra = comp.get("extra") if isinstance(comp.get("extra"), dict) else {}
    psr4 = (comp.get("autoload") or {}).get("psr-4") or {}
    res = (g.meta.get("resources") or "src/Resources/").rstrip("/")
    files = _kit()
    for path, data in compile_graph(g).items():
        if not SKIP.search(path):
            files["plugin/" + path] = data
    files["host.json"] = json.dumps({
        "app": app, "url": host, "shopware": sw.current(), "ticket": ticket,
        "plugin": {"class": extra.get("shopware-plugin-class"), "psr4": psr4, "resources": res},
        "entities": info["entities"],
        "admin": {"modules": info["adminModules"]},
    }, indent=2).encode("utf-8") + b"\n"
    files["shop-routes.json"] = json.dumps(sw.symbols().get("routePaths") or {}, indent=0, sort_keys=True).encode("utf-8")
    files["composer.json"] = _composer(g, app, bool(info["adminModules"]))
    files["Dockerfile"] = DOCKERFILE
    files[".dockerignore"] = b"var\nvendor\n"
    files[".gitignore"] = b"/var/\n/vendor/\n"
    files["README.md"] = _readme(app, host, routes, info)
    return files


# -- both halves --------------------------------------------------------------------

# What the shop's ServicePolicy asks of an app before it runs a service of the shop for it: the privilege the
# Admin API asks for the same act. By the service's id or class, the way Shopware names them.
_SERVICE_PRIVILEGES = (
    (re.compile(r"\\System\\SalesChannel\\Context\\\w*SalesChannelContext(Factory|Service)(Interface)?$"), "api_proxy_switch-customer"),
    (re.compile(r"\\Content\\Mail\\Service\\\w*MailService$"), "api_send_email"),
    (re.compile(r"\\Framework\\Adapter\\Cache\\CacheInvalidator$"), "system:clear:cache"),
)


# what the host reads to rebuild an event from its webhook (zx/hostkit/src/Events.php)
EVENT_READS = {
    "checkout.order.placed": ["order:read", "order_line_item:read", "order_customer:read", "currency:read", "language:read", "locale:read",
                              "order_address:read", "country:read", "order_delivery:read", "shipping_method:read",
                              "order_transaction:read", "payment_method:read", "state_machine_state:read", "sales_channel:read"],
}
_EVENT_CLASSES = {"Shopware\\Core\\Checkout\\Cart\\Event\\CheckoutOrderPlacedEvent": "checkout.order.placed"}


def event_privileges(found):
    """The read privileges the host needs to rebuild the events the plugin's subscribers get by webhook."""
    out = []
    for h in (found or {}).get("handlers") or []:
        if h.get("kind") == "event" and h.get("delivery") == "webhook":
            name = _EVENT_CLASSES.get(str(h.get("event") or "").lstrip("\\"), h.get("event"))
            out += [p for p in EVENT_READS.get(name, []) if p not in out]
    return out


def service_privileges(services):
    """The privileges the shop services an app names need (Zx\\Bus\\ServicePolicy::PRIVILEGE)."""
    out = []
    for name in services or ():
        for rx, privilege in _SERVICE_PRIVILEGES:
            if rx.search(str(name)) and privilege not in out:
                out.append(privilege)
    return out


def settle(g, plan, found, info):
    """The plan of the app projection, settled for the host: a capability whose code the host runs is
    no longer work to do. -> (plan, the events the plugin's handlers receive in the host).

    A class of the plugin is carried when it has handlers and every one is reached: through a bus hook
    in the request (event, cart, decorator, route, Twig, tagged service), or by the host itself (a
    scheduled task or a command, `zx tasks` and `zx run`; what the logic graph places in the host, such
    as a decorator of the plugin's own service), or as a webhook. A migration runs in the host's database on
    activation and update. A built administration bundle is loaded by the shop's administration from the
    host, overrides included. What has no handler there (an entity extension of a core entity, an
    administration that is only source, a file ZX did not understand) keeps its verdict."""
    hooked = set(h.get("handler") for h in (found or {}).get("hooks") or [])
    unserved = set(u.get("handler") for u in (found or {}).get("unserved") or [] if not u.get("servedBy"))
    by_class = {}
    for h in (found or {}).get("handlers") or []:
        by_class.setdefault(h.get("class"), []).append(h)

    decorating = set(h.get("class") for h in (found or {}).get("hooks") or [] if h.get("hook") == "service.decorate")

    def reached(h):
        # a bus hook calls it, the host runs it itself (logic placed it there), or a webhook brings its event;
        # a decorator the bus puts in place answers the shop for the decorated service: its other methods are
        # the plugin's own calls, in the host
        return h.get("id") not in unserved and (h.get("id") in hooked or h.get("placement") == "host"
                                                or h.get("kind") in ("job", "command") or h.get("delivery") == "webhook"
                                                or (h.get("kind") == "decorator" and h.get("class") in decorating))

    by_node = dict((n.id, n) for n in g.nodes.values())
    events, out = set(), []
    for p in plan:
        p, node = dict(p), by_node.get(p["node"])
        if node is not None and p["verdict"] in ("manual", "blocked"):
            handlers = by_class.get(node.config.get("class")) or []
            if node.kind == "php.migration":
                p["verdict"], p["target"] = "remote", "PHP host"
                p["why"] = ("Runs as written in the host's database when the app is activated or updated; rows and "
                            "columns it writes into tables of Shopware are made in the shop as the app.")
            elif node.kind == "admin.bundle" and ((info.get("assets") or {}).get("admin") or {}).get("built"):
                p["verdict"], p["target"] = "remote", "PHP host"
                p["why"] = ("The shop's administration loads the plugin's built bundle from the host, as a plugin's: "
                            "its modules, menu entries and component overrides.")
            elif node.kind == "admin.bundle":
                p["why"] += (" With its host, the shop's administration would load the plugin's built bundle, overrides "
                             "included; this package holds its source only (tools/build_plugin_js.sh builds it).")
            elif node.kind.startswith("php.") and handlers and all(reached(h) for h in handlers):
                p["verdict"], p["target"] = "remote", "PHP host"
                p["why"] = "Runs unchanged in the PHP host: %s." % ", ".join(sorted(set(
                    "%d %s handler(s)" % (sum(1 for x in handlers if x.get("kind") == k), k) for k in set(x.get("kind") for x in handlers))))
                events.update(e.split(":", 2)[2] for e in node.effects if e.startswith("event:subscribe:"))
        if node is not None and node.kind == "magento.module":
            p["target"] = "PHP host"
            p["why"] = ("The Magento 2 module runs unchanged in the PHP host, on the Magento runtime; the bridge's "
                        "processor, validator and subscriber call its collectors, observers and plugins there.")
        if node is not None and node.kind == "port.bridge":
            p["target"] = "PHP host"
            p["why"] = ("The port contract and the manifest of the carried extensions: the bridge's processor, validator "
                        "and subscribers load each platform's runtime once, with all of its extensions, in the PHP host.")
        if node is not None and node.kind == "wordpress.extension":
            p["target"] = "PHP host"
            p["why"] = ("The WooCommerce extension runs unchanged in the PHP host, on the WordPress runtime; the bridge's "
                        "processor, validator and subscriber fire its hooks there.")
        out.append(p)
    return out, sorted(events)


def build(g, host, secret=None, grants=(), admin=None, *, stamp=None):
    """-> (app files, host files, plan, info). The app is read back by ZX before it is returned.
    `admin` is the address a browser reaches the host at, where it is not `host`."""
    host = host.rstrip("/")
    app_graph, plan, contract = project(g, host)
    name = app_graph.meta["name"]
    routes = storefront_routes(g)
    ticket = ticket_entity(name)
    renamed, _ = entity_renames(g)
    files = dict(compile_graph(app_graph))
    carried_base = "Resources/views/storefront/base.html.twig" in files
    bridge = bridge_files(name, routes, ticket)
    if carried_base and bridge:
        # The plugin extends the base layout itself: its file stays, and gains the bridge.
        own = files["Resources/views/storefront/base.html.twig"].decode("utf-8", "replace")
        ours = bridge["Resources/views/storefront/base.html.twig"].decode("utf-8")
        block = ours[ours.index("{% block base_body_script %}"):]
        bridge["Resources/views/storefront/base.html.twig"] = _into_block(own, "base_body_script", block).encode("utf-8")
    files.update(bridge)
    source = compile_graph(g)
    res = (g.meta.get("resources") or "src/Resources/").rstrip("/")
    inferred = (reads(g, source) + service_reads(source) + mapping_grants(files.get("Resources/entities.xml")) + admin_reads(source, res) + sql_reads(source)
                + migration_writes(source) + route_acl(g))
    mails, webhooks = mail_part(source), []
    if mails["replay"]:
        # the webhook says that a mail left; what it was is in the shop's log
        inferred += list(MAIL_GRANTS)
        webhooks.append(("zx-mail-sent", "mail.sent"))
    if mails["sends"]:
        inferred.append("api_send_email")
    files["manifest.xml"] = patch_manifest(files["manifest.xml"], host, ticket, secret, inferred + list(grants), admin, webhooks, stamp=stamp)
    files["Resources/entities.xml"] = patch_entities(files.get("Resources/entities.xml"), ticket)
    files["manifest.xml"] = port_custom_fields(files["manifest.xml"], source)

    by_node = dict((n.id, n) for n in g.nodes.values())
    hosted = set(r["class"] for r in routes)
    for p in plan:
        node = by_node.get(p["node"])
        if node is None or p["verdict"] not in ("manual", "remote"):
            continue
        if node.kind == "php.controller" and node.config.get("class") in hosted:
            mine = [r for r in routes if r["class"] == node.config.get("class")]
            other = len(node.config.get("routes") or []) - len(mine)
            p["verdict"], p["target"] = ("partial" if other else "remote"), "PHP host"
            p["why"] = ("Runs unchanged in the PHP host. %d storefront route(s) are reached through the context "
                        "gateway: %s.%s" % (len(mine), ", ".join("/storefront/script/" + r["hook"] for r in mine),
                                            " %d route(s) of another scope are not served yet." % other if other else ""))
        elif p["verdict"] == "remote" and node.kind.startswith("php."):
            p["target"] = "PHP host"
            p["why"] = "Runs unchanged in the PHP host. " + p["why"]
    info = {"app": name, "host": host, "ticket": ticket, "routes": routes, "entities": renamed,
            "reads": inferred, "contract": contract, "adminModules": admin_modules(source, res),
            "assets": assets(source, res, name), "mails": mails}
    back = decompile(dict(files), name, "")          # the app as ZX reads it: the rules apply to the bridge too
    info["diagnostics"] = [d for d in back.diagnostics if d.get("level") in ("error", "warning")]
    built = info["assets"]
    if info["adminModules"] and not built["admin"]["built"]:
        info["diagnostics"].append({"level": "warning", "code": "ZX_HOST_ADMIN_NOT_BUILT", "message":
            "The plugin's administration is there as source only. The host serves the built bundle "
            "(%s/public/administration). tools/build_plugin_js.sh builds it with Shopware's own build; run zx host "
            "again after it." % res})
    if built["storefront"]["source"] and not built["storefront"]["built"]:
        info["diagnostics"].append({"level": "warning", "code": "ZX_HOST_STOREFRONT_NOT_BUILT", "message":
            "The plugin's storefront JavaScript is there as source only. A shop that cannot build needs the "
            "built file in the app (Resources/app/storefront/dist). tools/build_plugin_js.sh builds it with "
            "Shopware's own build; run zx host again after it."})
    return files, host_files(g, name, host, ticket, routes, info), plan, info
