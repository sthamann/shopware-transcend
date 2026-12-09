#!/usr/bin/env python3
"""Latency of a shop's pages, Store API reads and carts, with whatever apps are active.

    python3 tools/bus_latency.py --shop http://localhost:8180 --key SWSC... --product <id> \
        --product-path /Main-product/SWDEMO10001 --category <id> --label "9 apps" -o perf.json [-n 25]

Run it once with the apps deactivated and once with them active; compare the medians. With
--bus-log <command that prints var/log/zx-bus.jsonl> it also runs each request once more and counts
the bus calls it made, with the time spent in them, in the hosts and in the plugins' code.
"""
import argparse
import collections
import http.cookiejar
import json
import shlex
import statistics
import subprocess
import time
import urllib.request


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shop", required=True)
    ap.add_argument("--key", required=True, help="the sales channel's access key")
    ap.add_argument("--host", default="localhost", help="Host header: the sales channel's domain")
    ap.add_argument("--product", required=True, help="a product id")
    ap.add_argument("--product-path", required=True, help="the product's storefront path (its SEO URL)")
    ap.add_argument("--category", required=True, help="a category id for the listing")
    ap.add_argument("--label", default="")
    ap.add_argument("-n", type=int, default=25)
    ap.add_argument("-o", "--out")
    ap.add_argument("--bus-log", help="a command that prints the shop's zx-bus.jsonl")
    a = ap.parse_args()

    def req(method, path, body=None, token=None, api=True, opener=None, form=None):
        h = {"Host": a.host}
        data = None
        if api:
            h.update({"sw-access-key": a.key, "Content-Type": "application/json", "Accept": "application/json"})
            if token:
                h["sw-context-token"] = token
            data = json.dumps(body).encode() if body is not None else None
        elif form is not None:
            h["Content-Type"] = "application/x-www-form-urlencoded"
            data = form.encode()
        r = urllib.request.Request(a.shop + path, data=data, headers=h, method=method)
        t = time.perf_counter()
        with (opener.open(r, timeout=120) if opener else urllib.request.urlopen(r, timeout=120)) as resp:
            resp.read()
            tok = resp.headers.get("sw-context-token")
        return (time.perf_counter() - t) * 1000, tok or token

    def page(path):
        return lambda: req("GET", path, api=False)[0]

    def api(path, body=None):
        return lambda: req("POST", path, body or {})[0]

    def cart():
        # a new cart and one product in it: the cart is calculated as the product is added
        _, tok = req("GET", "/store-api/checkout/cart")
        return req("POST", "/store-api/checkout/cart/line-item",
                   {"items": [{"type": "product", "referencedId": a.product, "quantity": 2}]}, tok)[0]

    def storefront_cart():
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        req("GET", "/", api=False, opener=op)
        p = a.product
        req("POST", "/checkout/line-item/add", api=False, opener=op,
            form="lineItems[%s][id]=%s&lineItems[%s][type]=product&lineItems[%s][referencedId]=%s&lineItems[%s][quantity]=1" % ((p,) * 6))
        return req("GET", "/checkout/cart", api=False, opener=op)[0]

    cases = {
        "home page": page("/"),
        "product page": page(a.product_path),
        "Store API product": api("/store-api/product/" + a.product),
        "Store API listing (24)": api("/store-api/product-listing/" + a.category, {"limit": 24}),
        "Store API cart: add a product": cart,
        "storefront cart page": storefront_cart,
    }

    def log():
        out = subprocess.run(shlex.split(a.bus_log), capture_output=True, text=True).stdout
        return [json.loads(line) for line in out.splitlines() if line.strip()]

    results = {}
    for name, f in cases.items():
        for _ in range(3):
            f()
        xs = sorted(f() for _ in range(a.n))
        r = {"median": round(statistics.median(xs), 1), "p95": round(xs[max(0, int(len(xs) * 0.95) - 1)], 1), "n": a.n}
        line = "%-32s median %7.1f ms  p95 %7.1f ms" % (name, r["median"], r["p95"])
        if a.bus_log:
            before = len(log())
            f()
            calls = log()[before:]
            r["calls"] = len(calls)
            r["callMs"] = round(sum(c.get("ms") or 0 for c in calls), 1)
            r["hostMs"] = round(sum(c.get("hostMs") or 0 for c in calls), 1)
            r["pluginMs"] = round(sum(c.get("pluginMs") or 0 for c in calls), 1)
            r["byHook"] = dict(collections.Counter("%s %s" % (c["app"], c["hook"]) for c in calls))
            line += "  %3d bus calls, %6.0f ms in them (hosts %5.0f, plugins %5.0f)" % (r["calls"], r["callMs"], r["hostMs"], r["pluginMs"])
        results[name] = r
        print(line)
    if a.out:
        with open(a.out, "w") as fh:
            json.dump({"label": a.label, "results": results}, fh, indent=1)


if __name__ == "__main__":
    main()
