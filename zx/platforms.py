"""Source platforms: the one place a shop system plugs into TRANSCEND.

An adapter says four things about a package of its platform:

  detect(files)        is this package one of mine?
  surfaces(files)      what the merchant and the customer see of it, in the neutral model (zx/surfaces.py)
  to_shopware(files)   the package as Shopware reads it: the plugin itself, the bridge plugin that carries
                       the code with a runtime of the platform's API (WooCommerce: zx/wpkit), or an app made
                       from its surfaces when the code is not carried yet
  carries_code         whether its PHP runs in a host (True) or only its surfaces are ported (False)

From `to_shopware` on, every package takes the same way: capability graph, logic graph, host, bus, Lean
document, targets. A new shop system is a new adapter here, a runtime kit if its code shall run, and a
fixture in tests/fixtures. Magento below is that first step: its admin configuration (system.xml) is
ported to Shopware and Veyndo; its PHP is not run.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET

from . import surfaces as S


class Platform(object):
    key = ""
    label = ""
    language = "PHP"
    carries_code = False
    runtime = ""          # what the code runs on in a host

    def detect(self, files):
        raise NotImplementedError

    def surfaces(self, files):
        return []

    def to_shopware(self, files, name):
        return name, files

    def describe(self):
        return {"key": self.key, "label": self.label, "language": self.language, "carriesCode": self.carries_code,
                "runtime": self.runtime}


class ShopwarePlugin(Platform):
    key, label, carries_code = "shopware-plugin", "Shopware plugin", True
    runtime = "Shopware's API, linked in the host (zx/hostkit)"

    def detect(self, files):
        c = files.get("composer.json")
        return bool(c) and b"shopware-platform-plugin" in c


class ShopwareApp(Platform):
    key, label, carries_code = "shopware-app", "Shopware app", True
    language, runtime = "XML, Twig, app scripts", "the shop itself (apps run no PHP in the shop)"

    def detect(self, files):
        return "manifest.xml" in files


class WooCommerce(Platform):
    key, label, carries_code = "woocommerce", "WooCommerce extension", True
    runtime = "a headless WordPress and WooCommerce in the host (zx/wpkit)"

    def detect(self, files):
        from . import woo
        return woo.is_woocommerce(files)

    def surfaces(self, files):
        from . import woo
        code = "\n".join(v.decode("utf-8", "replace") for p, v in sorted(files.items())
                         if p.endswith(".php") and not re.search(r"(^|/)(vendor|freemius|tests?)/", p))
        opts = woo.settings(code)
        if not opts:
            return []
        kind = {"checkbox": "bool", "number": "float", "select": "select", "radio": "select", "multiselect": "multiselect",
                "textarea": "textarea", "password": "password", "color": "color", "email": "email", "url": "url"}
        head = woo.header(files[woo.main_file(files)].decode("utf-8", "replace")) if woo.main_file(files) else {}
        fields = [S.field(oid, kind.get(spec["type"], "text"), spec["title"],
                          "yes" if spec["default"] is True else spec["default"], spec.get("help"), spec.get("options"),
                          source={"platform": "woocommerce", "type": spec["type"], "option": oid})
                  for oid, spec in opts.items() if not isinstance(spec["default"], (dict, list))]
        return [S.settings(head.get("Plugin Name") or "Settings", fields, {"platform": "woocommerce", "api": "WC_Settings_API"})]

    def to_shopware(self, files, name):
        from . import woo
        name, files, _ = woo.bridge(files, name)
        return name, files


class Magento(Platform):
    """Magento 2 modules: registration.php and etc/module.xml. Read: the admin configuration (system.xml with
    the defaults of etc/config.xml). Not carried: the module's PHP (no Magento runtime in the host yet)."""
    key, label, carries_code = "magento2", "Magento 2 module", False
    runtime = "none yet: the surfaces are ported, the code is listed"

    def detect(self, files):
        return "registration.php" in files and "etc/module.xml" in files and b"Magento" in files["registration.php"]

    def module(self, files):
        root = ET.fromstring(files["etc/module.xml"])
        m = root.find("module")
        return m.get("name") if m is not None else "Magento_Module"

    def surfaces(self, files):
        out = []
        defaults = {}
        if "etc/config.xml" in files:
            d = ET.fromstring(files["etc/config.xml"]).find("default")
            for sec in (d if d is not None else []):
                for grp in sec:
                    for f in grp:
                        defaults["%s/%s/%s" % (sec.tag, grp.tag, f.tag)] = (f.text or "").strip()
        path = "etc/adminhtml/system.xml"
        if path in files:
            root = ET.fromstring(files[path])
            for sec in root.iter("section"):
                for grp in sec.findall("group"):
                    fields = []
                    for f in grp.findall("field"):
                        fid = "%s/%s/%s" % (sec.get("id"), grp.get("id"), f.get("id"))
                        mtype = f.get("type") or "text"
                        src = (f.findtext("source_model") or "").strip()
                        t = {"text": "text", "textarea": "textarea", "obscure": "password", "password": "password",
                             "multiselect": "multiselect", "date": "date"}.get(mtype, "text")
                        options = {}
                        if mtype == "select":
                            t = "bool" if src.endswith(("Yesno", "Enabledisable")) else "select"
                            if t == "select":
                                options = {o.get("value") or o.text: o.text for o in f.iter("option")}
                        validate = f.findtext("validate") or ""
                        if t == "text" and re.search(r"validate-(number|digits|zero-or-greater|greater-than-zero)", validate):
                            t = "int" if "digits" in validate else "float"
                        fields.append(S.field(f.get("id"), t, (f.findtext("label") or f.get("id")).strip(), defaults.get(fid),
                                              (f.findtext("comment") or "").strip(), options, False,
                                              {"platform": "magento2", "path": fid, "type": mtype, "sourceModel": src}))
                    out.append(S.settings("%s: %s" % ((sec.findtext("label") or sec.get("id")).strip(),
                                                      (grp.findtext("label") or grp.get("id")).strip()), fields,
                                          {"platform": "magento2", "section": sec.get("id"), "group": grp.get("id")}))
        menus = []
        if "etc/adminhtml/menu.xml" in files:
            for a in ET.fromstring(files["etc/adminhtml/menu.xml"]).iter("add"):
                menus.append({"key": a.get("id"), "label": a.get("title") or a.get("id")})
        if menus:
            out.append({"kind": "admin", "title": "Administration", "items": menus})
        return out

    def to_shopware(self, files, name):
        """An app made from the module's surfaces: its settings as config.xml. Its admin menu entries and its
        PHP are listed in Resources/zx-port.json, not carried: an admin page needs a page to point to."""
        mod = self.module(files)
        name = re.sub(r"[^A-Za-z0-9]", "", mod) or "MagentoModule"
        surf = self.surfaces(files)
        composer = json.loads(files["composer.json"]) if "composer.json" in files else {}
        out = {"manifest.xml": S.app_manifest(name, mod.replace("_", " "), composer.get("description") or
                                             "Ported from the Magento 2 module %s by TRANSCEND: its settings and menu." % mod,
                                             composer.get("version") or "1.0.0").encode("utf-8")}
        xml = S.shopware_config_xml(surf)
        if xml:
            out["Resources/config/config.xml"] = xml.encode("utf-8")
        out["Resources/zx-port.json"] = json.dumps({"from": "magento2", "module": mod, "surfaces": surf,
                                                    "notCarried": sorted(p for p in files if p.endswith(".php"))},
                                                   indent=1).encode("utf-8")
        return name, out


REGISTRY = [WooCommerce(), Magento(), ShopwareApp(), ShopwarePlugin()]


def detect(files):
    for p in REGISTRY:
        try:
            if p.detect(files):
                return p
        except Exception:
            continue
    return None


def all_platforms():
    return [p.describe() for p in REGISTRY]
