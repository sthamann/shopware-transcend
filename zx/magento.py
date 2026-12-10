"""Magento 2 modules into the same format as Shopware plugins.

A Magento 2 module is PHP wired by XML: di.xml (preferences, constructor arguments, plugins on other
classes' methods), events.xml (observers), sales.xml (totals collectors), system.xml with config.xml (the
admin configuration and its defaults). `zx` reads it (never runs it) and writes a Shopware plugin around
it, the bridge:

    port/magento/<Vendor_Module>/  the module, byte for byte, with port.json (what its XML says, read once:
                             di, events, totals, the configuration's paths) and descriptor.json
    port/magento/runtime/    the Magento API the module calls (zx/mgkit): object manager with plugins,
                             events, configuration, quote over the shop's cart, order over its order,
                             sales rules with their actions, a tax calculation
    port/kit/                the port contract every carried platform shares (zx/portkit)
    port/ports.json          the bundle: its extensions, their places, prefixes and checkout fields
    src/Bridge/*.php         a cart processor (the totals collectors), a cart validator (the observers that
                             may stop an order, the plugins that remove payment or shipping methods), an
                             order subscriber (the observers of a placed order)

The bridge is written by zx/port.py, the same for every platform with a runtime of its own (zx/woo.py writes
WooCommerce's); several modules, and extensions of other platforms, go into one bridge with `zx bundle`.

From there it is a Shopware plugin like any: `zx host` runs it in a host next to the shop, the bus carries
the shop's objects to it at those places, the Lean document states what it does. Every observer, plugin,
preference and route of the module is placed or named as not carried, with the reason; every Magento class
it uses that the runtime does not define is named before anything runs.
"""
from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET

from . import surfaces as S

KIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mgkit")
RUNTIME = ("Mg.php", "di.php", "framework.php", "sales.php", "tax.php", "Port.php")

# event -> (place in the shop, what the bridge does there)
PLACES = {
    "sales_quote_collect_totals_before": ("cart", "fired by the cart processor before the totals collectors"),
    "sales_quote_address_collect_totals_before": ("cart", "fired by the cart processor before the totals collectors"),
    "sales_quote_address_collect_totals_after": ("cart", "fired by the cart processor after the totals collectors"),
    "sales_quote_collect_totals_after": ("cart", "fired by the cart processor after the totals collectors"),
    "checkout_submit_before": ("check", "fired by the cart validator; an exception is an error of the cart and blocks the order"),
    "sales_model_service_quote_submit_before": ("check", "fired by the cart validator (an exception blocks the order) and when the order is placed (data it sets on the order is kept)"),
    "sales_order_place_before": ("order", "fired when the shop's order is placed (checkout.order.placed)"),
    "sales_order_place_after": ("order", "fired when the shop's order is placed (checkout.order.placed)"),
    "sales_model_service_quote_submit_success": ("order", "fired when the shop's order is placed (checkout.order.placed)"),
    "checkout_submit_all_after": ("order", "fired when the shop's order is placed (checkout.order.placed)"),
    "checkout_onepage_controller_success_action": ("order", "fired when the shop's order is placed (checkout.order.placed)"),
    "sales_order_save_after": ("order", "fired once, when the shop's order is placed; later saves are the shop's"),
    "sales_order_save_commit_after": ("order", "fired once, when the shop's order is placed; later saves are the shop's"),
    "payment_method_is_active": ("payment", "asked for each payment method by the cart validator; a method it turns off is blocked"),
}
NOT_CARRIED = [
    (re.compile(r"^(admin_|adminhtml_|backend_|admin_system_config)"), "the Magento admin; the shop's administration has its own pages"),
    (re.compile(r"^(controller_action_|controller_front_)"), "a storefront request of Magento (its controllers); the shop has its own"),
    (re.compile(r"^(layout_|core_layout_|view_block_|page_block_|cms_)"), "a Magento template or layout; the shop renders Twig (not carried)"),
    (re.compile(r"^(email_|sales_order_.*_email|newsletter_)"), "a Magento mail; the shop sends its own mails (Settings > Email templates)"),
    (re.compile(r"^(sales_order_(invoice|creditmemo|shipment)|sales_order_payment_(pay|refund|capture))"), "invoices, credit memos and shipments of Magento; the shop has its own documents and states"),
    (re.compile(r"^(checkout_type_multishipping|multishipping)"), "Magento's multishipping checkout; the shop has none"),
    (re.compile(r"^(customer_login|customer_logout|customer_register|customer_save|customer_address)"), "a customer account event (not carried yet)"),
    (re.compile(r"^(checkout_cart_|sales_quote_(add|remove|product|item)|sales_quote_merge|checkout_allow_guest)"), "a cart item event (not carried yet)"),
    (re.compile(r"^(catalog_|catalogrule_|catalog_product)"), "a catalog event (not carried yet)"),
    (re.compile(r"^(salesrule_|sales_quote_address_discount)"), "a cart price rule of Magento; the shop has its own promotions"),
    (re.compile(r"^payment_cart_collect"), "PayPal's line items of Magento's payment cart; the shop's payment handlers read its cart"),
]
# plugin targets the bridge calls (place, what it does)
PLUGIN_PLACES = {
    "Magento\\Payment\\Model\\MethodList": ("payment", "asked by the cart validator; a payment method it removes is blocked (the shop switches to another)"),
    "Magento\\Shipping\\Model\\Rate\\Result": ("shipping", "asked by the cart validator with the shop's shipping methods; a method it removes is blocked"),
    "Magento\\Quote\\Model\\Quote\\Address": ("shipping", "asked by the cart validator for the address's rates (the shop's shipping methods); a rate it removes is blocked"),
    "Magento\\Quote\\Model\\PaymentMethodManagement": ("payment", "asked by the cart validator for the checkout's payment methods; a method it removes is blocked"),
    "Magento\\Quote\\Api\\PaymentMethodManagementInterface": ("payment", "asked by the cart validator for the checkout's payment methods; a method it removes is blocked"),
    "Magento\\Quote\\Model\\ShippingAddressManagementInterface": ("check", "asked by the cart validator with the customer's shipping address, as the checkout assigns it: an exception blocks the order"),
    "Magento\\Quote\\Model\\ShippingAddressManagement": ("check", "asked by the cart validator with the customer's shipping address, as the checkout assigns it: an exception blocks the order"),
    "Magento\\Quote\\Api\\BillingAddressManagementInterface": ("check", "asked by the cart validator with the customer's billing address, as the checkout assigns it: an exception blocks the order"),
    "Magento\\Quote\\Model\\BillingAddressManagement": ("check", "asked by the cart validator with the customer's billing address, as the checkout assigns it: an exception blocks the order"),
}
# Magento's source models for the admin configuration -> the shop's entity
SOURCE_ENTITIES = [
    (re.compile(r"Magento\\Payment\\Model\\Config\\Source\\|Magento\\Payment\\Model\\Config\\Source"), "payment_method"),
    (re.compile(r"Magento\\(Shipping|OfflineShipping)\\Model\\Config\\Source\\(Allmethods|Allspecificcarriers|Carriers)"), "shipping_method"),
    (re.compile(r"Magento\\(Directory\\Model\\Config\\Source\\Country|Config\\Model\\Config\\Source\\Locale\\Country)"), "country"),
    (re.compile(r"Magento\\Customer\\Model\\(Config\\Source\\Group|Customer\\Source\\Group|ResourceModel\\Group\\Collection|Customer\\Attribute\\Source\\Group)"), "customer_group"),
    (re.compile(r"Magento\\Tax\\Model\\TaxClass\\Source\\Product"), "tax"),
    (re.compile(r"Magento\\Config\\Model\\Config\\Source\\Locale\\Currency"), "currency"),
    (re.compile(r"Magento\\Cms\\Model\\Config\\Source\\Page"), "cms_page"),
]
_USE = re.compile(r"^\s*use\s+([^;{}]+);", re.M)
_FQCN = re.compile(r"(?<![\w$])\\?((?:Magento|Psr)\\[A-Za-z_][\w\\]*[A-Za-z0-9_])")
_DECL = re.compile(r"\b(?:abstract\s+|final\s+|readonly\s+)*(class|interface|trait|enum)\s+([A-Za-z_]\w*)")
_NS = re.compile(r"^\s*namespace\s+([^;{\s]+)\s*[;{]", re.M)
_MGKIT = None


def root_of(files):
    """The module's root in a package: the folder of registration.php with etc/module.xml (a repository may keep it in src/)."""
    best = None
    for p in files:
        if p == "registration.php" or p.endswith("/registration.php"):
            d = p[: -len("registration.php")]
            if d + "etc/module.xml" in files and (best is None or len(d) < len(best)):
                best = d
    return best


def is_magento(files):
    if "port/ports.json" in files or (b"shopware-platform-plugin" in files.get("composer.json", b"")):
        return False      # a Shopware plugin, a port bridge with modules inside it among them
    r = root_of(files)
    return r is not None and b"ComponentRegistrar" in files[r + "registration.php"]


def module_files(files):
    r = root_of(files) or ""
    return {p[len(r):]: v for p, v in files.items() if p.startswith(r) and not re.search(r"(^|/)(\.git|\.github|Test|tests?)/", p[len(r):])}


def _xml(data):
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        return None


def _xsi(el):
    return el.get("{http://www.w3.org/2001/XMLSchema-instance}type") or el.get("xsi:type") or "string"


def _argument(el):
    t = _xsi(el)
    if t == "array":
        return {"xsi": "array", "value": {i.get("name"): _argument(i) for i in el.findall("item")}}
    v = (el.text or "").strip()
    out = {"xsi": t, "value": v}
    if t == "object" and el.get("shared") == "false":
        out["shared"] = False
    return out


def _cls(name):
    return (name or "").strip().lstrip("\\")


def di(files):
    """di.xml of the areas the shop's requests are (global and frontend; webapi_rest for the Store API too)."""
    out = {"preferences": {}, "types": {}, "virtualTypes": {}}
    for area in ("etc/di.xml", "etc/frontend/di.xml", "etc/webapi_rest/di.xml"):
        root = _xml(files[area]) if area in files else None
        if root is None:
            continue
        for p in root.findall("preference"):
            out["preferences"][_cls(p.get("for"))] = _cls(p.get("type"))
        for t in root.findall("type"):
            spec = out["types"].setdefault(_cls(t.get("name")), {"arguments": {}, "plugins": []})
            args = t.find("arguments")
            for a in (args.findall("argument") if args is not None else []):
                spec["arguments"][a.get("name")] = _argument(a)
            for pl in t.findall("plugin"):
                spec["plugins"] = [x for x in spec["plugins"] if x["name"] != pl.get("name")]
                spec["plugins"].append({"name": pl.get("name"), "type": _cls(pl.get("type")), "sortOrder": int(pl.get("sortOrder") or 0),
                                        "disabled": (pl.get("disabled") or "").lower() == "true", "area": area})
        for v in root.findall("virtualType"):
            args = v.find("arguments")
            out["virtualTypes"][_cls(v.get("name"))] = {"type": _cls(v.get("type")), "arguments": {
                a.get("name"): _argument(a) for a in (args.findall("argument") if args is not None else [])}}
    return out


def events(files):
    out = {}
    for area in ("etc/events.xml", "etc/frontend/events.xml", "etc/webapi_rest/events.xml"):
        root = _xml(files[area]) if area in files else None
        for e in (root.findall("event") if root is not None else []):
            name = (e.get("name") or "").lower()
            for o in e.findall("observer"):
                out.setdefault(name, [])
                out[name] = [x for x in out[name] if x["name"] != o.get("name")]
                out[name].append({"name": o.get("name"), "instance": _cls(o.get("instance")), "method": o.get("method") or "execute",
                                  "disabled": (o.get("disabled") or "").lower() == "true", "shared": (o.get("shared") or "").lower() != "false",
                                  "area": area})
    return out


def not_carried_areas(files):
    """Events and plugins of the module's other areas: the Magento admin, cron, its own web API."""
    out = []
    for area, why in (("etc/adminhtml/", "the Magento admin"), ("etc/crontab/", "Magento's cron")):
        for kind in ("events.xml", "di.xml"):
            p = area + kind
            root = _xml(files[p]) if p in files else None
            if root is None:
                continue
            for e in root.iter("event"):
                out.append({"kind": "event", "name": e.get("name"), "why": why})
            for t in root.iter("type"):
                for pl in t.findall("plugin"):
                    out.append({"kind": "plugin", "name": "%s (%s)" % (_cls(t.get("name")), pl.get("name")), "why": why})
    return out


def totals(files):
    root = _xml(files["etc/sales.xml"]) if "etc/sales.xml" in files else None
    out, other = [], []
    for sec in (root.findall("section") if root is not None else []):
        for grp in sec.findall("group"):
            for it in grp.findall("item"):
                spec = {"code": it.get("name"), "instance": _cls(it.get("instance")), "sort": int(it.get("sort_order") or 0)}
                (out if sec.get("name") == "quote" and grp.get("name") == "totals" else other).append(dict(spec, section=sec.get("name")))
    return out, other


def defaults(files):
    root = _xml(files["etc/config.xml"]) if "etc/config.xml" in files else None
    out = {}
    d = root.find("default") if root is not None else None

    def walk(el, path):
        kids = list(el)
        if not kids:
            out["/".join(path)] = (el.text or "").strip()
        for k in kids:
            walk(k, path + [k.tag])
    for sec in (d if d is not None else []):
        walk(sec, [sec.tag])
    return out


def _source_options(files, model):
    """Options of a source model of the module itself: the literal value/label pairs of its toOptionArray()."""
    m = re.match(r"^\\?([A-Za-z_][\w\\]*)$", model or "")
    if not m:
        return {}
    for p, data in files.items():
        if p.endswith(".php") and p[:-4].replace("/", "\\").endswith(m.group(1).split("\\", 2)[-1]):
            text = data.decode("utf-8", "replace")
            opts = {}
            for om in re.finditer(r"""['"]value['"]\s*=>\s*(?:self::|static::)?['"]?([\w.-]+)['"]?\s*,\s*['"]label['"]\s*=>\s*(?:__\()?\s*['"]([^'"]+)['"]""", text):
                opts[om.group(1)] = om.group(2)
            if not opts:
                for om in re.finditer(r"""['"]([\w.-]+)['"]\s*=>\s*__\(\s*['"]([^'"]+)['"]""", text):
                    opts[om.group(1)] = om.group(2)
            return opts
    return {}


def surfaces(files):
    """The admin configuration (system.xml with config.xml's defaults) and the admin menu, in the neutral model.
    Each field keeps its Magento path in `source.path`; its key is unique in the module (the field id, or group_field)."""
    out = []
    dflt = defaults(files)
    root = _xml(files["etc/adminhtml/system.xml"]) if "etc/adminhtml/system.xml" in files else None
    raw = []
    for sec in (root.iter("section") if root is not None else []):
        for grp in sec.findall("group"):
            fields = []
            for f in grp.findall("field"):
                fields.append(f)
            raw.append((sec, grp, fields, grp.findall("group")))
    paths = [[sec.get("id"), grp.get("id")] + ([sub.get("id")] if sub is not None else []) + [f.get("id")]
             for sec, grp, fields, subs in raw for sub, flds in [(None, fields)] + [(x, x.findall("field")) for x in subs] for f in flds]

    def unique_key(parts):
        # the field id where it is unique in the module, else as many groups before it as make it unique
        for n in range(1, len(parts) + 1):
            if sum(1 for p in paths if p[-n:] == parts[-n:]) == 1:
                return "_".join(parts[-n:])
        return "_".join(parts)
    for sec, grp, fields, subs in raw:
        groups = [(grp, fields, [grp.get("id")])] + [(s, s.findall("field"), [grp.get("id"), s.get("id")]) for s in subs]
        for g, flds, gpath in groups:
            out_fields = []
            for f in flds:
                path = "/".join([sec.get("id")] + gpath + [f.get("id")])
                mtype = f.get("type") or "text"
                src = (f.findtext("source_model") or "").strip().lstrip("\\")
                backend = (f.findtext("backend_model") or "").strip()
                frontend = (f.findtext("frontend_model") or "").strip()
                t = {"text": "text", "textarea": "textarea", "obscure": "password", "password": "password", "multiselect": "multiselect",
                     "date": "date", "time": "text", "editor": "textarea"}.get(mtype, "text")
                options, entity = {}, None
                if mtype in ("select", "multiselect", "radios"):
                    t = "multiselect" if mtype == "multiselect" else "select"
                    if t == "select" and src.endswith(("Yesno", "Enabledisable")):
                        t = "bool"
                    else:
                        entity = next((e for rx, e in SOURCE_ENTITIES if rx.search(src)), None)
                        options = {o.get("value") if o.get("value") is not None else (o.text or ""): (o.text or "").strip() for o in f.iter("option")}
                        if not options and not entity:
                            options = _source_options(files, src)
                            if not options and src.endswith("Allspecificcountries"):
                                options = {"0": "All Allowed Countries", "1": "Specific Countries"}
                            if not options and src.endswith("Yesnocustom"):
                                options = {"1": "Yes", "0": "No", "2": "Specified"}
                if "ArraySerialized" in backend or "FieldArray" in frontend or "Serialized" in backend:
                    t = "json"
                    comment = (f.findtext("comment") or "").strip()
                    f_help = "Rows as Magento stores them, JSON ({\"_1\": {...}, \"_2\": {...}}). Payment methods by Magento's codes: cashondelivery, banktransfer, checkmo, or the shop's technical name without payment_."
                    f.set("zx-help", (re.sub(r"<[^>]+>", "", comment) + " " if comment else "") + f_help)
                validate = f.findtext("validate") or ""
                if t == "text" and re.search(r"validate-(number|digits|zero-or-greater|greater-than-zero|not-negative-number)", validate):
                    t = "int" if "digits" in validate and "number" not in validate else "float"
                if mtype in ("button", "label", "link") or (frontend and t == "text" and not f.findtext("label")):
                    continue
                key = unique_key([sec.get("id")] + gpath + [f.get("id")])
                fld = S.field(key, t, (f.findtext("label") or f.get("id")).strip(), dflt.get(path) if not entity else None,
                              f.get("zx-help") or re.sub(r"<[^>]+>", "", (f.findtext("comment") or "").strip()), options, False,
                              {"platform": "magento2", "path": path, "type": mtype, "sourceModel": src, "default": dflt.get(path)})
                if entity:
                    fld["entity"] = entity
                out_fields.append(fld)
            if out_fields:
                out.append(S.settings("%s: %s" % ((sec.findtext("label") or sec.get("id")).strip(), (g.findtext("label") or g.get("id")).strip()),
                                      out_fields, {"platform": "magento2", "section": sec.get("id"), "group": "/".join(gpath)}))
    menus = []
    menu = _xml(files["etc/adminhtml/menu.xml"]) if "etc/adminhtml/menu.xml" in files else None
    for a in (menu.iter("add") if menu is not None else []):
        menus.append({"key": a.get("id"), "label": a.get("title") or a.get("id"), "action": a.get("action")})
    if menus:
        out.append({"kind": "admin", "title": "Administration", "items": menus})
    return out


def _mgkit():
    """Classes and interfaces the runtime defines."""
    global _MGKIT
    if _MGKIT is None:
        _MGKIT = set()
        for f in [f for f in RUNTIME if f != "Port.php"]:
            with open(os.path.join(KIT, f), encoding="utf-8") as fh:
                text = fh.read()
            spans = [(m.start(), m.group(1)) for m in _NS.finditer(text)]
            for m in _DECL.finditer(text):
                ns = ""
                for at, name in spans:
                    if at < m.start():
                        ns = name
                _MGKIT.add((ns + "\\" + m.group(2)).lstrip("\\"))
    return _MGKIT


def references(text):
    """Magento classes a PHP file names: its use statements and fully qualified names."""
    out = set()
    for m in _USE.finditer(text):
        for part in m.group(1).split(","):
            name = part.strip().split(" as ")[0].strip().lstrip("\\")
            if name.startswith(("Magento\\", "Psr\\")) and not name.startswith("function "):
                out.add(name)
    for m in _FQCN.finditer(text):
        out.add(m.group(1))
    return out


def classes(files, namespaces):
    """The module's classes: name -> file."""
    out = {}
    for p, data in files.items():
        if not p.endswith(".php"):
            continue
        text = data.decode("utf-8", "replace")
        ns = _NS.search(text)
        for m in _DECL.finditer(text):
            out[((ns.group(1) + "\\") if ns else "") + m.group(2)] = p
            break
    return out


def module_name(files):
    root = _xml(files["etc/module.xml"]) if "etc/module.xml" in files else None
    m = root.find("module") if root is not None else None
    return m.get("name") if m is not None else "Vendor_Module"


def namespaces(files, module):
    comp = {}
    if "composer.json" in files:
        try:
            comp = json.loads(files["composer.json"])
        except ValueError:
            comp = {}
    out = {}
    for prefix, path in ((comp.get("autoload") or {}).get("psr-4") or {}).items():
        path = path[0] if isinstance(path, list) else path
        out[prefix] = (path or "").strip("/")
    if not out:
        out[module.replace("_", "\\") + "\\"] = ""
    return out, comp


SALES_RULE_ARGS = [("Magento\\SalesRule\\Model\\Rule\\Action\\Discount\\CalculatorFactory", "discountRules", "sales rule action"),
                   ("Magento\\SalesRule\\Model\\Validator\\Pool", "validators", "sales rule validator")]


def _flat(arg, prefix=""):
    """(name, class) of a di argument's items (_argument): strings and objects, nested arrays too."""
    if not isinstance(arg, dict):
        return
    if arg.get("xsi") == "array":
        for k, v in (arg.get("value") or {}).items():
            yield from _flat(v, k)
    elif arg.get("xsi") in ("string", "object") and re.match(r"^\\?[A-Za-z_][\w\\]+$", arg.get("value") or "") and "\\" in arg["value"]:
        yield prefix, _cls(arg["value"])


def sales_rules(info):
    """Does the module add to Magento's cart price rules (then the merchant's rules are its configuration)?"""
    return any(p["kind"] in ("sales rule action", "sales rule validator") for p in info["places"]) or \
        "salesrule_validator_process" in (info.get("events") or {})


def read(files):
    """-> what the module is, where each part of it runs in the shop and what is not carried."""
    files = module_files(files)
    module = module_name(files)
    ns, comp = namespaces(files, module)
    d = di(files)
    ev = events(files)
    tot, other_totals = totals(files)
    own = classes(files, ns)
    texts = {p: v.decode("utf-8", "replace") for p, v in files.items() if p.endswith(".php")}
    places, notes = [], []
    entry = set()
    for t in tot:
        places.append({"place": "cart", "kind": "total", "name": t["code"], "class": t["instance"],
                       "note": "totals collector of sales.xml, run by the cart processor: its amount is a line item of the cart"})
        entry.add(t["instance"])
    for t in other_totals:
        notes.append({"kind": "total", "name": "%s (%s)" % (t["code"], t["section"]), "why": "invoices and credit memos of Magento; the shop's documents take the order's line items"})
    for name, obs in sorted(ev.items()):
        place = PLACES.get(name)
        for o in obs:
            if o["disabled"]:
                continue
            if place:
                p, note = place
                if name == "sales_model_service_quote_submit_before":
                    src = texts.get(own.get(o["instance"], ""), "")
                    if "throw" not in src:
                        p, note = "order", "fired when the shop's order is placed: data it sets on the order is kept as the order's custom fields"
                places.append({"place": p, "kind": "observer", "name": name, "class": o["instance"], "note": note})
                entry.add(o["instance"])
            else:
                why = next((w for rx, w in NOT_CARRIED if rx.search(name)), None)
                if why is None and o["instance"] not in own:
                    why = "an observer of another vendor's class"
                notes.append({"kind": "observer", "name": name, "class": o["instance"],
                              "why": why or "an event the shop has no place for yet (not carried)"})
    runtime = _mgkit()
    # actions and validators a module adds to Magento's cart price rules: run by the runtime's rule engine
    # (Zx\Mg\SalesRules) with the merchant's rules (mgSalesRules)
    for target, arg, kind in SALES_RULE_ARGS:
        for name, cls in sorted(_flat((d["types"].get(target) or {}).get("arguments", {}).get(arg))):
            places.append({"place": "cart", "kind": kind, "name": name, "class": cls,
                           "note": "Magento's cart price rules with this action, as the merchant sets them (mgSalesRules)"})
            entry.add(cls)
    for target, spec in sorted(d["types"].items()):
        for pl in spec.get("plugins") or []:
            if pl["disabled"]:
                continue
            if target in PLUGIN_PLACES:
                p, note = PLUGIN_PLACES[target]
                places.append({"place": p, "kind": "plugin", "name": target, "class": pl["type"], "note": note})
                entry.add(pl["type"])
            elif target in runtime or target in own:
                places.append({"place": "inside", "kind": "plugin", "name": target, "class": pl["type"],
                               "note": "on a class the module's carried code uses: applied wherever it is called"})
            else:
                notes.append({"kind": "plugin", "name": target, "class": pl["type"], "why": _why_class(target)})
    for for_, type_ in sorted(d["preferences"].items()):
        if for_.startswith("Magento\\") and for_ not in runtime:
            notes.append({"kind": "preference", "name": for_, "class": type_, "why": _why_class(for_)})
    for n in not_carried_areas(files):
        notes.append(n)
    for p in files:
        if re.match(r"^etc/(frontend|adminhtml)/routes\.xml$", p):
            notes.append({"kind": "routes", "name": p, "why": "Magento controllers (%s); the shop's storefront and administration have their own routes" % p.split("/")[1]})
        if p == "etc/webapi.xml":
            notes.append({"kind": "web API", "name": p, "why": "Magento's REST API of the module; the shop's Store and Admin API are the shop's"})
        if p == "etc/crontab.xml":
            notes.append({"kind": "cron", "name": p, "why": "Magento's cron jobs; the shop's scheduled tasks (not carried yet)"})
        if p == "etc/db_schema.xml" or p.startswith("Setup/"):
            notes.append({"kind": "schema", "name": p, "why": "the module's tables and attributes; data it would keep there is the order's custom fields"})
    layouts = sorted(p for p in files if re.match(r"^view/(frontend|adminhtml|base)/(layout|templates|web)/", p))
    if layouts:
        notes.append({"kind": "storefront", "name": "%d layout, template and web files" % len(layouts),
                      "why": "Magento's layout XML, PHTML and Knockout; the shop renders Twig (not carried)"})
    # what the carried classes reach, and the Magento classes they use that the runtime does not define
    reach, todo = set(), list(entry)
    while todo:
        c = todo.pop()
        if c in reach or c not in own:
            continue
        reach.add(c)
        text = texts.get(own[c], "")
        for name in _own_refs(text, own):
            todo.append(name)
    missing = {}
    for c in sorted(reach):
        for ref in references(texts.get(own[c], "")):
            base = re.sub(r"(Factory|\\Proxy|\\Interceptor)$", "", ref)
            if base not in runtime and ref not in runtime and not ref.startswith("Psr\\Log"):
                missing.setdefault(ref, own[c])
    deps = sorted(k for k in (comp.get("require") or {}) if not k.startswith(("magento/", "php", "ext-", "lib-")))
    fields = checkout_fields(files)
    for f in fields:
        places.append({"place": "fields", "kind": "checkout field", "name": f["key"], "class": "quote." + f["key"],
                       "note": "the customer's comment of the shop's checkout" if f["kind"] == "comment" else
                       "the order's custom field zx_checkout." + f["key"] + " (the storefront has no input for it: set by an app or the administration)"})
    carried = sorted({p["place"] for p in places if p["place"] not in ("inside", "fields")})
    if not carried:
        # a plugin on a class only the module's own code would call: none of that code runs in the shop
        for p in [p for p in places if p["place"] == "inside"]:
            places.remove(p)
            notes.append({"kind": "plugin", "name": p["name"], "class": p["class"], "why": _why_class(p["name"])})
    return {"module": module, "namespaces": ns, "version": comp.get("version") or _module_version(files), "license": comp.get("license"),
            "description": comp.get("description") or "", "requires": deps, "di": d, "events": ev, "totals": tot,
            "places": places, "carried": carried, "notCarried": notes, "reach": sorted(reach), "missingClasses": missing, "checkoutFields": fields,
            "php": len(texts), "defaults": defaults(files)}


def _own_refs(text, own):
    names = set()
    ns = _NS.search(text)
    here = ns.group(1) if ns else ""
    for m in _USE.finditer(text):
        n = m.group(1).split(" as ")[0].strip().lstrip("\\")
        if n in own:
            names.add(n)
    for m in re.finditer(r"\\?([A-Z][\w]*(?:\\[A-Z]\w*)+)", text):
        if m.group(1) in own:
            names.add(m.group(1))
    for m in re.finditer(r"\b([A-Z]\w+)\b", text):
        n = here + "\\" + m.group(1)
        if n in own:
            names.add(n)
    return names


def _module_version(files):
    root = _xml(files["etc/module.xml"]) if "etc/module.xml" in files else None
    m = root.find("module") if root is not None else None
    return (m.get("setup_version") if m is not None else None) or "1.0.0"


def _why_class(name):
    short = name.split("\\")
    if any(x in name for x in ("\\Block\\", "\\ViewModel\\", "LayoutProcessor", "ConfigProvider", "\\Ui\\", "Hyva\\", "\\Pricing\\Render")):
        return "storefront or checkout UI of Magento (blocks, layout processors, Knockout); the shop renders Twig (not carried)"
    if "\\Controller\\" in name:
        return "a Magento controller; the shop's storefront and administration have their own"
    if re.search(r"(Payment|Shipping|Billing|Guest)\w*(Information)?Management|QuoteManagement|CartManagement|TotalsConverter|CartTotalRepository", name):
        return "Magento's checkout service or REST API; the shop's checkout and Store API are the shop's"
    if re.search(r"Repository|ResourceModel|Collection|Factory$", name):
        return "Magento's storage; the shop's data is read and written through the shop"
    if re.search(r"Creditmemo|Invoice|Shipment", name):
        return "invoices, credit memos and shipments of Magento; the shop has its own documents"
    if re.search(r"Pricing|Price|Currency|Format", name):
        return "Magento's catalog price rendering; the shop computes and rounds prices itself (Settings > Currencies)"
    if re.search(r"Customer|Account|Registration|Login", name):
        return "Magento's customer accounts (not carried yet)"
    if re.search(r"SalesRule|CatalogRule", name):
        return "Magento's price rules; the shop's promotions are the shop's"
    if short[0] not in ("Magento",):
        return "another vendor's class (%s)" % short[0]
    return "a Magento class the bridge does not call (not carried)"


_TEXTUAL = {"text", "varchar", "mediumtext", "longtext", "date", "datetime", "timestamp"}
_SETUP_COL = re.compile(r"addColumn\(\s*\$\w+->getTable\(\s*['\"](quote|sales_order)['\"]\s*\)\s*,\s*['\"](\w+)['\"](.{0,400}?)\)\s*;", re.S)


_SETUP_ATTR = re.compile(r"addAttribute\(\s*'(quote|order)'\s*,\s*(?:'(\w+)'|[\w\\]+::(\w+))\s*,\s*(\[[^\]]*\])", re.S)


def checkout_fields(files):
    """The checkout's fields of a module: columns it adds to the quote and the order (db_schema.xml, or its setup
    scripts) that are no amounts. One named as the order's comment is the customer's comment of the shop."""
    quote, order = {}, set()
    root = _xml(files["etc/db_schema.xml"]) if "etc/db_schema.xml" in files else None
    for t in (root.findall("table") if root is not None else []):
        for c in t.findall("column"):
            typ = c.get("{http://www.w3.org/2001/XMLSchema-instance}type") or ""
            if t.get("name") == "quote":
                quote[c.get("name")] = typ
            elif t.get("name") == "sales_order":
                order.add(c.get("name"))
    consts = {}
    for p, v in files.items():
        if p.endswith(".php"):
            for m in re.finditer(r"const\s+(\w+)\s*=\s*'([\w]+)'", v.decode("utf-8", "replace")):
                consts.setdefault(m.group(1), m.group(2))
    for p, v in files.items():
        if p.startswith("Setup/") and p.endswith(".php"):
            text = v.decode("utf-8", "replace")
            for m in _SETUP_COL.finditer(text):
                typ = re.search(r"TYPE_(\w+)", m.group(3))
                if m.group(1) == "quote":
                    quote[m.group(2)] = (typ.group(1).lower() if typ else "text")
                else:
                    order.add(m.group(2))
            # QuoteSetup / SalesSetup: addAttribute('quote'|'order', name or Class::CONSTANT, ['type' => ...])
            for m in _SETUP_ATTR.finditer(text):
                name = m.group(2) or consts.get(m.group(3) or "")
                if not name:
                    continue
                typ = re.search(r"TYPE_(\w+)|'type'\s*=>\s*'(\w+)'", m.group(4))
                typ = (typ.group(1) or typ.group(2)).lower() if typ else "text"
                if m.group(1) == "quote":
                    quote[name] = typ
                else:
                    order.add(name)
    out = []
    for name, typ in sorted(quote.items()):
        if name not in order or typ not in _TEXTUAL:
            continue
        comment = bool(re.search(r"(order_?)?(comment|note)s?$", name)) and "deliver" not in name
        out.append({"key": name, "kind": "comment" if comment else "field", "type": typ})
    return out


def studly(text):
    return "".join(w[:1].upper() + w[1:] for w in re.split(r"[^0-9A-Za-z]+", text) if w)


def config_fields(model):
    """system.xml path -> {key: the shop's config name, type, entity} of the bridge's configuration."""
    out = {}
    for s in model:
        if s["kind"] != "settings":
            continue
        for f in s["fields"]:
            out[f["source"]["path"]] = {"key": S.camel(f["key"]), "type": f["type"], **({"entity": f["entity"]} if f.get("entity") else {})}
    return out


def extension(files, folder=""):
    """-> the module for the port bridge (zx/port.py): its files under port/, its configuration, its descriptor."""
    from . import port
    mod_files = module_files(files)
    info = read(files)
    module = info["module"]
    model = surfaces(mod_files)
    title = module.replace("_", " ")
    d = "magento/" + module
    out = {}
    for path, data in mod_files.items():
        out[d + "/module/" + path] = data
    fields = config_fields(model)
    conf = {"module": module, "version": info["version"], "namespaces": info["namespaces"], "di": info["di"], "events": info["events"],
            "totals": info["totals"], "fields": fields, "defaults": info["defaults"], "checkoutFields": info["checkoutFields"]}
    out[d + "/port.json"] = (json.dumps(conf, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    rep = {k: info[k] for k in ("module", "version", "license", "requires", "places", "carried", "notCarried", "reach", "missingClasses", "php", "checkoutFields")}
    out[d + "/report.json"] = (json.dumps(rep, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    further = S.settings("Magento: further configuration", [S.field(
        "mgConfig", "textarea", "Further Magento configuration (JSON)", None,
        "Configuration paths the module reads that its system.xml does not declare, as a JSON object: "
        "{\"section/group/field\": \"value\"}. Paths of the fields above are set above.")] + ([S.field(
        "mgSalesRules", "textarea", "Magento cart price rules (JSON)", None,
        "The module adds to Magento's cart price rules; Magento keeps the rules in its database, here they are a JSON "
        "list of rows of its salesrule table: [{\"rule_id\": 1, \"name\": \"Gift\", \"simple_action\": \"add_gift\", "
        "\"discount_amount\": 1, \"gift_sku\": \"SW10002\", \"coupon_code\": null, \"customer_group_ids\": [], "
        "\"conditions\": {Magento's condition tree}, \"stop_rules_processing\": false}]. Actions: %s." % ", ".join(
            ["by_percent", "by_fixed", "cart_fixed"] + [p["name"] for p in info["places"] if p["kind"] == "sales rule action"]))]
        if sales_rules(info) else []),
        {"platform": "magento2", "section": "zx"})
    hooks = [{"name": p["name"], "kind": p["kind"], "place": p["place"], "class": p["class"], "note": p["note"]} for p in info["places"]]
    desc = port.descriptor("magento2", module, title, info["version"], hooks, info["notCarried"], model, info["checkoutFields"])
    xml = S.shopware_config_xml(model + [further])
    return {"id": module, "platform": "magento2", "platform_label": "a Magento 2 module", "name": "Mg" + studly(module),
            "ns": "Mg\\" + studly(module), "title": title, "version": info["version"], "license": info["license"],
            "description": info["description"] or "%s, a Magento 2 module, carried by TRANSCEND" % title,
            "package": "zx-magento/" + module.lower().replace("_", "-"),
            "origin": {"kind": "magento2-module", "module": module, "version": info["version"]},
            "dir": d, "files": out, "descriptor": desc, "report": "report.json", "info": dict(info, surfaces=model),
            "runtime": {"class": "Zx\\Mg\\Port", "file": "magento/runtime/Port.php"} if info["carried"] else None,
            "configXml": xml.encode("utf-8") if xml else None}


def kit(exts):
    """The Magento runtime of a bridge, once for all of its modules."""
    out = {}
    for f in RUNTIME:
        with open(os.path.join(KIT, f), "rb") as fh:
            out["magento/runtime/" + f] = fh.read()
    return out


def bridge(files, folder=""):
    """-> (name, files of the Shopware plugin that carries the module, what was read)."""
    from . import port
    ext = extension(files, folder)
    name, out = port.bridge([ext], kits={"magento2": kit})
    info = dict(ext["info"], name=name)
    return name, out, info


def settings_app(files):
    """-> (name, files) of a Shopware app made from the module's settings alone: for a module none of whose
    code has a place in the shop (all of it is admin, storefront UI, mails, ...), a host would run nothing.
    Its admin configuration is the app's; what it does in Magento is listed with the reasons in zx-port.json."""
    mod_files = module_files(files)
    info = read(files)
    name = "Mg" + studly(info["module"])
    model = surfaces(mod_files)
    title = info["module"].replace("_", " ")
    out = {"manifest.xml": S.app_manifest(name, title, info["description"] or
                                          "The settings of the Magento 2 module %s, ported by TRANSCEND (its code has no place in the shop)." % info["module"],
                                          info["version"] or "1.0.0").encode("utf-8")}
    xml = S.shopware_config_xml(model)
    if xml:
        out["Resources/config/config.xml"] = xml.encode("utf-8")
    out["Resources/zx-port.json"] = (json.dumps({"from": "magento2", "module": info["module"], "surfaces": model,
                                                 "places": info["places"], "notCarried": info["notCarried"]}, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    return name, out


def report(info):
    """Lines for the command line: what is carried where, what is not and why, what the runtime lacks."""
    lines = ["  magento       %s %s (%d PHP files)" % (info["module"], info.get("version") or "", info["php"])]
    if info["requires"]:
        lines.append("  requires      %s (not in the package: classes of it are missing)" % ", ".join(info["requires"]))
    seen = set()
    for p in info["places"]:
        k = (p["place"], p["kind"], p["name"], p["class"])
        if k not in seen:
            seen.add(k)
            lines.append("    %-9s %-10s %-44s %s" % (p["place"], p["kind"], p["name"][-44:], p["class"].split("\\")[-1]))
    by = {}
    for n in info["notCarried"]:
        by.setdefault(n["why"], []).append(n["name"])
    for why, names in sorted(by.items(), key=lambda kv: -len(kv[1])):
        names = sorted(set(names))
        lines.append("    not       %-55s %s" % ((", ".join(n.split("\\")[-1] for n in names[:2]) + (" +%d" % (len(names) - 2) if len(names) > 2 else ""))[:55], why))
    for n, at in sorted(info["missingClasses"].items()):
        lines.append("    stand-in  %-55s not in the runtime: a call ends the hook (%s)" % (n[-55:], at))
    return lines
