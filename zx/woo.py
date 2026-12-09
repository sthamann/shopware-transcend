"""WooCommerce extensions into the same format as Shopware plugins.

A WooCommerce extension is a WordPress plugin: PHP that registers callbacks on hooks (`add_action`,
`add_filter`) and calls WordPress and WooCommerce functions. `zx` reads it (never runs it) and writes a
Shopware plugin around it, the bridge:

    wordpress/plugin/      the extension, byte for byte
    wordpress/runtime/     the WordPress and WooCommerce API the extension calls (zx/wpkit)
    wordpress/options.json the extension's options, read from its settings: the shop's configuration
    src/Bridge/*.php       a cart processor, a cart validator, an order subscriber: each fires the
                           WooCommerce hooks of its place in the shop, on WooCommerce objects over the
                           shop's own (WC_Cart over the cart, WC_Order over the placed order)

From there it is a Shopware plugin like any: `zx host` runs it in a host next to the shop, the bus
carries the shop's objects to it at those places, and the Lean document states what it does. Every
hook the extension registers is placed or named as not carried, with the reason; every WordPress
function or class it calls that the runtime does not define is named before anything runs.
"""

import json
import os
import re

KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wpkit")

# hook -> (place in the shop, what the bridge does there)
PLACES = {
    "woocommerce_before_calculate_totals": ("cart", "fired by the cart processor before the fees"),
    "woocommerce_cart_calculate_fees": ("cart", "fired by the cart processor; each fee becomes a line item of the shop"),
    "woocommerce_after_calculate_totals": ("cart", "fired by the cart processor after the fees"),
    "woocommerce_check_cart_items": ("check", "fired by the cart validator; each wc_add_notice() becomes a cart error"),
    "woocommerce_new_order": ("order", "fired when the shop's order is placed (checkout.order.placed)"),
    "woocommerce_checkout_order_created": ("order", "fired when the shop's order is placed (checkout.order.placed)"),
    "woocommerce_checkout_order_processed": ("order", "fired when the shop's order is placed (checkout.order.placed)"),
}
BOOT = {"plugins_loaded", "after_setup_theme", "init", "woocommerce_loaded", "woocommerce_init", "wp_loaded"}
SETTINGS = re.compile(r"^woocommerce_(get_sections_|get_settings_|settings_tabs_array$|settings_|update_options_|admin_field_)")
INTERNAL = {"gettext", "gettext_with_context", "ngettext"}
# what a hook that is not carried is, for the reason given
NOT_CARRIED = [
    (re.compile(r"^woocommerce_email|^woocommerce_order_details|_email_"), "a WooCommerce mail or its template; the shop sends its own mails (Settings > Email templates)"),
    (re.compile(r"^(admin_|woocommerce_admin_|manage_|add_meta_boxes|save_post|woocommerce_product_options|woocommerce_process_product)"), "wp-admin; the shop's administration has its own pages"),
    (re.compile(r"^(wp_enqueue_scripts|wp_head|wp_footer|woocommerce_(before|after)_|woocommerce_(single_product|cart|checkout|review_order|shop_loop|mini_cart)_)"), "a storefront template or asset hook; the shop renders Twig templates (not carried yet)"),
    (re.compile(r"^woocommerce_(add_to_cart_validation|update_cart_validation|add_cart_item|add_cart_item_data|get_item_data|cart_item_)"), "a cart item hook (not carried yet)"),
    (re.compile(r"^woocommerce_(product_get_|product_variation_get_|get_price|variation_prices)"), "a product price filter (not carried yet)"),
    (re.compile(r"^woocommerce_(payment_gateways|shipping_methods|package_rates)"), "a payment or shipping method (not carried yet)"),
    (re.compile(r"^(rest_api_init|woocommerce_rest_|wp_ajax_)"), "a REST or AJAX endpoint (not carried yet)"),
    (re.compile(r"^woocommerce_order_status_|^woocommerce_payment_complete"), "an order status change (not carried yet)"),
]

_HEADER = re.compile(r"^[ \t/*#@]*([A-Za-z][A-Za-z ]+?):\s*(.+?)\s*$", re.M)
_STR = r"""(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")"""
_REGISTER = re.compile(r"\badd_(action|filter)\s*\(\s*" + _STR + r"\s*,", re.S)
_FIRE = re.compile(r"\b(do_action|apply_filters)(?:_ref_array)?\s*\(\s*" + _STR)
_OPTION = re.compile(r"\bget_option\s*\(\s*" + _STR + r"\s*(?:,\s*([^()]*?|\w+\([^()]*\)))?\s*\)")
_CALL = re.compile(r"(?<![\w$>:\\])([A-Za-z_]\w*)\s*\(")
_NEW = re.compile(r"\b(?:new|instanceof)\s+\\?([A-Za-z_]\w*)|\b([A-Z]\w*)::")
_DEFINED_FN = re.compile(r"\bfunction\s+&?\s*([A-Za-z_]\w*)\s*\(")
_DEFINED_CLASS = re.compile(r"\b(?:class|interface|trait|enum)\s+([A-Za-z_]\w*)")
_KEYWORDS = {"if", "elseif", "while", "for", "foreach", "switch", "match", "return", "array", "list", "isset", "unset",
             "empty", "function", "fn", "echo", "print", "require", "require_once", "include", "include_once", "and", "or",
             "not", "new", "catch", "exit", "die", "declare", "use", "static", "self", "parent", "clone", "eval", "defined",
             "define", "instanceof"}
_PHP_FUNCTIONS = None


def _php_functions():
    """The functions PHP itself defines (8.2 with the extensions of the shop's image): not WordPress's."""
    global _PHP_FUNCTIONS
    if _PHP_FUNCTIONS is None:
        with open(os.path.join(KIT, "php-functions.txt"), encoding="utf-8") as fh:
            _PHP_FUNCTIONS = set(fh.read().split())
    return _PHP_FUNCTIONS


def _s(m, a, b):
    v = m.group(a)
    return v if v is not None else m.group(b)


def _strip_comments(text):
    """PHP without its comments, strings kept (positions of lines kept, for `at`)."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "'\"":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i) or c == "#" and not text.startswith("#[", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("\n" * text.count("\n", i, j))
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _blank_strings(code):
    """The code with the content of its string literals blanked (a call named in a text is no call)."""
    return re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", lambda m: m.group(0)[0] + " " * (len(m.group(0)) - 2) + m.group(0)[0], code)


def main_file(files):
    """The extension's main file: a PHP file at the top whose header names the plugin (as WordPress finds it)."""
    tops = sorted(p for p in files if p.endswith(".php") and "/" not in p)
    for path in tops:
        head = files[path][:8192].decode("utf-8", "replace")
        if re.search(r"^[ \t/*#@]*Plugin Name\s*:", head, re.M):
            return path
    return None


def is_woocommerce(files):
    path = main_file(files)
    if path is None or "composer.json" in files and b"shopware" in files["composer.json"]:
        return False
    text = b"\n".join(v for p, v in files.items() if p.endswith(".php")).decode("utf-8", "replace")
    return "woocommerce" in text.lower()


def header(text):
    out = {}
    for m in _HEADER.finditer(text[:8192]):
        key = m.group(1).strip()
        if key in ("Plugin Name", "Description", "Version", "Author", "Text Domain", "Requires Plugins",
                   "WC requires at least", "WC tested up to", "Requires PHP", "License", "Plugin URI"):
            out.setdefault(key, m.group(2).strip())
    return out


def _segments(text):
    """Every array literal (`array( ... )` or `[ ... ]`) of the code, innermost first, with its offset."""
    found, stack, i, n = [], [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "'\"":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            i = j + 1
            continue
        if text.startswith("array", i) and re.match(r"array\s*\(", text[i:i + 12]) and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
            j = text.index("(", i)
            stack.append(("(", j + 1))
            i = j + 1
            continue
        if c in "([":
            stack.append((c + "!" if c == "(" else c, i + 1))
        elif c in ")]" and stack:
            kind, start = stack.pop()
            if kind in ("(", "["):
                found.append((start, text[start:i]))
        i += 1
    return found


def _pairs(body):
    """'key' => value pairs at the top level of an array literal's body."""
    parts, depth, cur, i, n = [], 0, [], 0, len(body)
    while i < n:
        c = body[i]
        if c in "'\"":
            j = i + 1
            while j < n and body[j] != c:
                j += 2 if body[j] == "\\" else 1
            cur.append(body[i:j + 1])
            i = j + 1
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        if c == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    parts.append("".join(cur))
    out = {}
    for p in parts:
        m = re.match(r"\s*" + _STR + r"\s*=>\s*(.*)$", p, re.S)
        if m:
            out[_s(m, 1, 2)] = m.group(3).strip()
    return out


def _literal(value):
    """The value of a PHP literal, or the text of a translated string (__('x', 'domain'))."""
    if value is None:
        return None
    v = value.strip()
    m = re.match(r"^(?:__|esc_html__|esc_attr__|_x)\s*\(\s*" + _STR, v)
    if m:
        return _s(m, 1, 2)
    m = re.match(r"^" + _STR + r"$", v, re.S)
    if m:
        return _s(m, 1, 2)
    if re.match(r"^-?\d+(\.\d+)?$", v):
        return float(v) if "." in v else int(v)
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    return None


def settings(code):
    """The extension's options from its WooCommerce settings arrays (an array with an 'id' and a 'type')."""
    out = {}
    for _, body in _segments(code):
        kv = _pairs(body)
        if "id" not in kv or "type" not in kv:
            continue
        typ, oid = _literal(kv["type"]), _literal(kv["id"])
        if not isinstance(oid, str) or typ in ("title", "sectionend") or not isinstance(typ, str):
            continue
        options = {}
        if kv.get("options", "").startswith(("array", "[")):
            inner = kv["options"]
            inner = inner[inner.index("(") + 1:inner.rindex(")")] if inner.startswith("array") else inner[1:-1]
            options = {k: _literal(v) for k, v in _pairs(inner).items()}
        out[oid] = {"type": typ, "default": _literal(kv.get("default")), "title": _literal(kv.get("title")) or oid,
                    "help": _literal(kv.get("desc_tip")) or _literal(kv.get("desc")), "options": options}
    return out


def read(files):
    """-> what the extension is and does: header, hooks it registers and fires, options, the API it calls."""
    main = main_file(files)
    head = header(files[main].decode("utf-8", "replace"))
    hooks, fired, options, called, classes, defined_fn, defined_cls = [], set(), {}, {}, {}, set(), set()
    for path in sorted(p for p in files if p.endswith(".php")):
        code = _strip_comments(files[path].decode("utf-8", "replace"))
        defined_fn.update(_DEFINED_FN.findall(code))
        defined_cls.update(_DEFINED_CLASS.findall(code))
        for m in _REGISTER.finditer(code):
            rest = code[m.end():m.end() + 400]
            prio = re.match(r"\s*(?:array\s*\([^()]*\)|\[[^\[\]]*\]|[^,()]+(?:\([^()]*\))?)\s*,\s*(-?\d+)\s*(?:,\s*(\d+))?", rest)
            hooks.append({"hook": _s(m, 2, 3), "kind": m.group(1), "at": "%s:%d" % (path, code.count("\n", 0, m.start()) + 1),
                          "priority": int(prio.group(1)) if prio else 10, "args": int(prio.group(2)) if prio and prio.group(2) else 1})
        for m in _FIRE.finditer(code):
            fired.add(_s(m, 2, 3))
        for m in _OPTION.finditer(code):
            name = _s(m, 1, 2)
            if name not in options:
                options[name] = {"type": None, "default": _literal(m.group(3)), "title": name, "help": None, "options": {}}
        bare = _blank_strings(code)
        for m in _CALL.finditer(bare):
            name = m.group(1)
            before = bare[max(0, m.start() - 9):m.start()]
            if name.lower() in _KEYWORDS or re.search(r"(function|new)\s+&?\s*$", before):
                continue
            called.setdefault(name, "%s:%d" % (path, code.count("\n", 0, m.start()) + 1))
        for m in _NEW.finditer(bare):
            name = m.group(1) or m.group(2)
            if name not in ("self", "static", "parent"):
                classes.setdefault(name, "%s:%d" % (path, code.count("\n", 0, m.start()) + 1))
        for oid, spec in settings(code).items():
            known = options.get(oid) or {}
            spec["default"] = spec["default"] if spec["default"] is not None else known.get("default")
            options[oid] = spec
    for oid, spec in options.items():
        if spec["type"] is None:
            d = spec["default"]
            spec["type"] = "checkbox" if d in ("yes", "no") else "number" if isinstance(d, (int, float)) and not isinstance(d, bool) else "text"
    provided_fn, provided_cls = runtime_api()
    php = _php_functions()
    missing_fn = {n: at for n, at in called.items() if n not in defined_fn and n not in provided_fn and n.lower() not in php}
    missing_cls = {n: at for n, at in classes.items() if n not in defined_cls and n not in provided_cls and not _php_class(n)}
    places = []
    for h in hooks:
        name = h["hook"]
        if name in PLACES:
            where, what = PLACES[name]
            places.append(dict(h, place=where, carried=True, note=what))
        elif name in BOOT:
            places.append(dict(h, place="boot", carried=True, note="fired once when the host loads the extension"))
        elif SETTINGS.match(name):
            places.append(dict(h, place="settings", carried=True, note="read, not run: the options become the app's configuration"))
        elif name in fired or name in INTERNAL:
            places.append(dict(h, place="internal", carried=True, note="fired by the extension itself (or by the runtime's text functions)"))
        else:
            why = next((r for p, r in NOT_CARRIED if p.search(name)), "a hook with no place in the shop yet")
            places.append(dict(h, place=None, carried=False, note=why))
    own = [o for o in options if not o.startswith("woocommerce_")]
    return {"main": main, "header": head, "hooks": places, "options": {o: options[o] for o in own},
            "missingFunctions": missing_fn, "missingClasses": missing_cls}


def _php_class(name):
    return name in ("Exception", "RuntimeException", "InvalidArgumentException", "LogicException", "DateTime",
                    "DateTimeImmutable", "DateTimeZone", "DateInterval", "ArrayObject", "ArrayIterator", "stdClass",
                    "Throwable", "Error", "TypeError", "ValueError", "JsonException", "Closure", "Generator", "Countable",
                    "IteratorAggregate", "Traversable", "ArrayAccess", "JsonSerializable", "Stringable", "WeakMap",
                    "SplObjectStorage", "NumberFormatter", "IntlDateFormatter", "ReflectionClass")


def runtime_api():
    """The functions and classes the runtime (zx/wpkit) defines."""
    fns, classes = set(), set()
    for name in ("functions.php", "classes.php"):
        with open(os.path.join(KIT, name), encoding="utf-8") as fh:
            text = fh.read()
        fns.update(re.findall(r"^function\s+([A-Za-z_]\w*)\s*\(", text, re.M))
        classes.update(re.findall(r"^(?:final\s+)?class\s+([A-Za-z_]\w*)", text, re.M))
    return fns, classes


def studly(slug):
    words = [w for w in re.split(r"[^A-Za-z0-9]+", slug) if w]
    words = [w for w in words if w.lower() not in ("wc", "woocommerce", "woo", "for", "plugin")] or words
    return "".join(w[:1].upper() + w[1:] for w in words)


def camel(oid):
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", oid) if p]
    return (parts[0].lower() + "".join(p[:1].upper() + p[1:] for p in parts[1:])) if parts else "option"


def _xml(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def config_xml(title, options):
    fields = []
    for oid, spec in options.items():
        typ, default = spec["type"], spec["default"]
        name = camel(oid)
        label = "<label>%s</label>" % _xml(spec["title"])
        help_ = "<helpText>%s</helpText>" % _xml(spec["help"]) if spec.get("help") else ""
        if typ == "checkbox":
            dv = "<defaultValue>%s</defaultValue>" % ("true" if default in ("yes", True, 1, "1") else "false")
            fields.append('        <input-field type="bool">\n            <name>%s</name>\n            %s%s\n            %s\n        </input-field>' % (name, label, help_, dv))
        elif typ in ("select", "radio") and spec["options"]:
            opts = "".join("\n                <option><id>%s</id><name>%s</name></option>" % (_xml(k), _xml(v)) for k, v in spec["options"].items())
            dv = "\n            <defaultValue>%s</defaultValue>" % _xml(default) if default not in (None, "") else ""
            fields.append('        <input-field type="single-select">\n            <name>%s</name>\n            %s%s%s\n            <options>%s\n            </options>\n        </input-field>' % (name, label, help_, dv, opts))
        else:
            kind = {"number": "float", "textarea": "textarea", "password": "password", "email": "email", "url": "url"}.get(typ, "text")
            dv = "\n            <defaultValue>%s</defaultValue>" % _xml(default) if default not in (None, "") else ""
            fields.append('        <input-field type="%s">\n            <name>%s</name>\n            %s%s%s\n        </input-field>' % (kind, name, label, help_, dv))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
            '        xsi:noNamespaceSchemaLocation="https://raw.githubusercontent.com/shopware/shopware/trunk/src/Core/System/SystemConfig/Schema/config.xsd">\n'
            '    <card>\n        <title>%s</title>\n%s\n    </card>\n</config>\n' % (_xml(title), "\n".join(fields))).encode("utf-8")


def bridge(files, folder=""):
    """-> (name, files of the Shopware plugin that carries the extension, what was read)."""
    info = read(files)
    head = info["header"]
    slug = os.path.splitext(info["main"])[0] if info["main"] else folder
    name = "Woo" + studly(slug)
    ns = "Woo\\" + studly(slug)
    title = head.get("Plugin Name") or name
    places = {h["place"] for h in info["hooks"] if h["carried"]}
    out = {}
    for path, data in files.items():
        out["wordpress/plugin/" + path] = data
    for kit in ("Wp.php", "functions.php", "classes.php"):
        with open(os.path.join(KIT, kit), "rb") as fh:
            out["wordpress/runtime/" + kit] = fh.read()
    options = {oid: dict(spec, config=camel(oid)) for oid, spec in info["options"].items()}
    out["wordpress/options.json"] = (json.dumps(options, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    out["wordpress/zx-woo.json"] = (json.dumps(info, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    out["composer.json"] = (json.dumps({
        "name": "zx-woo/" + slug.lower(),
        "description": (head.get("Description") or title)[:240],
        "version": head.get("Version", "1.0.0"),
        "type": "shopware-platform-plugin",
        "license": head.get("License", "proprietary"),
        "require": {"shopware/core": "~6.6.0 || ~6.7.0"},
        "extra": {"shopware-plugin-class": ns + "\\" + name,
                  "label": {"en-GB": title, "de-DE": title},
                  "zx-origin": {"kind": "woocommerce-plugin", "main": info["main"], "version": head.get("Version")}},
        "autoload": {"psr-4": {ns + "\\": "src/"}},
    }, indent=4, ensure_ascii=False) + "\n").encode("utf-8")
    out["src/%s.php" % name] = ("<?php declare(strict_types=1);\n\nnamespace %s;\n\nuse Shopware\\Core\\Framework\\Plugin;\n\n"
                                "/**\n * %s, a WooCommerce extension, carried by `zx woo`: its own PHP is in wordpress/plugin/.\n */\n"
                                "class %s extends Plugin\n{\n}\n" % (ns, title.replace("*/", ""), name)).encode("utf-8")
    out["src/Bridge/Woo.php"] = _woo_php(ns, name, info["main"])
    services = []
    if "cart" in places:
        out["src/Bridge/FeeProcessor.php"] = _fee_php(ns, [h["hook"] for h in info["hooks"] if h["place"] == "cart"])
        services.append('        <service id="%s\\Bridge\\FeeProcessor">\n'
                        '            <argument type="service" id="Shopware\\Core\\System\\SystemConfig\\SystemConfigService"/>\n'
                        '            <argument type="service" id="Shopware\\Core\\Checkout\\Cart\\Price\\QuantityPriceCalculator"/>\n'
                        '            <argument type="service" id="Shopware\\Core\\Checkout\\Cart\\Tax\\PercentageTaxRuleBuilder"/>\n'
                        '            <tag name="shopware.cart.processor" priority="4000"/>\n        </service>' % ns)
    if "check" in places:
        out["src/Bridge/CartCheck.php"] = _check_php(ns)
        services.append('        <service id="%s\\Bridge\\CartCheck">\n'
                        '            <argument type="service" id="Shopware\\Core\\System\\SystemConfig\\SystemConfigService"/>\n'
                        '            <tag name="shopware.cart.validator"/>\n        </service>' % ns)
    if "order" in places:
        out["src/Bridge/OrderPlaced.php"] = _order_php(ns, [h["hook"] for h in info["hooks"] if h["place"] == "order"])
        services.append('        <service id="%s\\Bridge\\OrderPlaced">\n'
                        '            <argument type="service" id="Shopware\\Core\\System\\SystemConfig\\SystemConfigService"/>\n'
                        '            <argument type="service" id="order.repository"/>\n'
                        '            <tag name="kernel.event_subscriber"/>\n        </service>' % ns)
    out["src/Resources/config/services.xml"] = ('<?xml version="1.0" ?>\n<container xmlns="http://symfony.com/schema/dic/services"\n'
                                                '           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
                                                '           xsi:schemaLocation="http://symfony.com/schema/dic/services http://symfony.com/schema/dic/services/services-1.0.xsd">\n'
                                                '    <services>\n%s\n    </services>\n</container>\n' % "\n".join(services)).encode("utf-8")
    if options:
        out["src/Resources/config/config.xml"] = config_xml(title, options)
    if "check" in places or "cart" in places:
        for locale in ("en-GB", "de-DE"):
            out["src/Resources/snippet/%s/woo-bridge.%s.json" % (locale.replace("-", "_"), locale)] = (
                json.dumps({"checkout": {"wc-notice": "%message%"}}, indent=4) + "\n").encode("utf-8")
    return name, out, info


def _woo_php(ns, name, main):
    return ("""<?php declare(strict_types=1);

namespace %(ns)s\\Bridge;

use Shopware\\Core\\Checkout\\Cart\\Cart;
use Shopware\\Core\\Checkout\\Cart\\Error\\Error;
use Shopware\\Core\\Checkout\\Cart\\Error\\ErrorCollection;
use Shopware\\Core\\Checkout\\Cart\\Error\\GenericCartError;
use Shopware\\Core\\Checkout\\Order\\OrderEntity;
use Shopware\\Core\\System\\SalesChannel\\SalesChannelContext;
use Shopware\\Core\\System\\SystemConfig\\SystemConfigService;
use Zx\\Wp\\Wp;

/**
 * The WooCommerce extension in wordpress/plugin/, loaded once with the runtime in wordpress/runtime/.
 * Its options are this plugin's configuration in the shop.
 */
final class Woo
{
    public static function boot(SystemConfigService $config, ?string $salesChannelId): void
    {
        require_once __DIR__ . '/../../wordpress/runtime/Wp.php';
        static $options = null;
        $options ??= (array) json_decode((string) file_get_contents(__DIR__ . '/../../wordpress/options.json'), true);
        Wp::$config = static fn (string $option) => isset($options[$option]) ? $config->get('%(name)s.config.' . $options[$option]['config'], $salesChannelId) : null;
        Wp::$configWrite = static function (string $option, mixed $value) use ($config, $options, $salesChannelId): void {
            $config->set('%(name)s.config.' . $options[$option]['config'], $value, $salesChannelId);
        };
        Wp::boot(__DIR__ . '/../../wordpress/plugin/%(main)s', $options);
    }

    /** The request: the cart being calculated, its customer, its currency. */
    public static function request(SystemConfigService $config, SalesChannelContext $context, Cart $cart): \\WC_Cart
    {
        self::boot($config, $context->getSalesChannelId());
        $comma = !str_starts_with($context->getLanguageInfo()->localeCode, 'en');
        Wp::request(new \\WC_Cart($cart, $context), new \\WC_Customer($context), [
            'symbol' => $context->getCurrency()->getSymbol(),
            'decimals' => $context->getItemRounding()->getDecimals(),
            'decimal' => $comma ? ',' : '.',
            'thousand' => $comma ? '.' : ',',
            'position' => $comma ? 'right_space' : 'left',
        ]);

        return Wp::$cart;
    }

    /** The request of an order hook: the order's currency and language. */
    public static function order(SystemConfigService $config, OrderEntity $order): void
    {
        self::boot($config, $order->getSalesChannelId());
        $comma = !str_starts_with((string) ($order->getLanguage()?->getLocale()?->getCode() ?? 'en-GB'), 'en');
        Wp::request(null, null, [
            'symbol' => $order->getCurrency()?->getSymbol() ?? '',
            'decimals' => $order->getItemRounding()?->getDecimals() ?? 2,
            'decimal' => $comma ? ',' : '.',
            'thousand' => $comma ? '.' : ',',
            'position' => $comma ? 'right_space' : 'left',
        ]);
    }

    /** What the extension told the customer (wc_add_notice) as errors of the cart: an error blocks the order. */
    public static function errors(ErrorCollection $errors): void
    {
        foreach (Wp::takeNotices() as $notice) {
            $message = wp_strip_all_tags($notice['message']);
            $error = $notice['type'] === 'error';
            $errors->add(new GenericCartError('wc-notice-' . substr(sha1($message), 0, 12), 'wc-notice', ['message' => $message],
                $error ? Error::LEVEL_ERROR : Error::LEVEL_NOTICE, $error, false, false));
        }
    }
}
""" % {"ns": ns, "name": name, "main": main}).encode("utf-8")


def _fee_php(ns, hooks):
    fire = "\n".join("        do_action('%s', $cart);" % h for h in ("woocommerce_before_calculate_totals", "woocommerce_cart_calculate_fees") if h in hooks)
    after = "        do_action('woocommerce_after_calculate_totals', $cart);\n" if "woocommerce_after_calculate_totals" in hooks else ""
    return ("""<?php declare(strict_types=1);

namespace %(ns)s\\Bridge;

use Shopware\\Core\\Checkout\\Cart\\Cart;
use Shopware\\Core\\Checkout\\Cart\\CartBehavior;
use Shopware\\Core\\Checkout\\Cart\\CartProcessorInterface;
use Shopware\\Core\\Checkout\\Cart\\LineItem\\CartDataCollection;
use Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem;
use Shopware\\Core\\Checkout\\Cart\\Price\\QuantityPriceCalculator;
use Shopware\\Core\\Checkout\\Cart\\Price\\Struct\\CartPrice;
use Shopware\\Core\\Checkout\\Cart\\Price\\Struct\\QuantityPriceDefinition;
use Shopware\\Core\\Checkout\\Cart\\Tax\\PercentageTaxRuleBuilder;
use Shopware\\Core\\Checkout\\Cart\\Tax\\Struct\\TaxRuleCollection;
use Shopware\\Core\\System\\SalesChannel\\SalesChannelContext;
use Shopware\\Core\\System\\SystemConfig\\SystemConfigService;

/**
 * WooCommerce calculates a cart's fees on its hooks: this processor fires them on a WC_Cart over the
 * shop's cart, and each fee the extension adds (WC_Cart::add_fee) becomes a line item of type wc-fee.
 * A taxable fee is net, as in WooCommerce, and taxed like the cart's goods (in proportion to their rates).
 */
class FeeProcessor implements CartProcessorInterface
{
    public const TYPE = 'wc-fee';

    public function __construct(
        private readonly SystemConfigService $config,
        private readonly QuantityPriceCalculator $calculator,
        private readonly PercentageTaxRuleBuilder $taxRules
    ) {
    }

    public function process(CartDataCollection $data, Cart $original, Cart $toCalculate, SalesChannelContext $context, CartBehavior $behavior): void
    {
        // the fees of the last calculation are decided anew
        foreach ($original->getLineItems()->filterType(self::TYPE) as $old) {
            $original->getLineItems()->remove($old->getId());
        }
        $cart = Woo::request($this->config, $context, $toCalculate);
%(fire)s
        $goods = $toCalculate->getLineItems()->filterGoods()->getPrices()->sum();
        foreach ($cart->get_fees() as $fee) {
            $rules = $fee->taxable && $goods->getTotalPrice() > 0 ? $this->taxRules->buildRules($goods) : new TaxRuleCollection();
            $amount = $fee->amount;
            if ($fee->taxable && $context->getTaxState() === CartPrice::TAX_STATE_GROSS) {
                $rate = 0.0;
                foreach ($rules as $rule) {
                    $rate += $rule->getTaxRate() * $rule->getPercentage() / 100;
                }
                $amount = round($amount * (1 + $rate / 100), $context->getItemRounding()->getDecimals());
            }
            $item = new LineItem('wc-fee-' . $fee->id, self::TYPE, null, 1);
            $item->setLabel($fee->name);
            $item->setGood(false);
            $item->setStackable(false);
            $item->setRemovable(false);
            $item->setPayloadValue('taxable', $fee->taxable);
            $definition = new QuantityPriceDefinition($amount, $rules, 1);
            $item->setPriceDefinition($definition);
            $item->setPrice($this->calculator->calculate($definition, $context));
            $toCalculate->add($item);
        }
%(after)s        Woo::errors($toCalculate->getErrors());
    }
}
""" % {"ns": ns, "fire": fire, "after": after}).encode("utf-8")


def _check_php(ns):
    return ("""<?php declare(strict_types=1);

namespace %(ns)s\\Bridge;

use Shopware\\Core\\Checkout\\Cart\\Cart;
use Shopware\\Core\\Checkout\\Cart\\CartValidatorInterface;
use Shopware\\Core\\Checkout\\Cart\\Error\\ErrorCollection;
use Shopware\\Core\\System\\SalesChannel\\SalesChannelContext;
use Shopware\\Core\\System\\SystemConfig\\SystemConfigService;

/**
 * WooCommerce checks the cart on woocommerce_check_cart_items: this validator fires it, and every notice
 * the extension adds is an error of the shop's cart (an error notice blocks the order, as in WooCommerce).
 */
class CartCheck implements CartValidatorInterface
{
    public function __construct(private readonly SystemConfigService $config)
    {
    }

    public function validate(Cart $cart, ErrorCollection $errors, SalesChannelContext $context): void
    {
        Woo::request($this->config, $context, $cart);
        do_action('woocommerce_check_cart_items');
        Woo::errors($errors);
    }
}
""" % {"ns": ns}).encode("utf-8")


def _order_php(ns, hooks):
    calls = {"woocommerce_new_order": "do_action('woocommerce_new_order', $order->get_id(), $order);",
             "woocommerce_checkout_order_created": "do_action('woocommerce_checkout_order_created', $order);",
             "woocommerce_checkout_order_processed": "do_action('woocommerce_checkout_order_processed', $order->get_id(), [], $order);"}
    fire = "\n".join("        " + calls[h] for h in calls if h in hooks)
    return ("""<?php declare(strict_types=1);

namespace %(ns)s\\Bridge;

use Shopware\\Core\\Checkout\\Cart\\Event\\CheckoutOrderPlacedEvent;
use Shopware\\Core\\Framework\\DataAbstractionLayer\\EntityRepository;
use Shopware\\Core\\System\\SystemConfig\\SystemConfigService;
use Symfony\\Component\\EventDispatcher\\EventSubscriberInterface;

/**
 * WooCommerce's order hooks, fired when the shop's order is placed, on a WC_Order over it. Meta data and
 * notes the extension writes are the order's custom fields (wc_meta, wc_order_notes).
 */
class OrderPlaced implements EventSubscriberInterface
{
    public function __construct(
        private readonly SystemConfigService $config,
        private readonly EntityRepository $orderRepository
    ) {
    }

    public static function getSubscribedEvents(): array
    {
        return [CheckoutOrderPlacedEvent::class => 'onOrderPlaced'];
    }

    public function onOrderPlaced(CheckoutOrderPlacedEvent $event): void
    {
        Woo::order($this->config, $event->getOrder());
        $repository = $this->orderRepository;
        $context = $event->getContext();
        $order = new \\WC_Order($event->getOrder(), static function (string $id, array $customFields) use ($repository, $context): void {
            $repository->update([['id' => $id, 'customFields' => $customFields]], $context);
        });
%(fire)s
    }
}
""" % {"ns": ns, "fire": fire}).encode("utf-8")


def report(info):
    """Lines for the command line: what is carried where, what is not and why, what the runtime lacks."""
    head = info["header"]
    lines = ["  woocommerce   %s %s (%s)" % (head.get("Plugin Name", "?"), head.get("Version", ""), info["main"])]
    for h in info["hooks"]:
        lines.append("    %-9s %-48s %s" % (h["place"] or "not", h["hook"], h["note"]))
    for oid, spec in info["options"].items():
        lines.append("    option    %-48s %s, default %r" % (oid, spec["type"], spec["default"]))
    for n, at in sorted(info["missingFunctions"].items()):
        lines.append("    missing   %-48s function the runtime does not define (%s)" % (n + "()", at))
    for n, at in sorted(info["missingClasses"].items()):
        lines.append("    missing   %-48s class the runtime does not define (%s)" % (n, at))
    return lines
