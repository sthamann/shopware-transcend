"""TRANSCEND port: one schema for every shop system an extension comes from.

Every platform adapter (zx/platforms.py) says what a package of its platform is in the same terms, the port
descriptor (schema transcend.port/1):

  id, platform, title, version     the extension
  places                           where its code acts in the shop, in one vocabulary (PLACES): cart.totals,
                                   cart.check, cart.payment, cart.shipping, product.quantity, order.placed,
                                   checkout.fields, settings, and the places only a Shopware package has
  hooks                            each hook, event, collector or class of it with its place (or none)
  notCarried                       what has no place in the shop, each with the reason
  settings                         its configuration in the neutral surface model (zx/surfaces.py)

A platform whose code runs in a runtime of its own API (WooCommerce: zx/wpkit, Magento 2: zx/mgkit) also
brings an extension for the bridge: its files, the runtime class that implements the contract
(zx/portkit/Port.php, interface Zx\\Port\\Platform) and its configuration. `bridge()` makes one Shopware
plugin of one or many such extensions, of one platform or of several: the same four services
(zx/portkit/Bridge.php) carry every platform, each runtime is loaded once with all of its extensions.

A new shop system is: detect + descriptor in zx/platforms.py, a runtime that implements Zx\\Port\\Platform,
and an `extension()` that packs it. Nothing in the bridge changes.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import xml.etree.ElementTree as ET

SCHEMA = "transcend.port/1"
KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "portkit")
KIT_FILES = ("Port.php", "Shop.php", "Bridge.php", "Fields.php")

# place -> (the bridge service that carries it, or None; what happens there in the shop)
PLACES = {
    "cart.totals": ("Totals", "a cart processor: every line an extension adds (a fee, a surcharge, a discount, a gift) is a line item of type zx-port"),
    "cart.check": ("Check", "a cart validator: every message is a cart error, an error blocks the order"),
    "cart.payment": ("Check", "the payment methods an extension leaves: one it removes is blocked, the shop switches to another"),
    "cart.shipping": ("Check", "the shipping methods an extension leaves: one it removes is blocked, the shop switches to another"),
    "product.quantity": ("Quantity", "when the shop loads a product: its minimum, maximum and steps of purchase"),
    "order.placed": ("OrderPlaced", "when the order is placed: what the extension sets and notes is the order's custom field named after it (its id, lower case: {data, comments})"),
    "checkout.fields": (None, "the customer's comment is the order's comment; other checkout fields are the order's custom fields (zx_checkout)"),
    "settings": (None, "the plugin's configuration in the shop"),
    "boot": (None, "run once when the runtime loads the extension"),
    "internal": (None, "inside the extension or the runtime: applied wherever its carried code calls it"),
    # a Shopware package's own places: its code is native, these are what it is
    "storefront.route": (None, "a storefront or Store API route"),
    "admin": (None, "the administration"),
    "storefront.template": (None, "a storefront template or asset"),
    "mail": (None, "a mail template"),
    "scheduled": (None, "a scheduled task or message handler"),
    "api": (None, "an Admin API route or command"),
    "entity": (None, "an entity, its definition, extension or migration"),
    "rule": (None, "a rule of the rule builder"),
    "payment.handler": (None, "a payment handler"),
    "flow.action": (None, "a flow builder action"),
    "event": (None, "a subscriber of another event"),
    "cms": (None, "a CMS element"),
}

# each platform's own place names -> the port's
LOCAL = {
    "woocommerce": {"cart": "cart.totals", "check": "cart.check", "payment": "cart.payment", "shipping": "cart.shipping",
                    "quantity": "product.quantity", "order": "order.placed", "boot": "boot", "settings": "settings", "internal": "internal"},
    "magento2": {"cart": "cart.totals", "check": "cart.check", "payment": "cart.payment", "shipping": "cart.shipping",
                 "order": "order.placed", "fields": "checkout.fields", "inside": "internal", "rules": "cart.totals"},
}

# a Shopware package's roles (zx/decompile.py) -> places
SHOPWARE_ROLES = {
    "cart-processor": "cart.totals", "payment-handler": "payment.handler", "flow-action": "flow.action", "rule": "rule",
    "cms-resolver": "cms", "twig-extension": "storefront.template", "controller": "storefront.route", "scheduled-task": "scheduled",
    "task-handler": "scheduled", "message-handler": "scheduled", "command": "api", "entity-definition": "entity",
    "entity-extension": "entity", "migration": "entity", "entity-translation": "entity", "entity-mapping": "entity",
}
SHOPWARE_EVENTS = {"checkout.order.placed": "order.placed", "sales_channel.product.loaded": "product.quantity"}

SERVICES = {
    "Totals": ("shopware.cart.processor", ["Shopware\\Core\\Checkout\\Cart\\Price\\QuantityPriceCalculator",
                                           "Shopware\\Core\\Checkout\\Cart\\Tax\\PercentageTaxRuleBuilder"]),
    "Check": ("shopware.cart.validator", []),
    "Quantity": ("kernel.event_subscriber", []),
    "OrderPlaced": ("kernel.event_subscriber", ["order.repository"]),
}
REPOS = (("payment", "payment_method.repository"), ("shipping", "shipping_method.repository"),
         ("country", "country.repository"), ("product", "product.repository"))


def canonical(platform, place):
    return LOCAL.get(platform, {}).get(place, place if place in PLACES else None)


CHECKOUT_SET = "zx_checkout"


def _snake(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")


def checkout_set(plugin):
    """The order's custom field set of a bridge plugin's checkout fields (zx/portkit/Fields.php)."""
    return CHECKOUT_SET + "_" + _snake(plugin)


def checkout_field(plugin, key):
    """The order's custom field of a checkout field: unique per plugin (a custom field's name is the shop's,
    one for all of its extensions); Fields::of reads the key after the "__"."""
    return checkout_set(plugin) + "__" + _snake(key)


def descriptor(platform, ident, title, version, hooks, not_carried, settings=None, checkout=None):
    """The port descriptor of a package. hooks: [{name, kind, place (the platform's own or the port's), note, at?}].
    checkout: the fields it adds to the checkout [{key, kind: comment|field, type}]: a comment is the shop's customer
    comment, a field the order's custom field checkout_field(key)."""
    rows = []
    for h in hooks:
        rows.append(dict(h, place=canonical(platform, h.get("place")) if h.get("place") else None))
    places = sorted({h["place"] for h in rows if h["place"] and h["place"] not in ("internal", "boot")})
    return {"schema": SCHEMA, "platform": platform, "id": ident, "title": title, "version": version,
            "places": places, "hooks": rows, "notCarried": list(not_carried), "settings": settings or [],
            "checkoutFields": [dict(f) for f in checkout or []]}


APP_KINDS = {"app.payment-method": "payment.handler", "app.shipping-method": "cart.shipping", "app.tax-provider": "cart.totals",
             "app.rule-condition": "rule", "app.flow-action": "flow.action", "app.flow-trigger": "flow.action", "app.cms-block": "cms",
             "app.custom-field-set": "entity", "app.custom-entity": "entity", "app.action-button": "admin", "app.admin-module": "admin",
             "app.main-module": "admin", "app.entity-admin-ui": "admin", "app.document-type": "mail", "app.mcp-tool": "api"}
SCRIPT_HOOKS = {"cart": "cart.totals", "rule-conditions": "rule", "product-page-loaded": "storefront.route"}


def shopware_descriptor(g):
    """A Shopware package's descriptor, from its capability graph: its code is native, its roles are its places."""
    hooks = []
    for n in g.nodes.values():
        k, cfg = n.kind, n.config or {}
        events = [e.split(":", 2)[2] for e in n.effects if e.startswith("event:subscribe:")]
        if k in ("php.subscriber", "app.webhook"):
            for ev in events:
                hooks.append({"name": ev, "kind": "event", "place": SHOPWARE_EVENTS.get(ev, "event"), "class": cfg.get("class")})
        elif k.startswith("php.") and SHOPWARE_ROLES.get(k[4:]):
            hooks.append({"name": cfg.get("class") or n.id, "kind": k[4:], "place": SHOPWARE_ROLES[k[4:]]})
        elif k == "app.script" and cfg.get("hook") not in (None, "include"):
            hooks.append({"name": cfg.get("file"), "kind": "app script", "place": SCRIPT_HOOKS.get(cfg["hook"], "storefront.route")})
        elif k in APP_KINDS:
            hooks.append({"name": n.id, "kind": k, "place": APP_KINDS[k]})
        elif k.startswith("admin."):
            hooks.append({"name": n.id, "kind": k, "place": "admin"})
        elif k.startswith(("storefront.", "theme.")):
            hooks.append({"name": n.id, "kind": k, "place": "storefront.template"})
        elif k.startswith("mail."):
            hooks.append({"name": n.id, "kind": k, "place": "mail"})
        elif k == "config.card":
            hooks.append({"name": n.id, "kind": k, "place": "settings"})
    meta = g.meta
    kind = meta.get("origin") or "shopware-plugin"
    return {"schema": SCHEMA, "platform": kind, "id": meta.get("name") or "", "title": meta.get("name") or "",
            "version": meta.get("version"), "places": sorted({h["place"] for h in hooks}), "hooks": hooks,
            "notCarried": [{"kind": "residual", "name": n.id, "why": "not understood by the decompiler; carried byte for byte"}
                           for n in g.nodes.values() if n.kind == "residual"],
            "settings": []}


def validate(d):
    """-> list of problems of a descriptor (empty: valid)."""
    out = []
    for k in ("schema", "platform", "id", "places", "hooks", "notCarried"):
        if k not in d:
            out.append("missing %s" % k)
    if d.get("schema") != SCHEMA:
        out.append("schema is %r, not %s" % (d.get("schema"), SCHEMA))
    for p in d.get("places") or []:
        if p not in PLACES:
            out.append("unknown place %s" % p)
    for h in d.get("hooks") or []:
        if h.get("place") and h["place"] not in PLACES:
            out.append("hook %s: unknown place %s" % (h.get("name"), h["place"]))
    for n in d.get("notCarried") or []:
        if not n.get("why"):
            out.append("not carried %s without a reason" % n.get("name"))
    return out


def studly(text):
    return "".join(w[:1].upper() + w[1:] for w in re.split(r"[^0-9A-Za-z]+", text) if w)


def _xml(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def prefixed(prefix, key):
    """A configuration key of an extension in a bundle: x<i> and the key, capitalised (Shopware's config.xml
    accepts names of letters and digits only, [a-zA-Z][a-zA-Z0-9]*). Zx\\Port\\Port::boot reads them the same way."""
    return key if not prefix else prefix + key[:1].upper() + key[1:]


def _config(exts, bundle):
    """config.xml of the plugin: each extension's cards; in a bundle its fields are prefixed and it has a switch."""
    if not bundle:
        return exts[0].get("configXml")
    cards = []
    for ext in exts:
        prefix = ext["configPrefix"]
        rows = ['        <input-field type="bool">\n            <name>%sActive</name>\n            <label>%s: active</label>\n'
                '            <helpText>Switches %s of this bundle on or off.</helpText>\n            <defaultValue>true</defaultValue>\n'
                '        </input-field>' % (prefix, _xml(ext["title"]), _xml(ext["title"]))]
        first = True
        xml = ext.get("configXml")
        root = ET.fromstring(xml) if xml else None
        for card in (root.findall("card") if root is not None else []):
            title = card.findtext("title") or "Settings"
            for el in list(card):
                if el.tag == "title":
                    continue
                name = el.find("name")
                if name is not None:
                    name.text = prefixed(prefix, name.text or "")
                rows.append("        " + ET.tostring(el, encoding="unicode").strip())
            cards.append("    <card>\n        <title>%s: %s</title>\n%s\n    </card>" % (_xml(ext["title"]), _xml(title), "\n".join(rows)))
            rows, first = [], False
        if first:
            cards.append("    <card>\n        <title>%s</title>\n%s\n    </card>" % (_xml(ext["title"]), "\n".join(rows)))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
            '        xsi:noNamespaceSchemaLocation="https://raw.githubusercontent.com/shopware/shopware/trunk/src/Core/System/SystemConfig/Schema/config.xsd">\n'
            + "\n".join(cards) + "\n</config>\n").encode("utf-8")


def _service(ns, svc):
    tag, args = SERVICES[svc]
    lines = ['        <service id="%s\\Bridge\\%s">' % (ns, svc),
             '            <argument type="service" id="Shopware\\Core\\System\\SystemConfig\\SystemConfigService"/>']
    lines += ['            <argument type="service" id="%s"/>' % a for a in args]
    lines.append('            <argument type="collection">')
    lines += ['                <argument key="%s" type="service" id="%s" on-invalid="null"/>' % (k, sid) for k, sid in REPOS]
    lines.append('            </argument>')
    lines.append('            <tag name="%s"%s/>' % (tag, ' priority="4000"' if tag == "shopware.cart.processor" else ""))
    lines.append('        </service>')
    return "\n".join(lines)


# What each service is to the shop, written out in the plugin's own class: its interface, its events and the
# method the shop calls, each handing on to the contract (port/kit/Bridge.php). The shop needs none of it (the
# parent has it); a reader of the plugin, TRANSCEND's own analysis among them, sees where it acts without
# following the parent into port/kit.
_BRIDGE_USES = {
    "Totals": ["Shopware\\Core\\Checkout\\Cart\\Cart", "Shopware\\Core\\Checkout\\Cart\\CartBehavior",
               "Shopware\\Core\\Checkout\\Cart\\CartProcessorInterface", "Shopware\\Core\\Checkout\\Cart\\LineItem\\CartDataCollection",
               "Shopware\\Core\\System\\SalesChannel\\SalesChannelContext"],
    "Check": ["Shopware\\Core\\Checkout\\Cart\\Cart", "Shopware\\Core\\Checkout\\Cart\\CartValidatorInterface",
              "Shopware\\Core\\Checkout\\Cart\\Error\\ErrorCollection", "Shopware\\Core\\System\\SalesChannel\\SalesChannelContext"],
    "Quantity": ["Shopware\\Core\\System\\SalesChannel\\Entity\\SalesChannelEntityLoadedEvent",
                 "Symfony\\Component\\EventDispatcher\\EventSubscriberInterface"],
    "OrderPlaced": ["Shopware\\Core\\Checkout\\Cart\\Event\\CheckoutOrderPlacedEvent",
                    "Symfony\\Component\\EventDispatcher\\EventSubscriberInterface"],
}
_BRIDGE_BODY = {
    "Totals": ("CartProcessorInterface",
               "    public function process(CartDataCollection $data, Cart $original, Cart $toCalculate, SalesChannelContext $context, CartBehavior $behavior): void\n"
               "    {\n        parent::process($data, $original, $toCalculate, $context, $behavior);\n    }\n"),
    "Check": ("CartValidatorInterface",
              "    public function validate(Cart $cart, ErrorCollection $errors, SalesChannelContext $context): void\n"
              "    {\n        parent::validate($cart, $errors, $context);\n    }\n"),
    "Quantity": ("EventSubscriberInterface",
                 "    public static function getSubscribedEvents(): array\n"
                 "    {\n        return ['sales_channel.product.loaded' => 'onProductsLoaded'];\n    }\n\n"
                 "    public function onProductsLoaded(SalesChannelEntityLoadedEvent $event): void\n"
                 "    {\n        parent::onProductsLoaded($event);\n    }\n"),
    "OrderPlaced": ("EventSubscriberInterface",
                    "    public static function getSubscribedEvents(): array\n"
                    "    {\n        return [CheckoutOrderPlacedEvent::class => 'onOrderPlaced'];\n    }\n\n"
                    "    public function onOrderPlaced(CheckoutOrderPlacedEvent $event): void\n"
                    "    {\n        parent::onOrderPlaced($event);\n    }\n"),
}


def _bridge_class(ns, svc):
    iface, body = _BRIDGE_BODY[svc]
    uses = "".join("use %s;\n" % u for u in _BRIDGE_USES[svc])
    return ("<?php declare(strict_types=1);\n\nnamespace %s\\Bridge;\n\n%s\n"
            "require_once \\dirname(__DIR__, 2) . '/port/kit/Bridge.php';\n\n"
            "/** %s of the port contract (port/kit/Bridge.php) for this plugin's extensions (port/ports.json). */\n"
            "class %s extends \\Zx\\Port\\Bridge\\%s implements %s\n{\n%s}\n" % (ns, uses, svc, svc, svc, iface, body)).encode("utf-8")


def bridge(exts, name=None, title=None, kits=None):
    """-> (name, files) of the Shopware plugin that carries one or many extensions (each from extension() of its
    platform's module). kits: platform -> callable(exts of that platform) -> {path under port/: bytes}, the runtime."""
    bundle = len(exts) > 1
    if not exts:
        raise ValueError("no extension")
    ids = [e["id"] for e in exts]
    if len(set(ids)) != len(ids):
        raise ValueError("two extensions with one id: %s" % ", ".join(sorted({i for i in ids if ids.count(i) > 1})))
    if name is None:
        name = exts[0]["name"] if not bundle else "Port" + hashlib.sha1("|".join(sorted(ids)).encode()).hexdigest()[:8].upper()
    ns = (exts[0]["ns"] if not bundle else "Port\\" + name)
    title = title or (exts[0]["title"] if not bundle else "%s (%d extensions)" % (name, len(exts)))
    out = {}
    manifest = {"schema": SCHEMA, "plugin": name, "title": title, "extensions": []}
    for i, ext in enumerate(exts):
        ext["configPrefix"] = "" if not bundle else "x%d" % (i + 1)
        for path, data in ext["files"].items():
            out["port/" + path] = data
        manifest["extensions"].append({
            "id": ext["id"], "platform": ext["platform"], "title": ext["title"], "version": ext.get("version"),
            "dir": ext["dir"], "runtime": ext.get("runtime"), "configPrefix": ext["configPrefix"], "switch": bundle,
            "places": ext["descriptor"]["places"], "report": ext.get("report"),
            "checkoutFields": ext["descriptor"].get("checkoutFields", [])})
        out["port/%s/descriptor.json" % ext["dir"]] = (json.dumps(ext["descriptor"], indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    by_platform = {}
    for ext in exts:
        by_platform.setdefault(ext["platform"], []).append(ext)
    for platform, group in sorted(by_platform.items()):
        kit = (kits or {}).get(platform)
        if kit and any(e.get("runtime") for e in group):
            for path, data in kit(group).items():
                out["port/" + path] = data
    for f in KIT_FILES:
        with open(os.path.join(KIT, f), "rb") as fh:
            out["port/kit/" + f] = fh.read()
    manifest["checkoutFields"] = checkout_fields(manifest)
    out["port/ports.json"] = (json.dumps(manifest, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    places = {p for e in exts if e.get("runtime") for p in e["descriptor"]["places"]}
    services = []
    for svc in ("Totals", "Check", "Quantity", "OrderPlaced"):
        if any(PLACES[p][0] == svc for p in places if p in PLACES):
            out["src/Bridge/%s.php" % svc] = _bridge_class(ns, svc)
            services.append(_service(ns, svc))
    out["src/Resources/config/services.xml"] = ('<?xml version="1.0" ?>\n<container xmlns="http://symfony.com/schema/dic/services"\n'
                                                '           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
                                                '           xsi:schemaLocation="http://symfony.com/schema/dic/services http://symfony.com/schema/dic/services/services-1.0.xsd">\n'
                                                '    <services>\n%s\n    </services>\n</container>\n' % "\n".join(services)).encode("utf-8")
    xml = _config(exts, bundle)
    if xml:
        out["src/Resources/config/config.xml"] = xml if isinstance(xml, bytes) else xml.encode("utf-8")
    for locale in ("en-GB", "de-DE"):
        out["src/Resources/snippet/%s/zx-port.%s.json" % (locale.replace("-", "_"), locale)] = (
            json.dumps({"checkout": {"zx-port": "%message%"}}, indent=4) + "\n").encode("utf-8")
    first = exts[0]
    lic = first.get("license")
    out["composer.json"] = (json.dumps({
        "name": first["package"] if not bundle else "zx-port/" + re.sub(r"[^a-z0-9-]+", "-", name.lower()),
        "description": (first.get("description") or title)[:240] if not bundle else
        ("%s: %s, carried by TRANSCEND" % (title, ", ".join(e["title"] for e in exts)))[:240],
        "version": (first.get("version") or "1.0.0") if not bundle else "1.0.0",
        "type": "shopware-platform-plugin",
        "license": (lic[0] if isinstance(lic, list) and lic else (lic or "proprietary")) if not bundle else "proprietary",
        "require": {"shopware/core": "~6.6.0 || ~6.7.0"},
        "extra": {"shopware-plugin-class": ns + "\\" + name, "label": {"en-GB": title, "de-DE": title},
                  "zx-origin": first["origin"] if not bundle else {"kind": "transcend-port", "schema": SCHEMA,
                                                                   "extensions": [dict(e["origin"], id=e["id"]) for e in exts]}},
        "autoload": {"psr-4": {ns + "\\": "src/"}},
    }, indent=4, ensure_ascii=False) + "\n").encode("utf-8")
    fields = manifest["checkoutFields"]
    what = (first["platform_label"] if not bundle else "a bundle of %d extensions (%s)" % (len(exts), ", ".join(sorted({e["platform_label"] for e in exts}))))
    out["src/%s.php" % name] = ("<?php declare(strict_types=1);\n\nnamespace %s;\n\nuse Shopware\\Core\\Framework\\Plugin;\n\n"
                                "/**\n * %s, %s, carried by TRANSCEND: the extensions' own PHP is in port/, unchanged;\n"
                                " * port/ports.json lists them (schema %s), src/Bridge carries them into the shop.\n */\n"
                                "class %s extends Plugin\n{\n%s}\n" % (ns, title.replace("*/", ""), what, SCHEMA, name, _lifecycle(fields))).encode("utf-8")
    return name, out


def checkout_fields(m):
    """The order custom fields of a port manifest's checkout fields: [{name, key, type, ports}], one per name."""
    out = {}
    for e in (m or {}).get("extensions", []):
        for f in e.get("checkoutFields") or []:
            if f.get("kind") != "field":
                continue
            name = checkout_field(m["plugin"], f["key"])
            row = out.setdefault(name, {"name": name, "set": checkout_set(m["plugin"]), "key": f["key"], "type": f.get("type") or "text", "ports": []})
            row["ports"].append(e["id"])
    return list(out.values())


LIFECYCLE = """    /** The checkout's fields of the carried extensions: order custom fields (zx/portkit/Fields.php). */
    public function install(\\Shopware\\Core\\Framework\\Plugin\\Context\\InstallContext $context): void
    {
        $this->checkoutFields($context->getContext());
    }

    public function update(\\Shopware\\Core\\Framework\\Plugin\\Context\\UpdateContext $context): void
    {
        $this->checkoutFields($context->getContext());
    }

    private function checkoutFields(\\Shopware\\Core\\Framework\\Context $context): void
    {
        require_once \\dirname(__DIR__) . '/port/kit/Fields.php';
        $fields = json_decode((string) file_get_contents(\\dirname(__DIR__) . '/port/ports.json'), true)['checkoutFields'] ?? [];
        \\Zx\\Port\\Fields::install($this->container->get('custom_field_set.repository'), $this->container->get('custom_field.repository'), $fields, $context);
    }
"""


def _lifecycle(fields):
    return LIFECYCLE.replace("\\\\", "\\") if fields else ""


def manifest(files):
    """The port manifest of a bridge plugin's files, or None."""
    raw = files.get("port/ports.json")
    return json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw) if raw else None


def origin(files):
    """meta.from of a bridge plugin: the platform its extensions come from (several: transcend-port), or None."""
    m = manifest(files)
    if not m:
        return None
    kinds = {e["platform"] for e in m.get("extensions", [])}
    return {"woocommerce": "woocommerce-plugin", "magento2": "magento2-module"}.get(next(iter(kinds)), "transcend-port") if len(kinds) == 1 else "transcend-port"


def report(files, ext):
    """An extension's own report (what its platform's adapter read), from a bridge plugin's files."""
    raw = files.get("port/%s/report.json" % ext["dir"])
    return json.loads(raw.decode("utf-8")) if raw else {}
