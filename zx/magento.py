"""Magento 2 modules into the same format as Shopware plugins.

A Magento 2 module is PHP wired by XML: di.xml (preferences, constructor arguments, plugins on other
classes' methods), events.xml (observers), sales.xml (totals collectors), system.xml with config.xml (the
admin configuration and its defaults). `zx` reads it (never runs it) and writes a Shopware plugin around
it, the bridge:

    magento/module/          the module, byte for byte
    magento/runtime/         the Magento API the module calls (zx/mgkit): object manager with plugins,
                             events, configuration, quote over the shop's cart, order over its order
    magento/mg-config.json   what the XML says, read once: di, events, totals, the configuration's paths
    src/Bridge/*.php         a cart processor (the totals collectors), a cart validator (the observers that
                             may stop an order, the plugins that remove payment or shipping methods), an
                             order subscriber (the observers of a placed order)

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
RUNTIME = ("Mg.php", "di.php", "framework.php", "sales.php", "shop.php")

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
        for f in RUNTIME[:4]:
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
    carried = sorted({p["place"] for p in places if p["place"] != "inside"})
    if not carried:
        # a plugin on a class only the module's own code would call: none of that code runs in the shop
        for p in [p for p in places if p["place"] == "inside"]:
            places.remove(p)
            notes.append({"kind": "plugin", "name": p["name"], "class": p["class"], "why": _why_class(p["name"])})
    return {"module": module, "namespaces": ns, "version": comp.get("version") or _module_version(files), "license": comp.get("license"),
            "description": comp.get("description") or "", "requires": deps, "di": d, "events": ev, "totals": tot,
            "places": places, "carried": carried, "notCarried": notes, "reach": sorted(reach), "missingClasses": missing,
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


def bridge(files, folder=""):
    """-> (name, files of the Shopware plugin that carries the module, what was read)."""
    mod_files = module_files(files)
    info = read(files)
    module = info["module"]
    name = "Mg" + studly(module)
    ns = "Mg\\" + studly(module)
    model = surfaces(mod_files)
    title = module.replace("_", " ")
    out = {}
    for path, data in mod_files.items():
        out["magento/module/" + path] = data
    for kit in RUNTIME:
        with open(os.path.join(KIT, kit), "rb") as fh:
            out["magento/runtime/" + kit] = fh.read()
    fields = config_fields(model)
    conf = {"module": module, "version": info["version"], "namespaces": info["namespaces"], "di": info["di"], "events": info["events"],
            "totals": info["totals"], "fields": fields, "defaults": info["defaults"]}
    out["magento/mg-config.json"] = (json.dumps(conf, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    report = {k: info[k] for k in ("module", "version", "license", "requires", "places", "carried", "notCarried", "reach", "missingClasses", "php")}
    out["magento/zx-magento.json"] = (json.dumps(report, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    lic = info["license"]
    out["composer.json"] = (json.dumps({
        "name": "zx-magento/" + module.lower().replace("_", "-"),
        "description": (info["description"] or "%s, a Magento 2 module, carried by TRANSCEND" % title)[:240],
        "version": info["version"] or "1.0.0",
        "type": "shopware-platform-plugin",
        "license": lic[0] if isinstance(lic, list) and lic else (lic or "proprietary"),
        "require": {"shopware/core": "~6.6.0 || ~6.7.0"},
        "extra": {"shopware-plugin-class": ns + "\\" + name, "label": {"en-GB": title, "de-DE": title},
                  "zx-origin": {"kind": "magento2-module", "module": module, "version": info["version"]}},
        "autoload": {"psr-4": {ns + "\\": "src/"}},
    }, indent=4, ensure_ascii=False) + "\n").encode("utf-8")
    out["src/%s.php" % name] = ("<?php declare(strict_types=1);\n\nnamespace %s;\n\nuse Shopware\\Core\\Framework\\Plugin;\n\n"
                                "/**\n * %s, a Magento 2 module, carried by `zx magento`: its own PHP is in magento/module/.\n */\n"
                                "class %s extends Plugin\n{\n}\n" % (ns, title.replace("*/", ""), name)).encode("utf-8")
    places = set(info["carried"])
    # the sales channel's methods and countries: Magento's codes of the shop's ids, the methods a plugin may remove
    needs_methods = True
    out["src/Bridge/Magento.php"] = _magento_php(ns, name, needs_methods)
    services = []
    # a module that reads a product's attributes: the shop keeps a cart's custom fields only for its rules (they
    # are dropped when the cart is stored), so the products' custom fields are read, cached for five minutes
    products = any(re.search(rb"->getProduct\(\)|ProductRepositoryInterface|getCustomAttribute|getAttributeText", v)
                   for k, v in module_files(files).items() if k.endswith(".php"))
    repos = ('            <argument type="service" id="payment_method.repository"/>\n'
             '            <argument type="service" id="shipping_method.repository"/>\n'
             '            <argument type="service" id="country.repository"/>\n' +
             ('            <argument type="service" id="product.repository"/>\n' if products else "")) if needs_methods else ""
    if "cart" in places:
        out["src/Bridge/Totals.php"] = _totals_php(ns, needs_methods, products)
        services.append('        <service id="%s\\Bridge\\Totals">\n'
                        '            <argument type="service" id="Shopware\\Core\\System\\SystemConfig\\SystemConfigService"/>\n'
                        '            <argument type="service" id="Shopware\\Core\\Checkout\\Cart\\Price\\QuantityPriceCalculator"/>\n%s'
                        '            <tag name="shopware.cart.processor" priority="4000"/>\n        </service>' % (ns, repos))
    if places & {"check", "payment", "shipping"}:
        out["src/Bridge/QuoteCheck.php"] = _check_php(ns, places, needs_methods, products)
        services.append('        <service id="%s\\Bridge\\QuoteCheck">\n'
                        '            <argument type="service" id="Shopware\\Core\\System\\SystemConfig\\SystemConfigService"/>\n%s'
                        '            <tag name="shopware.cart.validator"/>\n        </service>' % (ns, repos))
    if "order" in places or "check" in places and "sales_model_service_quote_submit_before" in info["events"]:
        order_events = [e for e in ("sales_model_service_quote_submit_before", "sales_order_place_before", "sales_order_place_after",
                                    "sales_order_save_after", "sales_model_service_quote_submit_success", "checkout_submit_all_after",
                                    "sales_order_save_commit_after", "checkout_onepage_controller_success_action") if e in info["events"]]
        out["src/Bridge/OrderPlaced.php"] = _order_php(ns, order_events, needs_methods, custom_field(info["module"]), products)
        services.append('        <service id="%s\\Bridge\\OrderPlaced">\n'
                        '            <argument type="service" id="Shopware\\Core\\System\\SystemConfig\\SystemConfigService"/>\n'
                        '            <argument type="service" id="order.repository"/>\n%s'
                        '            <tag name="kernel.event_subscriber"/>\n        </service>'
                        % (ns, '            <argument type="service" id="product.repository"/>\n' if products else ""))
    out["src/Resources/config/services.xml"] = ('<?xml version="1.0" ?>\n<container xmlns="http://symfony.com/schema/dic/services"\n'
                                                '           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
                                                '           xsi:schemaLocation="http://symfony.com/schema/dic/services http://symfony.com/schema/dic/services/services-1.0.xsd">\n'
                                                '    <services>\n%s\n    </services>\n</container>\n' % "\n".join(services)).encode("utf-8")
    further = S.settings("Magento: further configuration", [S.field(
        "mgConfig", "textarea", "Further Magento configuration (JSON)", None,
        "Configuration paths the module reads that its system.xml does not declare, as a JSON object: "
        "{\"section/group/field\": \"value\"}. Paths of the fields above are set above.")],
        {"platform": "magento2", "section": "zx"})
    xml = S.shopware_config_xml(model + [further])
    if xml:
        out["src/Resources/config/config.xml"] = xml.encode("utf-8")
    for locale in ("en-GB", "de-DE"):
        out["src/Resources/snippet/%s/mg-bridge.%s.json" % (locale.replace("-", "_"), locale)] = (
            json.dumps({"checkout": {"mg-message": "%message%"}}, indent=4) + "\n").encode("utf-8")
    info["name"] = name
    info["surfaces"] = model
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


def _magento_php(ns, name, methods):
    return ("""<?php declare(strict_types=1);

namespace %(ns)s\\Bridge;

use Shopware\\Core\\Checkout\\Cart\\Cart;
use Shopware\\Core\\Checkout\\Cart\\Error\\Error;
use Shopware\\Core\\Checkout\\Cart\\Error\\ErrorCollection;
use Shopware\\Core\\Checkout\\Cart\\Error\\GenericCartError;
use Shopware\\Core\\Framework\\DataAbstractionLayer\\EntityRepository;
use Shopware\\Core\\System\\SalesChannel\\SalesChannelContext;
use Shopware\\Core\\System\\SystemConfig\\SystemConfigService;
use Zx\\Mg\\Mg;
use Zx\\Mg\\Shop;

/**
 * The Magento module in magento/module/, loaded once with the runtime in magento/runtime/. Its
 * configuration (the paths of its system.xml) is this plugin's configuration in the shop.
 */
final class Magento
{
    public static function boot(SystemConfigService $config, ?string $salesChannelId): void
    {
        require_once __DIR__ . '/../../magento/runtime/Mg.php';
        static $conf = null;
        $conf ??= (array) json_decode((string) file_get_contents(__DIR__ . '/../../magento/mg-config.json'), true);
        $fields = (array) ($conf['fields'] ?? []);
        $further = null;
        Mg::$config = static function (string $path) use ($fields, $config, $salesChannelId, &$further) {
            if (isset($fields[$path])) {
                return $config->get('%(name)s.config.' . $fields[$path]['key'], $salesChannelId);
            }
            // paths the module reads that its system.xml does not declare: the "further configuration" (JSON, path => value)
            $further ??= (array) (json_decode((string) $config->get('%(name)s.config.mgConfig', $salesChannelId), true) ?: []);

            return $further[$path] ?? null;
        };
        Mg::boot(__DIR__ . '/../../magento/module', $conf);
        require_once __DIR__ . '/../../magento/runtime/shop.php';
    }

    /** The request of the cart: its items, totals, customer, addresses, payment and shipping method, the sales channel's methods. */
    public static function cart(SystemConfigService $config, SalesChannelContext $context, Cart $cart, ?EntityRepository $payments = null, ?EntityRepository $shippings = null, ?EntityRepository $countries = null, ?EntityRepository $products = null): void
    {
        self::boot($config, $context->getSalesChannelId());
        Mg::request(Shop::cart($cart, $context, $payments, $shippings, $countries, $products));
    }

    /** What the module told the customer (exceptions, error messages) as errors of the cart: an error blocks the order. */
    public static function errors(ErrorCollection $errors, array $extra = []): void
    {
        foreach (array_merge($extra, Mg::takeMessages()) as $m) {
            $text = trim(strip_tags((string) $m['text'], '<b><strong><em><i><br>'));
            if ($text === '' || $m['type'] === 'success') {
                continue;
            }
            $error = $m['type'] === 'error';
            $errors->add(new GenericCartError('mg-message-' . substr(sha1($text), 0, 12), 'mg-message', ['message' => $text],
                $error ? Error::LEVEL_ERROR : ($m['type'] === 'warning' ? Error::LEVEL_WARNING : Error::LEVEL_NOTICE), $error, false, false));
        }
    }
}
""" % {"ns": ns, "name": name}).encode("utf-8")


def _repo_args(methods, products):
    args = (",\n        private readonly EntityRepository $payments,\n        private readonly EntityRepository $shippings,\n        private readonly EntityRepository $countries"
            + (",\n        private readonly EntityRepository $products" if products else "")) if methods else ""
    use_repo = "use Shopware\\Core\\Framework\\DataAbstractionLayer\\EntityRepository;\n" if methods else ""
    call = ("$this->payments, $this->shippings, $this->countries" + (", $this->products" if products else "")) if methods else "null, null, null"
    return args, use_repo, call


def _totals_php(ns, methods, products=False):
    args, use_repo, call = _repo_args(methods, products)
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
use Shopware\\Core\\Checkout\\Cart\\Tax\\Struct\\TaxRule;
use Shopware\\Core\\Checkout\\Cart\\Tax\\Struct\\TaxRuleCollection;
%(use_repo)suse Shopware\\Core\\System\\SalesChannel\\SalesChannelContext;
use Shopware\\Core\\System\\SystemConfig\\SystemConfigService;
use Zx\\Mg\\Totals as MagentoTotals;

/**
 * Magento collects a quote's totals with the collectors of sales.xml: this processor runs the module's on
 * a quote over the shop's cart, and each amount a collector sets for its code becomes a line item of type
 * mg-total. Tax a collector adds to Magento's tax total makes its amount net, taxed at that rate; an amount
 * without tax is charged as it is, as in Magento.
 */
class Totals implements CartProcessorInterface
{
    public const TYPE = 'mg-total';

    public function __construct(
        private readonly SystemConfigService $config,
        private readonly QuantityPriceCalculator $calculator%(args)s
    ) {
    }

    public function process(CartDataCollection $data, Cart $original, Cart $toCalculate, SalesChannelContext $context, CartBehavior $behavior): void
    {
        foreach ($original->getLineItems()->filterType(self::TYPE) as $old) {
            $original->getLineItems()->remove($old->getId());
        }
        if ($toCalculate->getLineItems()->filterGoods()->count() === 0) {
            return;
        }
        Magento::cart($this->config, $context, $toCalculate, %(call)s);
        $extra = [];
        try {
            $totals = MagentoTotals::collect();
        } catch (\\Magento\\Framework\\Exception\\LocalizedException $e) {
            $totals = [];
            $extra[] = ['type' => 'error', 'text' => $e->getMessage()];
        }
        foreach ($totals as $t) {
            $amount = round((float) $t['amount'], $context->getItemRounding()->getDecimals());
            if (abs($amount) < 0.00001) {
                continue;
            }
            $rules = new TaxRuleCollection();
            if (abs((float) $t['tax']) > 0.00001 && abs($amount) > 0.00001) {
                $rate = round((float) $t['tax'] / $amount * 100, 2);
                $rules->add(new TaxRule($rate));
                if ($context->getTaxState() === CartPrice::TAX_STATE_GROSS) {
                    $amount = round($amount + (float) $t['tax'], $context->getItemRounding()->getDecimals());
                }
            }
            $item = new LineItem('mg-total-' . $t['code'], self::TYPE, null, 1);
            $item->setLabel((string) $t['title']);
            $item->setGood(false);
            $item->setStackable(false);
            $item->setRemovable(false);
            $item->setPayloadValue('code', $t['code']);
            $definition = new QuantityPriceDefinition($amount, $rules, 1);
            $item->setPriceDefinition($definition);
            $item->setPrice($this->calculator->calculate($definition, $context));
            $toCalculate->add($item);
        }
        Magento::errors($toCalculate->getErrors(), $extra);
    }
}
""" % {"ns": ns, "args": args, "use_repo": use_repo, "call": call}).encode("utf-8")


def _check_php(ns, places, methods, products=False):
    args, use_repo, call = _repo_args(methods, products)
    body = []
    if "check" in places:
        body.append("""        // the observers that may stop an order: an exception is an error of the cart
        $quote = Mg::quote();
        $events = Mg::$om->get(\\Magento\\Framework\\Event\\ManagerInterface::class);
        try {
            $events->dispatch('checkout_submit_before', ['quote' => $quote]);
            $events->dispatch('sales_model_service_quote_submit_before', ['quote' => $quote, 'order' => Shop::draftOrder()]);
        } catch (\\Magento\\Framework\\Exception\\LocalizedException $e) {
            $extra[] = ['type' => 'error', 'text' => $e->getMessage()];
        }""")
    if "payment" in places:
        body.append("""        // the payment methods the module leaves: the chosen one blocked if it is not among them
        $left = MagentoTotals::paymentMethods();
        $chosen = (string) (Mg::$request['payment']['code'] ?? '');
        if ($left !== null && $chosen !== '' && !\\in_array($chosen, $left, true)) {
            $errors->add(new PaymentMethodBlockedError((string) (Mg::$request['payment']['title'] ?? $chosen), 'not offered by ' . %(module)s, (string) (Mg::$request['payment']['id'] ?? '')));
        }""" % {"module": repr(ns.split("\\")[-1])})
    if "shipping" in places:
        body.append("""        // the shipping methods the module leaves: the chosen one blocked if it is not among them
        $left = MagentoTotals::shippingRates();
        $chosen = (string) (Mg::$request['shippingMethod']['code'] ?? '');
        if ($left !== null && $chosen !== '' && !\\in_array($chosen, $left, true)) {
            $errors->add(new ShippingMethodBlockedError((string) (Mg::$request['shippingMethod']['title'] ?? $chosen), (string) (Mg::$request['shippingMethod']['id'] ?? ''), 'not offered by ' . %(module)s));
        }""" % {"module": repr(ns.split("\\")[-1])})
    return ("""<?php declare(strict_types=1);

namespace %(ns)s\\Bridge;

use Shopware\\Core\\Checkout\\Cart\\Cart;
use Shopware\\Core\\Checkout\\Cart\\CartValidatorInterface;
use Shopware\\Core\\Checkout\\Cart\\Error\\ErrorCollection;
use Shopware\\Core\\Checkout\\Payment\\Cart\\Error\\PaymentMethodBlockedError;
use Shopware\\Core\\Checkout\\Shipping\\Cart\\Error\\ShippingMethodBlockedError;
%(use_repo)suse Shopware\\Core\\System\\SalesChannel\\SalesChannelContext;
use Shopware\\Core\\System\\SystemConfig\\SystemConfigService;
use Zx\\Mg\\Mg;
use Zx\\Mg\\Shop;
use Zx\\Mg\\Totals as MagentoTotals;

/**
 * Magento checks a quote before it becomes an order (observers of checkout_submit_before and
 * sales_model_service_quote_submit_before) and offers the payment and shipping methods its plugins leave:
 * this validator asks the module on the shop's cart. An exception is an error of the cart; a payment or
 * shipping method the module removes is blocked, and the shop switches to another.
 */
class QuoteCheck implements CartValidatorInterface
{
    public function __construct(private readonly SystemConfigService $config%(args)s)
    {
    }

    public function validate(Cart $cart, ErrorCollection $errors, SalesChannelContext $context): void
    {
        if ($cart->getLineItems()->filterGoods()->count() === 0) {
            return;
        }
        Magento::cart($this->config, $context, $cart, %(call)s);
        $extra = [];
%(body)s
        Magento::errors($errors, $extra);
    }
}
""" % {"ns": ns, "args": args, "use_repo": use_repo, "call": call, "body": "\n".join(body)}).encode("utf-8")


def custom_field(module):
    """The order's custom field of a module: its own, so that several modules' order hooks (each a webhook of its
    own app, at the same time) do not write over each other's."""
    return "mg_" + re.sub(r"[^a-z0-9]+", "_", module.lower()).strip("_")


def _order_php(ns, order_events, methods, field, products=False):
    fire = "\n".join("        self::fire($events, '%s', ['order' => $order, 'quote' => $quote]);" % e for e in order_events)
    return ("""<?php declare(strict_types=1);

namespace %(ns)s\\Bridge;

use Shopware\\Core\\Checkout\\Cart\\Event\\CheckoutOrderPlacedEvent;
use Shopware\\Core\\Framework\\DataAbstractionLayer\\EntityRepository;
use Shopware\\Core\\System\\SystemConfig\\SystemConfigService;
use Symfony\\Component\\EventDispatcher\\EventSubscriberInterface;
use Zx\\Mg\\Mg;
use Zx\\Mg\\Shop;

/**
 * Magento's order events, fired when the shop's order is placed, on an order over it (and a quote over its
 * line items). Data the module sets on the order and comments it adds are the order's custom field
 * %(field)s ({data, comments}); the shop merges it into the order's other custom fields.
 */
class OrderPlaced implements EventSubscriberInterface
{
    public function __construct(
        private readonly SystemConfigService $config,
        private readonly EntityRepository $orderRepository%(products_arg)s
    ) {
    }

    public static function getSubscribedEvents(): array
    {
        return [CheckoutOrderPlacedEvent::class => 'onOrderPlaced'];
    }

    public function onOrderPlaced(CheckoutOrderPlacedEvent $event): void
    {
        $placed = $event->getOrder();
        Magento::boot($this->config, $placed->getSalesChannelId());
        Mg::request(Shop::order($placed, %(products_call)s, $event->getContext()));
        $order = Mg::$order;
        $quote = Mg::quote();
        $events = Mg::$om->get(\\Magento\\Framework\\Event\\ManagerInterface::class);
%(fire)s
        $changes = $order->zxChanges();
        if ($changes === [] && $order->comments === []) {
            return;
        }
        $this->orderRepository->update([['id' => $placed->getId(), 'customFields' => [
            '%(field)s' => ['data' => $changes, 'comments' => $order->comments],
        ]]], $event->getContext());
    }

    /** The order is placed: an observer that would stop it (an exception) is too late here, and is noted on the order. */
    private static function fire(object $events, string $name, array $data): void
    {
        try {
            $events->dispatch($name, $data);
        } catch (\\Magento\\Framework\\Exception\\LocalizedException|\\Zx\\Mg\\Unsupported $e) {
            $data['order']->comments[] = $name . ': ' . $e->getMessage();
        }
    }
}
""" % {"ns": ns, "fire": fire, "field": field, "products_arg": ",\n        private readonly EntityRepository $products" if products else "",
       "products_call": "$this->products" if products else "null"}).encode("utf-8")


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
