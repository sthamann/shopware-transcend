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
fixture in tests/fixtures. Magento 2 is the second carried platform: zx/magento.py and zx/mgkit.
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

    def descriptor(self, files, name):
        """The package in the port schema (zx/port.py, transcend.port/1): its places, hooks and what is not carried."""
        from . import port
        _, sw = self.to_shopware(files, name)
        m = port.manifest(sw)
        if m:
            return [json.loads(sw["port/%s/descriptor.json" % e["dir"]]) for e in m["extensions"]][0]
        from .decompile import decompile
        return port.shopware_descriptor(decompile(sw, name, ""))

    def extension(self, files, name):
        """The package as an extension of a port bridge (zx/port.py), if its code runs on a runtime of its own API."""
        raise NotImplementedError("%s runs natively in the shop: it is no extension of a port bridge" % self.label)

    kit = None   # callable(extensions) -> the runtime's files under port/, for a platform with a runtime of its own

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

    def extension(self, files, name):
        from . import woo
        return woo.extension(files, name)

    @staticmethod
    def kit(exts):
        from . import woo
        return woo.kit(exts)


class Magento(Platform):
    """Magento 2 modules: registration.php and etc/module.xml. Carried by a bridge plugin (zx/magento.py) with a
    runtime of Magento's API (zx/mgkit): its totals collectors, its observers of the checkout and the order,
    its plugins on the payment and shipping methods. Its admin configuration becomes the plugin's."""
    key, label, carries_code = "magento2", "Magento 2 module", True
    runtime = "Magento's object manager, events, config, quote and order over the shop's (zx/mgkit)"

    def detect(self, files):
        from . import magento
        return magento.is_magento(files)

    def module(self, files):
        from . import magento
        return magento.module_name(magento.module_files(files))

    def surfaces(self, files):
        from . import magento
        return magento.surfaces(magento.module_files(files))

    def to_shopware(self, files, name):
        from . import magento
        name, files, _ = magento.bridge(files, name)
        return name, files

    def extension(self, files, name):
        from . import magento
        return magento.extension(files, name)

    @staticmethod
    def kit(exts):
        from . import magento
        return magento.kit(exts)


REGISTRY = [WooCommerce(), Magento(), ShopwareApp(), ShopwarePlugin()]


def detect(files):
    for p in REGISTRY:
        try:
            if p.detect(files):
                return p
        except Exception:
            continue
    return None


def bundle(packages, name=None, title=None):
    """[(name, files)] of packages of any carried platform -> (name, files) of one Shopware plugin carrying all of
    them (zx/port.py): one runtime per platform, each extension with its own switch and configuration."""
    from . import port
    exts, kits = [], {}
    for pname, files in packages:
        p = detect(files)
        if p is None:
            raise ValueError("%s: no platform of TRANSCEND reads it" % pname)
        exts.append(p.extension(files, pname))
        kits[p.key] = p.kit
    return port.bridge(exts, name, title, kits)


def all_platforms():
    return [p.describe() for p in REGISTRY]
