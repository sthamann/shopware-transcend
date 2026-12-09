"""Run cart scenarios against a shop's Store API and write what the shop computed.

    python3 tools/cart_scenarios.py <scenarios.json> --shop http://localhost:8180 --key <sw-access-key> -o result.json

Each cart is filled in a new context, then read once more. Written per cart: the line items with type,
label, quantity and total, the cart's total and net total, the errors, and how long the final read took.
`--compare other.json` reports every cart whose result differs (amounts to the cent).
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request


def call(shop, key, method, path, body=None, token=None):
    headers = {"sw-access-key": key, "Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["sw-context-token"] = token
    req = urllib.request.Request(shop.rstrip("/") + path, method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"null"), r.headers.get("sw-context-token")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null"), e.headers.get("sw-context-token")


def run_cart(shop, key, items):
    status, cart, token = call(shop, key, "GET", "/store-api/checkout/cart")
    token = token or (cart or {}).get("token")
    body = {"items": [{"type": "product", "referencedId": pid, "id": pid, "quantity": qty} for pid, qty in items]}
    status, cart, _ = call(shop, key, "POST", "/store-api/checkout/cart/line-item", body, token)
    if status >= 400:
        return {"status": status, "error": cart}
    started = time.perf_counter()
    status, cart, _ = call(shop, key, "GET", "/store-api/checkout/cart", None, token)
    ms = round((time.perf_counter() - started) * 1000, 1)
    lines = [{"id": li["id"], "type": li["type"], "label": li.get("label"), "quantity": li["quantity"],
              "total": round(li["price"]["totalPrice"], 2) if li.get("price") else None,
              "payload": {k: v for k, v in (li.get("payload") or {}).items() if k == "eligible"}}
             for li in cart.get("lineItems", [])]
    return {"status": status, "lineItems": lines, "total": round(cart["price"]["totalPrice"], 2),
            "net": round(cart["price"]["netPrice"], 2),
            "errors": sorted([(e.get("key") or e.get("messageKey") or "") for e in (cart.get("errors") or {}).values()]
                             if isinstance(cart.get("errors"), dict) else [(e.get("key") or e.get("messageKey") or "") for e in cart.get("errors") or []]),
            "ms": ms}


def comparable(r):
    return {k: r.get(k) for k in ("status", "total", "net", "errors")} | {
        "lineItems": sorted((li["id"], li["type"], li["quantity"], li["total"], li.get("label")) for li in r.get("lineItems", []))}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("scenarios")
    p.add_argument("--shop", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("-o", "--out")
    p.add_argument("--compare")
    p.add_argument("--repeat", type=int, default=1, help="read each cart this many times more, for timing")
    a = p.parse_args(argv)
    spec = json.load(open(a.scenarios))
    results = []
    for cart in spec["carts"]:
        r = run_cart(a.shop, a.key, cart["items"])
        r["name"] = cart["name"]
        results.append(r)
        print("%-45s total %10s  %s" % (cart["name"], r.get("total"), ", ".join(
            "%s %s" % (li["type"], li["total"]) for li in r.get("lineItems", []) if li["type"] != "product") or "-"))
    out = {"shop": a.shop, "results": results}
    if a.out:
        json.dump(out, open(a.out, "w"), indent=1)
    if a.compare:
        other = {r["name"]: r for r in json.load(open(a.compare))["results"]}
        diffs = [r["name"] for r in results if comparable(r) != comparable(other.get(r["name"], {}))]
        print("compared with %s: %d of %d carts equal" % (a.compare, len(results) - len(diffs), len(results)))
        for name in diffs:
            print("  DIFFERENT  %s\n    here:  %s\n    there: %s" % (name, comparable(next(r for r in results if r["name"] == name)), comparable(other.get(name, {}))))
        return 1 if diffs else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
