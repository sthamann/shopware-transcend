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

# the field types of WooCommerce's settings API (a section's title and end are no field)
FIELD_TYPES = {"text", "number", "checkbox", "select", "multiselect", "textarea", "radio", "password", "email", "url",
               "color", "single_select_page", "single_select_country", "multi_select_countries", "relative_date_selector"}
_HEADER = re.compile(r"^[ \t/*#@]*([A-Za-z][A-Za-z ]+?):\s*(.+?)\s*$", re.M)
_STR = r"""(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")"""
_REGISTER = re.compile(r"\badd_(action|filter)\s*\(\s*" + _STR + r"\s*,", re.S)
_FIRE = re.compile(r"\b(do_action|apply_filters)(?:_ref_array)?\s*\(\s*" + _STR)
_OPTION = re.compile(r"(?<![>:])\bget_option\s*\(\s*" + _STR + r"\s*(?:,\s*([^()]*?|\w+\([^()]*\)))?\s*\)")
_CALL = re.compile(r"(?<![\w$>:\\])([A-Za-z_]\w*)\s*\(")
_NEW = re.compile(r"\b(?:new|instanceof)\s+\\?(?:[A-Za-z_]\w*\\)*([A-Za-z_]\w*)|(?<![\w\\])\\?(?:[A-Za-z_]\w*\\)*([A-Z]\w*)::")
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
        if not isinstance(oid, str) or typ not in FIELD_TYPES:
            continue
        options = {}
        if kv.get("options", "").startswith(("array", "[")):
            inner = kv["options"]
            inner = inner[inner.index("(") + 1:inner.rindex(")")] if inner.startswith("array") else inner[1:-1]
            options = {k: _literal(v) for k, v in _pairs(inner).items()}
        out[oid] = {"type": typ, "default": _literal(kv.get("default")), "title": _literal(kv.get("title")) or oid,
                    "help": _literal(kv.get("desc_tip")) or _literal(kv.get("desc")), "options": options}
    return out


# WordPress's own options: the runtime answers them (the shop's values where it has them), they are no configuration
CORE_OPTIONS = {"active_plugins", "admin_email", "blogname", "blogdescription", "siteurl", "home", "date_format", "time_format",
                "timezone_string", "gmt_offset", "WPLANG", "permalink_structure", "start_of_week", "users_can_register",
                "default_role", "blog_charset", "stylesheet", "template", "db_version", "upload_path", "rewrite_rules",
                "cron", "active_sitewide_plugins", "sitename"}
# the WooCommerce hooks that check one line item; the cart validator fires the first the extension hooks
ITEM_CHECKS = ("woocommerce_update_cart_validation", "woocommerce_add_to_cart_validation")
# the quantity a product may be bought in: the shop's minimum, maximum and steps of the product
QUANTITY = ("woocommerce_quantity_input_args", "woocommerce_quantity_input_min", "woocommerce_quantity_input_max",
            "woocommerce_quantity_input_step", "woocommerce_store_api_product_quantity_minimum",
            "woocommerce_store_api_product_quantity_maximum", "woocommerce_store_api_product_quantity_multiple_of")
_REGISTER_SETTING = re.compile(r"\bregister_setting\s*\(\s*[^,]+,\s*" + _STR + r"\s*(?:,\s*(array\s*\(|\[))?", re.S)
_ADD_OPTION = re.compile(r"\b(?:add_option|update_option)\s*\(\s*" + _STR + r"\s*,\s*")
_CAST = re.compile(r"\(\s*(bool|boolean|float|double|int|integer)\s*\)\s*get_option\s*\(\s*" + _STR)


def _place(name, fired):
    if name in PLACES:
        return PLACES[name]
    if name in ITEM_CHECKS:
        return ("check", "fired by the cart validator for each line item; a false answer and its notices are a cart error")
    if name in QUANTITY:
        return ("quantity", "fired when the shop loads a product: the answer is the product's minimum, maximum and steps of purchase")
    if name in BOOT:
        return ("boot", "fired once when the host loads the extension")
    if name == "activate":
        return ("boot", "run once when the host loads the extension, as WordPress does on activation: what it writes are defaults")
    if SETTINGS.match(name):
        return ("settings", "read, not run: the options become the app's configuration")
    if name in fired or name in INTERNAL:
        return ("internal", "fired by the extension itself (or by the runtime's text functions)")
    return None


def _form(text):
    """The fields of a settings page the extension renders itself (the WordPress Settings API): name -> type,
    label, help, options of a select."""
    text = re.sub(r"<\?php\s+(?:selected|checked|disabled|readonly)\s*\([^?]*?\?>", "", text)
    out = {}
    for m in re.finditer(r"<(input|textarea|select)\b([^>]*)>", text):
        tag, attrs = m.group(1), m.group(2)
        nm = re.search(r"\bname=[\"']([A-Za-z_][\w-]*)(?:\[\])?[\"']", attrs)
        if not nm:
            continue
        typ = re.search(r"\btype=[\"'](\w+)", attrs)
        kind = "textarea" if tag == "textarea" else "select" if tag == "select" else (typ.group(1).lower() if typ else "text")
        if kind in ("hidden", "submit", "button"):
            continue
        spec = {"type": {"checkbox": "bool"}.get(kind, kind), "options": {}}
        ident = re.search(r"\bid=[\"']([\w-]+)", attrs)
        key = ident.group(1) if ident else nm.group(1)
        label = re.search(r"<label\s+for=[\"']" + re.escape(key) + r"[\"'][^>]*>\s*(?:<\?php\s+(?:esc_html_e|_e|esc_attr_e)\s*\(\s*" + _STR + r"|([^<]+))", text)
        if label:
            spec["title"] = (label.group(1) or label.group(2) or label.group(3) or "").strip()
        after = text[m.end():m.end() + 1500]
        nxt = re.search(r"<(input|textarea|select)\b|</td>", after)
        tail = after[:nxt.start()] if nxt and nxt.group(0) != "</td>" else after[:after.find("</td>")] if "</td>" in after else after
        tail = re.split(r"<tr\b|</tr>", tail)[0]
        desc = re.search(r"class=[\"']description[\"'][^>]*>\s*<\?php\s+(?:esc_html_e|_e)\s*\(\s*" + _STR, tail)
        if desc:
            spec["help"] = desc.group(1) or desc.group(2)
        if tag == "select":
            body = text[m.end():text.find("</select>", m.end())]
            for o in re.finditer(r"<option\s+value=[\"']([^\"']*)[\"'][^>]*>\s*(?:<\?php[^?]*?(?:esc_html_e|_e)\s*\(\s*" + _STR + r"|([^<]+))", body):
                spec["options"][o.group(1)] = (o.group(2) or o.group(3) or o.group(4) or o.group(1)).strip()
        out.setdefault(nm.group(1), spec)
    return out


def reach_of(files):
    """-> (wpreach.Reach, hooks the extension fires itself): the code a storefront request reaches."""
    from . import wpreach
    main = main_file(files)
    fired = set()
    for _ in range(4):
        carried = lambda h, f=frozenset(fired): _place(h, f) is not None and _place(h, f)[0] != "settings"
        reach = wpreach.Reach(files, main, carried)
        now = set()
        for path, src, a, b in reach.code():
            for m in _FIRE.finditer(src.src[a:b]):
                now.add(_s(m, 2, 3))
        if now <= fired:
            break
        fired |= now
    return reach, fired


def read(files):
    """-> what the extension is and does: header, hooks it registers and fires, options, the API it calls,
    and what of it a storefront request reaches (zx/wpreach.py)."""
    from . import wpreach
    main = main_file(files)
    head = header(files[main].decode("utf-8", "replace"))
    reach, fired = reach_of(files)
    sources = reach.sources
    hooks, reached_regs = [], set()
    for src, r in reach.roots:
        reached_regs.add((src.path, r["at"]))
        place = _place(r["hook"], fired)
        entry = {"hook": r["hook"], "kind": r["kind"], "at": "%s:%d" % (src.path, src.line(r["at"])),
                 "priority": r["priority"], "args": r["args"]}
        if place:
            hooks.append(dict(entry, place=place[0], carried=True, note=place[1]))
        else:
            why = next((w for pat, w in NOT_CARRIED if pat.search(r["hook"])), "a hook with no place in the shop yet")
            hooks.append(dict(entry, place=None, carried=False, note=why))
    hooks.sort(key=lambda h: (not h["carried"], h["place"] or "", h["at"]))
    unreached = {}
    for src in sources.values():
        for r in src.registrations:
            if (src.path, r["at"]) not in reached_regs:
                unreached[r["hook"]] = "%s:%d" % (src.path, src.line(r["at"]))

    # what reached code calls and uses
    called, classes = {}, {}
    for path, src, a, b in reach.code():
        text = wpreach._blank(src.bare[a:b], src.admin, a)
        for m in wpreach._CALL.finditer(text):
            name = m.group(1)
            before = text[max(0, m.start() - 9):m.start()]
            if name.lower() in wpreach._KEYWORDS or re.search(r"(function|new|fn)\s+&?\s*$", before):
                continue
            called.setdefault(name, "%s:%d" % (path, src.line(a + m.start())))
        for m in _NEW.finditer(text):
            name = m.group(1) or m.group(2)
            if name and name not in ("self", "static", "parent"):
                classes.setdefault(name, "%s:%d" % (path, src.line(a + m.start())))
    everywhere = {}
    for src in sources.values():
        for m in wpreach._CALL.finditer(src.bare):
            everywhere.setdefault(m.group(1), "%s:%d" % (src.path, src.line(m.start())))
    provided_fn, provided_cls = runtime_api()
    php = _php_functions()
    defined_fn = {n for n in reach.defined_functions} | {f[0].lower() for s_ in sources.values() for f in s_.functions}
    defined_cls = reach.defined_classes
    guards = {g.lower() for g in reach.guards}

    def lacking(name):
        # a PHP class named like a call is an attribute (#[Attribute(...)]), not a function
        return (name.lower() not in defined_fn and name not in provided_fn and name.lower() not in php
                and name.lower() not in wpreach._KEYWORDS and not _php_class(name))

    missing_fn = {n: at for n, at in called.items() if lacking(n) and n.lower() not in guards}
    missing_cls = {n: at for n, at in classes.items() if n.lower() not in defined_cls and n not in provided_cls
                   and not _php_class(n) and n.lower() not in guards}
    optional = sorted({n for n in list(called) + list(classes) if n.lower() in guards and lacking(n) and n not in provided_cls})
    not_reached = {n: at for n, at in everywhere.items() if lacking(n) and n not in called and n.lower() not in guards}

    # options: read in reached code, declared by WooCommerce settings arrays or the Settings API, their defaults
    options = {}
    # an option named by a constant (get_option(MY_KEY)): each value the extension defines it as
    consts = {}
    for src in sources.values():
        for m in re.finditer(r"\bdefine\s*\(\s*['\"]([A-Z_][A-Z0-9_]*)['\"]\s*,\s*" + _STR + r"\s*\)", src.src):
            consts.setdefault(m.group(1), []).append(_s(m, 2, 3))
        for m in re.finditer(r"\bconst\s+([A-Z_][A-Z0-9_]*)\s*=\s*" + _STR + r"\s*;", src.src):   # a class constant
            consts.setdefault(m.group(1), []).append(_s(m, 2, 3))
    for path, src, a, b in reach.code():
        for m in re.finditer(r"(?<![>:])\bget_option\s*\(\s*(?:(?:self|static|[A-Za-z_\\]\w*)::)?([A-Z_][A-Z0-9_]*)\s*[,)]", src.src[a:b]):
            for name in consts.get(m.group(1), []):
                options.setdefault(name, {"type": None, "default": None, "title": name, "help": None, "options": {}})
        for m in _OPTION.finditer(src.src[a:b]):
            name = _s(m, 1, 2)
            options.setdefault(name, {"type": None, "default": _literal(m.group(3)), "title": name, "help": None, "options": {}})
            if options[name]["default"] is None:
                options[name]["default"] = _literal(m.group(3))
        for m in _CAST.finditer(src.src[a:b]):
            name = _s(m, 2, 3)
            if name in options and options[name]["type"] is None:
                options[name]["type"] = "bool" if m.group(1).startswith("bool") else "number"
    form, installed = {}, {}
    for src in sources.values():
        raw = files[src.path].decode("utf-8", "replace")
        for oid, spec in settings(src.src).items():
            known = options.get(oid) or {}
            spec["default"] = spec["default"] if spec["default"] is not None else known.get("default")
            options[oid] = spec
        for m in re.finditer(r"\bregister_setting\s*\(", src.bare):
            call = wpreach.args(src.src, src.bare, m.end() - 1)
            name = _literal(call[1][0]) if len(call) > 1 else None
            if not isinstance(name, str):
                continue
            spec = options.setdefault(name, {"type": None, "default": None, "title": name, "help": None, "options": {}})
            arr = call[2][0] if len(call) > 2 else ""
            inner = re.match(r"^(?:array\s*\((.*)\)|\[(.*)\])$", arr, re.S)
            if inner:
                kv = _pairs(inner.group(1) if inner.group(1) is not None else inner.group(2))
                typ = _literal(kv.get("type"))
                if typ and spec["type"] is None:
                    spec["type"] = {"boolean": "bool", "number": "number", "integer": "number"}.get(typ, "text")
                if spec["default"] is None:
                    spec["default"] = _literal(kv.get("default"))
        for m in re.finditer(r"\badd_option\s*\(", src.bare):
            call = wpreach.args(src.src, src.bare, m.end() - 1)
            name = _literal(call[0][0]) if call else None
            if isinstance(name, str) and len(call) > 1:
                installed.setdefault(name, _literal(call[1][0]))   # None: not a literal (an array, a call), its own shape
        if "<form" in raw or "settings_fields" in raw or "name=" in raw:
            for name, spec in _form(raw).items():
                form.setdefault(name, spec)
    for oid in installed:   # what activation writes is an option of the extension, read or not in reached code
        options.setdefault(oid, {"type": None, "default": None, "title": oid, "help": None, "options": {}})
    for oid, spec in options.items():
        f = form.get(oid)
        if f:
            spec["type"] = spec["type"] or f["type"]
            if f["type"] in ("select", "textarea", "bool") and spec["type"] in (None, "text"):
                spec["type"] = f["type"]
            spec["title"] = f.get("title") or spec["title"]
            spec["help"] = spec.get("help") or f.get("help")
            spec["options"] = spec["options"] or f["options"]
        if installed.get(oid) is not None:
            spec["default"] = installed[oid]
        if spec["type"] is None:
            d = spec["default"]
            # read with no default, declared nowhere: its shape is the extension's own (often an array), set as JSON
            spec["type"] = "json" if d is None or isinstance(d, (dict, list)) else "checkbox" if d in ("yes", "no") else "number" if isinstance(d, (int, float)) and not isinstance(d, bool) else "text"
    own = {o: options[o] for o in options if not o.startswith("woocommerce_") and o not in CORE_OPTIONS}
    return {"main": main, "header": head, "hooks": hooks, "options": own,
            "missingFunctions": missing_fn, "missingClasses": missing_cls, "optional": optional,
            "notReached": {"hooks": unreached, "functions": not_reached}, "reach": reach.stats()}


_PHP_CLASSES = None


def _php_class(name):
    """A class, interface or trait PHP itself declares (8.2 with the extensions of the shop's image)."""
    global _PHP_CLASSES
    if _PHP_CLASSES is None:
        with open(os.path.join(KIT, "php-classes.txt"), encoding="utf-8") as fh:
            _PHP_CLASSES = {n.split("\\")[-1].lower() for n in fh.read().split()}
    return name.lower() in _PHP_CLASSES


def runtime_api():
    """The functions and classes the runtime (zx/wpkit) defines."""
    fns, classes = set(), set()
    for name in RUNTIME:
        with open(os.path.join(KIT, name), encoding="utf-8") as fh:
            text = fh.read()
        # `function x(` at the start of a line, or guarded: `if (!function_exists('x')) { function x(`
        fns.update(re.findall(r"^\s*(?:if\s*\(\s*!\s*function_exists\([^)]*\)\s*\)\s*\{\s*)?function\s+([A-Za-z_]\w*)\s*\(", text, re.M))
        classes.update(re.findall(r"^\s*(?:final\s+|abstract\s+)?class\s+([A-Za-z_]\w*)", text, re.M))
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
        if typ == "json" or isinstance(default, (dict, list)):
            continue   # an option of its own shape (an array the extension's settings page writes): set in wpOptions
        name = camel(oid)
        label = "<label>%s</label>" % _xml(spec["title"])
        help_ = "<helpText>%s</helpText>" % _xml(spec["help"]) if spec.get("help") else ""
        if typ in ("checkbox", "bool"):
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
    # every other option the extension reads, by its WordPress name, as JSON: what its own settings page would write
    fields.append('        <input-field type="textarea">\n            <name>wpOptions</name>\n'
                  '            <label>Further WordPress options (JSON)</label>\n'
                  '            <helpText>Options the extension reads by their WordPress name, as its own settings page would write them, '
                  'e.g. {&quot;option_name&quot;: {&quot;key&quot;: 1}}. Not set: the defaults the extension writes on activation.</helpText>\n'
                  '        </input-field>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
            '        xsi:noNamespaceSchemaLocation="https://raw.githubusercontent.com/shopware/shopware/trunk/src/Core/System/SystemConfig/Schema/config.xsd">\n'
            '    <card>\n        <title>%s</title>\n%s\n    </card>\n</config>\n' % (_xml(title), "\n".join(fields))).encode("utf-8")


def bridge(files, folder=""):
    """-> (name, files of the Shopware plugin that carries the extension, what was read)."""
    info = read(files)
    head = info["header"]
    slug = re.sub(r"[^A-Za-z0-9_-]", "-", folder) if folder else os.path.splitext(info["main"])[0]
    name = "Woo" + studly(slug)
    ns = "Woo\\" + studly(slug)
    title = head.get("Plugin Name") or name
    places = {h["place"] for h in info["hooks"] if h["carried"]}
    hooked = {h["hook"] for h in info["hooks"] if h["carried"]}
    out = {}
    # a WordPress install's layout: the extension where WordPress keeps it, its runtime beside
    for path, data in files.items():
        out["wordpress/wp-content/plugins/%s/%s" % (slug, path)] = data
    for kit in RUNTIME:
        with open(os.path.join(KIT, kit), "rb") as fh:
            out["wordpress/runtime/" + kit] = fh.read()
    for stub in ABSPATH_FILES:
        out["wordpress/" + stub] = ("<?php\n// WordPress's %s: what an extension uses of it is in wordpress/runtime/wordpress.php\n" % stub).encode("utf-8")
    out["wordpress/runtime/missing.php"] = missing_php(info)
    info["slug"] = slug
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
                                "/**\n * %s, a WooCommerce extension, carried by `zx woo`: its own PHP is in wordpress/wp-content/plugins/.\n */\n"
                                "class %s extends Plugin\n{\n}\n" % (ns, title.replace("*/", ""), name)).encode("utf-8")
    out["src/Bridge/Woo.php"] = _woo_php(ns, name, slug + "/" + info["main"])
    services = []
    if "cart" in places:
        out["src/Bridge/FeeProcessor.php"] = _fee_php(ns, [h["hook"] for h in info["hooks"] if h["place"] == "cart"])
        services.append('        <service id="%s\\Bridge\\FeeProcessor">\n'
                        '            <argument type="service" id="Shopware\\Core\\System\\SystemConfig\\SystemConfigService"/>\n'
                        '            <argument type="service" id="Shopware\\Core\\Checkout\\Cart\\Price\\QuantityPriceCalculator"/>\n'
                        '            <argument type="service" id="Shopware\\Core\\Checkout\\Cart\\Tax\\PercentageTaxRuleBuilder"/>\n'
                        '            <tag name="shopware.cart.processor" priority="4000"/>\n        </service>' % ns)
    if "check" in places:
        out["src/Bridge/CartCheck.php"] = _check_php(ns, hooked)
        services.append('        <service id="%s\\Bridge\\CartCheck">\n'
                        '            <argument type="service" id="Shopware\\Core\\System\\SystemConfig\\SystemConfigService"/>\n'
                        '            <tag name="shopware.cart.validator"/>\n        </service>' % ns)
    if "order" in places:
        out["src/Bridge/OrderPlaced.php"] = _order_php(ns, [h["hook"] for h in info["hooks"] if h["place"] == "order"])
        services.append('        <service id="%s\\Bridge\\OrderPlaced">\n'
                        '            <argument type="service" id="Shopware\\Core\\System\\SystemConfig\\SystemConfigService"/>\n'
                        '            <argument type="service" id="order.repository"/>\n'
                        '            <tag name="kernel.event_subscriber"/>\n        </service>' % ns)
    if "quantity" in places:
        out["src/Bridge/Quantity.php"] = _quantity_php(ns, hooked)
        services.append('        <service id="%s\\Bridge\\Quantity">\n'
                        '            <argument type="service" id="Shopware\\Core\\System\\SystemConfig\\SystemConfigService"/>\n'
                        '            <tag name="kernel.event_subscriber"/>\n        </service>' % ns)
    out["src/Resources/config/services.xml"] = ('<?xml version="1.0" ?>\n<container xmlns="http://symfony.com/schema/dic/services"\n'
                                                '           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
                                                '           xsi:schemaLocation="http://symfony.com/schema/dic/services http://symfony.com/schema/dic/services/services-1.0.xsd">\n'
                                                '    <services>\n%s\n    </services>\n</container>\n' % "\n".join(services)).encode("utf-8")
    out["src/Resources/config/config.xml"] = config_xml(title, options)
    if "check" in places or "cart" in places:
        for locale in ("en-GB", "de-DE"):
            out["src/Resources/snippet/%s/woo-bridge.%s.json" % (locale.replace("-", "_"), locale)] = (
                json.dumps({"checkout": {"wc-notice": "%message%"}}, indent=4) + "\n").encode("utf-8")
    return name, out, info


# the runtime's files (zx/wpkit), copied into every bridge
RUNTIME = ("Wp.php", "functions.php", "wordpress.php", "classes.php", "automattic.php")
# files of WordPress an extension includes by path (ABSPATH . 'wp-admin/includes/plugin.php'): there, and empty
ABSPATH_FILES = ("wp-admin/includes/plugin.php", "wp-admin/includes/file.php", "wp-admin/includes/admin.php",
                 "wp-admin/includes/upgrade.php", "wp-admin/includes/template.php", "wp-admin/includes/screen.php",
                 "wp-admin/includes/misc.php", "wp-admin/includes/class-wp-upgrader.php", "wp-admin/includes/class-wp-list-table.php",
                 "wp-admin/includes/plugin-install.php", "wp-admin/includes/translation-install.php", "wp-includes/pluggable.php",
                 "wp-includes/class-wp-error.php", "wp-includes/option.php", "wp-includes/formatting.php", "wp-includes/version.php")


def missing_php(info):
    """What the extension calls that the runtime lacks, defined to say so when it is called: the hook ends
    with Zx\\Wp\\Unsupported naming the function, the shop goes on as the hook's failure mode says. A name the
    extension tests first (function_exists) is left undefined: the extension takes its own other way."""
    lines = ["<?php", "/**", " * Generated by `zx woo`: WordPress or WooCommerce functions the extension calls in code the host may",
             " * reach, which the runtime does not provide. Each says so when it is called.", " */", ""]
    for name in sorted(set(info["missingFunctions"]) | set(info["notReached"]["functions"])):
        if re.match(r"^[A-Za-z_]\w*$", name):
            lines.append("if (!function_exists('%s')) { function %s(...$args) { \\Zx\\Wp\\Wp::unsupported('%s'); } }" % (name, name, name))
    return ("\n".join(lines) + "\n").encode("utf-8")


def _woo_php(ns, name, main):
    return ("""<?php declare(strict_types=1);

namespace %(ns)s\\Bridge;

use Shopware\\Core\\Checkout\\Cart\\Cart;
use Shopware\\Core\\Checkout\\Cart\\Error\\Error;
use Shopware\\Core\\Checkout\\Cart\\Error\\ErrorCollection;
use Shopware\\Core\\Checkout\\Cart\\Error\\GenericCartError;
use Shopware\\Core\\Checkout\\Order\\OrderEntity;
use Shopware\\Core\\Checkout\\Payment\\PaymentMethodEntity;
use Shopware\\Core\\System\\SalesChannel\\SalesChannelContext;
use Shopware\\Core\\System\\SystemConfig\\SystemConfigService;
use Zx\\Wp\\Wp;

/**
 * The WooCommerce extension in wordpress/wp-content/plugins/, loaded once with the runtime in
 * wordpress/runtime/. Its options are this plugin's configuration in the shop; an option of any other
 * shape (an array the extension's own settings page writes) is set there as JSON.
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
        $extra = json_decode((string) $config->get('%(name)s.config.wpOptions', $salesChannelId), true);
        Wp::$extra = \\is_array($extra) ? $extra : [];
        Wp::boot(__DIR__ . '/../../wordpress/wp-content/plugins/%(main)s', $options);
    }

    /** The request: the cart being calculated (or none), its customer, its currency, its payment and shipping method. */
    public static function request(SystemConfigService $config, SalesChannelContext $context, ?Cart $cart): ?\\WC_Cart
    {
        self::boot($config, $context->getSalesChannelId());
        $locale = $context->getLanguageInfo()->localeCode;
        $comma = !str_starts_with($locale, 'en');
        $payment = $context->getPaymentMethod();
        $gateway = self::gateway($payment);
        $shipping = $context->getShippingMethod();
        Wp::$site = (string) ($context->getSalesChannel()->getDomains()?->first()?->getUrl() ?? '');
        Wp::$locale = str_replace('-', '_', $locale);
        Wp::request($cart !== null ? new \\WC_Cart($cart, $context) : null, new \\WC_Customer($context), [
            'symbol' => $context->getCurrency()->getSymbol(),
            'iso' => $context->getCurrency()->getIsoCode(),
            'decimals' => $context->getItemRounding()->getDecimals(),
            'decimal' => $comma ? ',' : '.',
            'thousand' => $comma ? '.' : ',',
            'position' => $comma ? 'right_space' : 'left',
        ], [
            'chosen_payment_method' => $gateway->id,
            'chosen_shipping_methods' => [(string) ($shipping->getTechnicalName() ?? $shipping->getId()) . ':' . Wp::id($shipping->getId())],
        ], [$gateway->id => $gateway]);

        return Wp::$cart;
    }

    /** A payment method of the shop as WooCommerce's gateway: cash on delivery and prepayment by WooCommerce's own ids. */
    public static function gateway(PaymentMethodEntity $method): \\WC_Payment_Gateway
    {
        $technical = (string) ($method->getTechnicalName() ?? '');
        $id = match ($technical) {
            'payment_cashpayment' => 'cod',
            'payment_prepayment' => 'bacs',
            '' => $method->getId(),
            default => preg_replace('/^payment_/', '', $technical),
        };
        $gateway = new \\WC_Payment_Gateway($id, (string) ($method->getTranslation('name') ?? $method->getName()), $method->getId());
        $gateway->description = (string) ($method->getTranslation('description') ?? '');
        $gateway->chosen = true;

        return $gateway;
    }

    /** The request of an order hook: the order's currency and language. */
    public static function order(SystemConfigService $config, OrderEntity $order): void
    {
        self::boot($config, $order->getSalesChannelId());
        $comma = !str_starts_with((string) ($order->getLanguage()?->getLocale()?->getCode() ?? 'en-GB'), 'en');
        $payment = $order->getTransactions()?->last()?->getPaymentMethod();
        $gateway = $payment !== null ? self::gateway($payment) : null;
        Wp::request(null, null, [
            'symbol' => $order->getCurrency()?->getSymbol() ?? '',
            'iso' => $order->getCurrency()?->getIsoCode() ?? 'EUR',
            'decimals' => $order->getItemRounding()?->getDecimals() ?? 2,
            'decimal' => $comma ? ',' : '.',
            'thousand' => $comma ? '.' : ',',
            'position' => $comma ? 'right_space' : 'left',
        ], $gateway !== null ? ['chosen_payment_method' => $gateway->id] : [], $gateway !== null ? [$gateway->id => $gateway] : []);
    }

    /** What the extension told the customer (wc_add_notice) as errors of the cart: an error blocks the order. */
    public static function errors(ErrorCollection $errors): void
    {
        foreach (Wp::takeNotices() as $notice) {
            $message = trim(wp_kses($notice['message'], ['strong' => [], 'b' => [], 'em' => [], 'i' => [], 'br' => []]));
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


def _check_php(ns, hooked):
    item = next((h for h in ITEM_CHECKS if h in hooked), None)
    if item == "woocommerce_update_cart_validation":
        per_item = "$ok = apply_filters('woocommerce_update_cart_validation', true, $key, $values, $values['quantity']);"
    elif item:
        per_item = ("$ok = apply_filters('woocommerce_add_to_cart_validation', true, $values['product_id'], $values['quantity'], "
                    "$values['variation_id'], $values['variation']);")
    else:
        per_item = ""
    items = ("""        // each line as WooCommerce checks a quantity the customer sets: a false answer without a notice of its own is one
        foreach ($cart->get_cart() as $key => $values) {
            $before = \\count(\\Zx\\Wp\\Wp::$notices);
            %s
            if (!$ok && \\count(\\Zx\\Wp\\Wp::$notices) === $before) {
                wc_add_notice(sprintf('%%s cannot be bought in this quantity.', $values['data']->get_name()), 'error');
            }
        }
""" % per_item) if per_item else ""
    check = "        do_action('woocommerce_check_cart_items');\n" if "woocommerce_check_cart_items" in hooked else ""
    return ("""<?php declare(strict_types=1);

namespace %(ns)s\\Bridge;

use Shopware\\Core\\Checkout\\Cart\\Cart;
use Shopware\\Core\\Checkout\\Cart\\CartValidatorInterface;
use Shopware\\Core\\Checkout\\Cart\\Error\\ErrorCollection;
use Shopware\\Core\\System\\SalesChannel\\SalesChannelContext;
use Shopware\\Core\\System\\SystemConfig\\SystemConfigService;

/**
 * WooCommerce checks a cart on its hooks (a line's quantity, then woocommerce_check_cart_items): this
 * validator fires them, and every notice the extension adds is an error of the shop's cart (an error
 * notice blocks the order, as in WooCommerce).
 */
class CartCheck implements CartValidatorInterface
{
    public function __construct(private readonly SystemConfigService $config)
    {
    }

    public function validate(Cart $shopCart, ErrorCollection $errors, SalesChannelContext $context): void
    {
        $cart = Woo::request($this->config, $context, $shopCart);
%(items)s%(check)s        Woo::errors($errors);
    }
}
""" % {"ns": ns, "items": items, "check": check}).encode("utf-8")


def _quantity_php(ns, hooked):
    def f(hook, value):
        return "apply_filters('%s', %s, $product)" % (hook, value) if hook in hooked else value
    classic = any(h in hooked for h in QUANTITY[:4])
    if classic:
        lines = """            $args = [
                'input_value' => %(min)s,
                'min_value' => %(min)s,
                'max_value' => %(max)s,
                'step' => %(step)s,
            ];
            $args = %(args)s;""" % {"min": f("woocommerce_quantity_input_min", "$product->get_min_purchase_quantity()"),
                                    "max": f("woocommerce_quantity_input_max", "$product->get_max_purchase_quantity()"),
                                    "step": f("woocommerce_quantity_input_step", "$entity->getPurchaseSteps() ?? 1"),
                                    "args": f("woocommerce_quantity_input_args", "$args")}
    else:
        lines = """            $args = [
                'min_value' => %(min)s,
                'max_value' => %(max)s,
                'step' => %(step)s,
            ];""" % {"min": f("woocommerce_store_api_product_quantity_minimum", "$product->get_min_purchase_quantity()"),
                     "max": f("woocommerce_store_api_product_quantity_maximum", "$product->get_max_purchase_quantity()"),
                     "step": f("woocommerce_store_api_product_quantity_multiple_of", "$entity->getPurchaseSteps() ?? 1")}
    return ("""<?php declare(strict_types=1);

namespace %(ns)s\\Bridge;

use Shopware\\Core\\Content\\Product\\SalesChannel\\SalesChannelProductEntity;
use Shopware\\Core\\System\\SalesChannel\\Entity\\SalesChannelEntityLoadedEvent;
use Shopware\\Core\\System\\SystemConfig\\SystemConfigService;
use Symfony\\Component\\EventDispatcher\\EventSubscriberInterface;

/**
 * WooCommerce asks its quantity hooks how many of a product may be bought (the quantity field, its
 * minimum, maximum and steps). This subscriber asks them when the shop loads a product, and the answer
 * is the product's minimum, maximum and steps of purchase: the storefront's quantity field and the
 * shop's own cart follow it.
 */
class Quantity implements EventSubscriberInterface
{
    public function __construct(private readonly SystemConfigService $config)
    {
    }

    public static function getSubscribedEvents(): array
    {
        return ['sales_channel.product.loaded' => 'onProductsLoaded'];
    }

    public function onProductsLoaded(SalesChannelEntityLoadedEvent $event): void
    {
        Woo::request($this->config, $event->getSalesChannelContext(), null);
        foreach ($event->getEntities() as $entity) {
            if (!$entity instanceof SalesChannelProductEntity) {
                continue;
            }
            $product = $entity->getParentId() !== null ? new \\WC_Product_Variation($entity) : new \\WC_Product($entity);
            \\Zx\\Wp\\Wp::$post = $product->get_id();
%(lines)s
            $min = max(1, (int) ($args['min_value'] ?? 1));
            $step = max(1, (int) ($args['step'] ?? 1));
            $max = (int) ($args['max_value'] ?? -1);
            $entity->setMinPurchase($min);
            $entity->setPurchaseSteps($step);
            if ($max > 0) {
                $entity->setMaxPurchase($max);
                try {
                    // the shop's own subscriber may have computed it from the stock already: the lower of both
                    $entity->setCalculatedMaxPurchase(min($max, $entity->getCalculatedMaxPurchase()));
                } catch (\\Error) {
                    // not yet: the shop computes it from the maximum set here
                }
            }
        }
        \\Zx\\Wp\\Wp::$post = null;
    }
}
""" % {"ns": ns, "lines": lines}).encode("utf-8")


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
    r = info.get("reach") or {}
    lines = ["  woocommerce   %s %s (%s)" % (head.get("Plugin Name", "?"), head.get("Version", ""), info["main"]),
             "  reach         %d of %d functions and methods in %d of %d PHP files can run in the shop (wp-admin, AJAX and templates not)"
             % (r.get("functionsReached", 0), r.get("functions", 0), r.get("filesRun", 0), r.get("files", 0))]
    seen = set()
    for h in info["hooks"]:
        if h["carried"] and (h["place"], h["hook"]) not in seen:
            seen.add((h["place"], h["hook"]))
            lines.append("    %-9s %-48s %s" % (h["place"], h["hook"], h["note"]))
    by_note = {}
    for h in info["hooks"]:
        if not h["carried"]:
            by_note.setdefault(h["note"], []).append(h["hook"])
    for note, hooks in sorted(by_note.items(), key=lambda kv: -len(kv[1])):
        names = sorted(set(hooks))
        lines.append("    not       %-48s %s" % (", ".join(names[:2]) + (" +%d" % (len(names) - 2) if len(names) > 2 else ""), note))
    for oid, spec in info["options"].items():
        if spec["type"] == "json":
            lines.append("    option    %-48s its own shape: set in the configuration's JSON, else what the extension writes on activation" % oid)
        else:
            lines.append("    option    %-48s %s, default %r" % (oid, spec["type"], spec["default"]))
    for n, at in sorted(info["missingFunctions"].items()):
        lines.append("    stub      %-48s not in the runtime: ends the hook if reached (%s)" % (n + "()", at))
    for n, at in sorted(info["missingClasses"].items()):
        lines.append("    stub      %-48s class not in the runtime: ends the hook if reached (%s)" % (n, at))
    if info["optional"]:
        lines.append("    optional  %d integrations the extension tests for first (%s): absent, it takes its own other way"
                     % (len(info["optional"]), ", ".join(info["optional"][:4]) + (", ..." if len(info["optional"]) > 4 else "")))
    return lines
