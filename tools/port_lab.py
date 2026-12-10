"""The port in the lab: extensions of any carried platform as one bundle (zx bundle), installed with its host
(zx/deploy.py: the shop container and the host container), its settings set, then a cart and an order
through the shop's Store API. Prints one JSON line per step; the last line is the summary.

    python3 tools/port_lab.py <extension dir> [<extension dir> ...] --name PortLab
        [--settings settings.json]   {"<extension id>": {"<key>": value}}: each extension's configuration
                                     (its prefix and switch are added: x<i>Key, x<i>Active). A Magento
                                     path (section/group/field) is its field, or goes into mgConfig; the text
                                     {product:N} is the number of the shop's N-th product (0, 1, ...)
        [--fields fields.json]       {"<key>": value}: the order's checkout fields (zx/portkit/Fields.php)
        [--qty 2,12] [--order]       quantities of the cart probes; place a guest order at the last one
        [--idle S]                   workers of the host end after S seconds without a request

Run from the repository root. Module and plugin code runs only in the host container: this script builds,
copies and asks; it runs none of the extensions' PHP itself. The sales channel's access key is read from the
shop's database (Lab.access_key), not written here.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from zx import platforms, port  # noqa: E402
from zx.source import write  # noqa: E402
from zx.deploy import Lab  # noqa: E402
from zx.source import load  # noqa: E402


def say(**kw):
    print(json.dumps(kw, ensure_ascii=False), flush=True)


class Store:
    def __init__(self, lab):
        self.url = lab.url
        self.host = lab.host_header
        self.key = lab.access_key()
        self.token = None
        if not self.key:
            raise SystemExit("no sales channel of %s in the shop's database" % self.host)

    def call(self, method, path, body=None):
        h = {"sw-access-key": self.key, "Content-Type": "application/json", "Accept": "application/json", "Host": self.host}
        if self.token:
            h["sw-context-token"] = self.token
        r = urllib.request.Request(self.url + "/store-api" + path, data=json.dumps(body).encode() if body is not None else None,
                                   headers=h, method=method)
        t = time.time()
        try:
            with urllib.request.urlopen(r, timeout=180) as resp:
                self.token = resp.headers.get("sw-context-token") or self.token
                return resp.status, json.loads(resp.read() or b"null"), time.time() - t
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null"), time.time() - t


def cart_view(cart):
    lines = [{"type": li["type"], "label": li["label"], "qty": li["quantity"], "total": li["price"]["totalPrice"],
              "tax": [round(t["tax"], 2) for t in li["price"]["calculatedTaxes"]], "port": (li.get("payload") or {}).get("port"),
              "gift": bool((li.get("payload") or {}).get("gift"))}
             for li in cart["lineItems"] if li["type"] != "product"]
    errs = cart.get("errors") or {}
    errors = [{"key": e.get("messageKey"), "text": (e.get("parameters") or {}).get("message") or (e.get("parameters") or {}).get("name"),
               "level": e.get("level"), "blocks": e.get("blockOrder")} for e in (errs.values() if isinstance(errs, dict) else errs)]
    return {"total": cart["price"]["totalPrice"], "lines": lines, "errors": errors}


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    a.add_argument("sources", nargs="+")
    a.add_argument("--name", default="PortLab")
    a.add_argument("--settings", default=None)
    a.add_argument("--fields", default=None)
    a.add_argument("--qty", default="2,12")
    a.add_argument("--order", action="store_true")
    a.add_argument("--idle", type=int, default=0)
    a.add_argument("--work", default=os.path.join(tempfile.gettempdir(), "zx-port-lab"))
    o = a.parse_args(argv)

    with contextlib.redirect_stdout(io.StringIO()):
        packages = [load(s)[:2] for s in o.sources]
    name, files = platforms.bundle(packages, o.name)
    m = port.manifest(files)
    say(step="bundle", plugin=name, extensions=[{"id": e["id"], "platform": e["platform"], "places": e["places"], "prefix": e["configPrefix"]}
                                                 for e in m["extensions"]], checkoutFields=[f["name"] for f in m.get("checkoutFields", [])])
    src = os.path.join(o.work, "bundle", name)
    write(src, files)

    lab = Lab()
    lab.idle = o.idle
    log = []
    t = time.time()
    r = lab.install(src, os.path.join(o.work, "install"), log.append)
    say(step="install", seconds=round(time.time() - t), app=r.get("app") or name, host=r.get("host"), log=log[-6:])

    store = Store(lab)
    _, products, _ = store.call("POST", "/product", {"limit": 25, "filter": [{"type": "equals", "field": "active", "value": True}]})
    # the products with the most stock first: the probes order, and the shop's own stock check is not the test
    products = sorted((p for p in (products or {}).get("elements", []) if p.get("calculatedPrice") and not p.get("childCount")),
                      key=lambda p: (-(p.get("availableStock") or 0), p["productNumber"]))
    product = products[0]

    # each extension's settings, under its prefix, and its switch
    settings = json.load(open(o.settings)) if o.settings else {}
    for e in m["extensions"]:
        own, further = {}, {}
        fields = json.loads(files.get("port/%s/port.json" % e["dir"], b"{}")).get("fields", {}) if e["platform"] == "magento2" else {}
        for key, value in settings.get(e["id"], {}).items():
            if isinstance(value, (list, dict)):
                value = json.dumps(value)
            for i, p in enumerate(products):
                value = value.replace("{product:%d}" % i, p["productNumber"]) if isinstance(value, str) else value
            if "/" in key and e["platform"] == "magento2":
                if key in fields:
                    own[fields[key]["key"]] = value
                else:
                    further[key] = value
            else:
                own[key] = value
        if further:
            own["mgConfig"] = json.dumps(further)
        own.setdefault("active", True)   # the extension's switch
        for key, value in own.items():
            full = "%s.config.%s" % (name, port.prefixed(e["configPrefix"], key))
            value = "true" if value is True else "false" if value is False else str(value)
            code, _, err = lab.sh(lab.shop, "cd %s && php bin/console system:config:set %s '%s' -q" % (lab.www, full, value.replace("'", "'\\''")), timeout=120)
            if code:
                say(step="setting", key=full, error=err[-300:])
    lab.sh(lab.shop, "cd %s && php bin/console cache:clear -q" % lab.www, timeout=300)
    say(step="settings", keys=sum(len(settings.get(e["id"], {})) + 1 for e in m["extensions"]))

    qtys = [int(q) for q in o.qty.split(",")]
    store.call("GET", "/context")
    st, cart, sec = store.call("POST", "/checkout/cart/line-item", {"items": [{"type": "product", "referencedId": product["id"], "quantity": qtys[0]}]})
    line = [li["id"] for li in cart["lineItems"] if li["type"] == "product"]
    if not line:
        raise SystemExit("the shop did not put %s in the cart: %s" % (product["productNumber"], json.dumps(cart_view(cart)["errors"])))
    line = line[0]
    say(step="cart", qty=qtys[0], status=st, seconds=round(sec, 3), **cart_view(cart))
    for q in qtys[1:]:
        st, cart, sec = store.call("PATCH", "/checkout/cart/line-item", {"items": [{"id": line, "quantity": q}]})
        say(step="cart", qty=q, status=st, seconds=round(sec, 3), **cart_view(cart))
    _, pays, _ = store.call("POST", "/payment-method", {"onlyAvailable": True})
    _, ships, _ = store.call("POST", "/shipping-method", {"onlyAvailable": True})
    say(step="methods", payment=[p["technicalName"] for p in pays["elements"]], shipping=[s["technicalName"] or s["translated"]["name"] for s in ships["elements"]])

    summary = {"plugin": name, "extensions": len(m["extensions"]), "cart": cart_view(cart)}
    if o.order:
        _, sal, _ = store.call("GET", "/salutation")
        _, countries, _ = store.call("POST", "/country", {"limit": 100})
        country = [c for c in countries["elements"] if c["iso"] == "DE"][0]["id"]
        st, reg, _ = store.call("POST", "/account/register", {
            "guest": True, "salutationId": sal["elements"][0]["id"], "firstName": "Port", "lastName": "Lab",
            "email": "port-lab-%s@example.com" % uuid.uuid4().hex[:8], "storefrontUrl": "http://%s" % store.host, "acceptedDataProtection": True,
            "billingAddress": {"street": "Teststr. 1", "zipcode": "48624", "city": "Schöppingen", "countryId": country}})
        st, order, sec = store.call("POST", "/checkout/order", {"customerComment": "Please ring twice (port lab)."})
        if st != 200:
            say(step="order", status=st, body=json.dumps(order)[:600])
        else:
            oid = order["id"]
            fields = json.load(open(o.fields)) if o.fields else {}
            if fields:
                # a checkout field: an order custom field, as the administration or an app sets it
                values = {f["name"]: fields[f["key"]] for f in m.get("checkoutFields", []) if f["key"] in fields}
                lab.sh(lab.shop, "mysql -uroot -proot -h127.0.0.1 shopware -e \"UPDATE \\`order\\` SET custom_fields = JSON_MERGE_PATCH(COALESCE(custom_fields, '{}'), '%s') WHERE id = UNHEX('%s')\""
                       % (json.dumps(values).replace('"', '\\"'), oid), timeout=60)
            time.sleep(4)   # the order's custom fields are written by the host after the event (order.placed)
            _, out, _ = lab.sh(lab.shop, "mysql -uroot -proot -h127.0.0.1 shopware -N -e \"SELECT custom_fields FROM \\`order\\` WHERE id = UNHEX('%s')\"" % oid, timeout=60)
            custom = json.loads(out.strip() or "null") if out.strip() not in ("", "NULL") else None
            ports = {k: v for k, v in (custom or {}).items() if k.startswith("zx_")}
            say(step="order", status=st, seconds=round(sec, 3), number=order["orderNumber"], total=order["amountTotal"],
                comment=order.get("customerComment"), lines=[[li["type"], li["label"], li["quantity"], li["totalPrice"]] for li in order["lineItems"] if li["type"] != "product"],
                customFields=ports)
            summary["order"] = {"number": order["orderNumber"], "customFields": sorted(ports)}
    say(step="summary", **summary)


if __name__ == "__main__":
    main()
