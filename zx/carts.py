"""Generated carts against a running shop, checked against rules every cart has to keep.

    python3 -m zx carts --shop http://localhost:8180 --key <sw-access-key> -n 40 -o out

The extensions of the shop run as they are (virtualized or native). Each scenario fills a new cart with
products and quantities drawn from a seeded generator, reads it, reads it again, switches through every
payment method and back to the first, and checks:

  no-server-error    every call of the Store API answers, none with 5xx
  sum-of-lines       the position price is the sum of the line items
  total              the total is the position price plus shipping (gross carts)
  not-negative       no total below zero
  stable             reading the cart again changes nothing
  payment-round-trip after switching through the payment methods and back, the total is the first one

What the extensions added on the way (line items that are no products, cart errors) is counted, so a
violation can be traced to the extension that wrote the line or the error. The result is also a Lean
statement (`zxCartViolations = []`), proved by `rfl` when every scenario kept every rule.
"""
from __future__ import annotations

import json
import random
import statistics
import time
import urllib.error
import urllib.request

RULES = (
    ("no-server-error", "Every call of the Store API answers, and none with a server error (5xx)."),
    ("sum-of-lines", "The position price is the sum of the line items' totals."),
    ("total", "The total is the position price plus shipping costs (gross prices)."),
    ("not-negative", "No cart total is below zero."),
    ("stable", "Reading the cart a second time changes no line item and no amount."),
    ("payment-round-trip", "After switching through every payment method and back, the total is the first one."),
)


class Shop:
    def __init__(self, url, key, host=None, timeout=120):
        self.url, self.key, self.host, self.timeout = url.rstrip("/"), key, host, timeout
        self.times = []

    def call(self, method, path, body=None, token=None):
        headers = {"sw-access-key": self.key, "Content-Type": "application/json", "Accept": "application/json"}
        if token:
            headers["sw-context-token"] = token
        if self.host:
            headers["Host"] = self.host
        req = urllib.request.Request(self.url + "/store-api" + path, method=method, headers=headers,
                                     data=json.dumps(body).encode("utf-8") if body is not None else None)
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                status, data, tok = r.status, r.read(), r.headers.get("sw-context-token")
        except urllib.error.HTTPError as e:
            status, data, tok = e.code, e.read(), e.headers.get("sw-context-token")
        except (urllib.error.URLError, OSError):
            status, data, tok = 0, b"", None             # no answer within the timeout
        ms = (time.perf_counter() - started) * 1000
        try:
            payload = json.loads(data or b"null")
        except ValueError:
            payload = None
        return status, payload, tok or token, ms


def _errors(cart):
    errs = (cart or {}).get("errors") or {}
    return list(errs.values()) if isinstance(errs, dict) else errs


def _snapshot(cart):
    lines = [(li.get("type"), li.get("referencedId") or li.get("id"), li.get("quantity"),
              round((li.get("price") or {}).get("totalPrice") or 0, 2)) for li in (cart or {}).get("lineItems") or []]
    price = (cart or {}).get("price") or {}
    return {"lines": sorted(lines, key=lambda x: (str(x[0]), str(x[1]))), "total": round(price.get("totalPrice") or 0, 2),
            "position": round(price.get("positionPrice") or 0, 2)}


def _check_amounts(cart):
    out = []
    price = cart.get("price") or {}
    lines = cart.get("lineItems") or []
    s = sum((li.get("price") or {}).get("totalPrice") or 0 for li in lines)
    if abs((price.get("positionPrice") or 0) - s) > 0.011 * max(1, len(lines)):
        out.append(("sum-of-lines", "position %.2f, lines add up to %.2f" % (price.get("positionPrice") or 0, s)))
    if price.get("taxStatus") == "gross":
        shipping = sum(((d.get("shippingCosts") or {}).get("totalPrice") or 0) for d in cart.get("deliveries") or [])
        if abs((price.get("totalPrice") or 0) - (price.get("positionPrice") or 0) - shipping) > 0.011:
            out.append(("total", "total %.2f, position %.2f + shipping %.2f" % (
                price.get("totalPrice") or 0, price.get("positionPrice") or 0, shipping)))
    if (price.get("totalPrice") or 0) < 0:
        out.append(("not-negative", "total %.2f" % price.get("totalPrice")))
    return out


def run(shop, n=30, seed=1, log=None):
    """-> report: scenarios, violations, what the extensions added, latency."""
    rnd = random.Random(seed)
    status, data, _, _ = shop.call("POST", "/product", {
        "limit": 100, "filter": [{"type": "equals", "field": "active", "value": True}],
        "includes": {"product": ["id", "productNumber", "translated", "calculatedPrice", "available", "childCount"]}})
    # a product with variants is no article: only its variants go into a cart
    products = [p for p in (data or {}).get("elements") or [] if p.get("available") is not False and not p.get("childCount")]
    status, data, _, _ = shop.call("POST", "/payment-method", {"onlyAvailable": True})
    payments = [(p["id"], (p.get("translated") or {}).get("name") or p.get("name") or p.get("technicalName"))
                for p in (data or {}).get("elements") or []]
    if not products:
        raise RuntimeError("the shop lists no products through the Store API")
    scenarios, added, errors, reads = [], {}, {}, []
    for i in range(n):
        items = [(p["id"], p.get("productNumber"), rnd.choice((1, 1, 2, 3, 4, 5, 7, 10, 12, 20)))
                 for p in rnd.sample(products, min(len(products), rnd.randint(1, 4)))]
        sc = {"id": "c%02d" % (i + 1), "items": [{"product": num, "quantity": q} for _, num, q in items], "violations": []}
        status, cart, token, _ = shop.call("GET", "/checkout/cart")
        codes = [status]
        if payments:
            status, _, token, _ = shop.call("PATCH", "/context", {"paymentMethodId": payments[0][0]}, token)
            codes.append(status)
        status, cart, token, _ = shop.call("POST", "/checkout/cart/line-item", {"items": [
            {"type": "product", "referencedId": pid, "id": pid, "quantity": q} for pid, _, q in items]}, token)
        codes.append(status)
        status, cart, token, ms = shop.call("GET", "/checkout/cart", None, token)
        codes.append(status)
        reads.append(ms)
        first = _snapshot(cart)
        sc["total"], sc["ms"], sc["lines"] = first["total"], round(ms, 1), len(first["lines"])
        if status < 400 and cart:
            sc["violations"] += [{"rule": r, "detail": d} for r, d in _check_amounts(cart)]
            for li in cart.get("lineItems") or []:
                if li.get("type") != "product":
                    key = "%s: %s" % (li.get("type"), li.get("label"))
                    added[key] = added.get(key, 0) + 1
            for e in _errors(cart):
                key = e.get("messageKey") or e.get("key") or "error"
                errors[key] = errors.get(key, 0) + 1
        status, again, token, ms = shop.call("GET", "/checkout/cart", None, token)
        codes.append(status)
        reads.append(ms)
        if status < 400 and _snapshot(again) != first:
            sc["violations"].append({"rule": "stable", "detail": "%s -> %s" % (first["total"], _snapshot(again)["total"])})
        totals = []
        for pid, name in payments[1:] + payments[:1]:
            status, _, token, _ = shop.call("PATCH", "/context", {"paymentMethodId": pid}, token)
            codes.append(status)
            status, c, token, ms = shop.call("GET", "/checkout/cart", None, token)
            codes.append(status)
            reads.append(ms)
            if status < 400 and c:
                totals.append({"payment": name, "total": _snapshot(c)["total"]})
                sc["violations"] += [{"rule": r, "detail": "with %s: %s" % (name, d)} for r, d in _check_amounts(c)]
        sc["byPayment"] = totals
        if totals and abs(totals[-1]["total"] - first["total"]) > 0.011:
            sc["violations"].append({"rule": "payment-round-trip", "detail": "%.2f first, %.2f after the round trip" % (
                first["total"], totals[-1]["total"])})
        bad = [c for c in codes if c >= 500 or c == 0]
        if bad:
            sc["violations"].append({"rule": "no-server-error", "detail": "answers %s" % ", ".join(
                "none within %d s" % shop.timeout if c == 0 else str(c) for c in bad)})
        scenarios.append(sc)
        if log:
            log("  %s  %-48s total %8.2f  %s" % (sc["id"], ", ".join("%sx%s" % (x["quantity"], x["product"]) for x in sc["items"])[:48],
                                                 sc["total"], "ok" if not sc["violations"] else
                                                 "; ".join(v["rule"] for v in sc["violations"])))
    reads.sort()
    return {
        "shop": shop.url, "seed": seed, "scenarios": scenarios, "products": len(products),
        "payments": [name for _, name in payments],
        "rules": [{"name": r, "text": t, "violations": sum(1 for s in scenarios for v in s["violations"] if v["rule"] == r)}
                  for r, t in RULES],
        "added": dict(sorted(added.items(), key=lambda kv: -kv[1])),
        "errors": dict(sorted(errors.items(), key=lambda kv: -kv[1])),
        "latency": {"reads": len(reads), "median": round(statistics.median(reads), 1) if reads else None,
                    "p95": round(reads[int(len(reads) * 0.95) - 1], 1) if reads else None},
    }


def lean(report):
    """The run as a Lean module: the violations and the statement that there are none."""
    refs = ["%s %s" % (s["id"], v["rule"]) for s in report["scenarios"] for v in s["violations"]]
    body = "[]" if not refs else "[\n%s\n]" % ",\n".join('  "%s"' % r.replace('"', "'") for r in refs)
    proved = not refs
    return "\n".join([
        "/-!", "  # Generated carts", "  Generated by `zx carts` against %s, seed %d." % (report["shop"], report["seed"]), "-/", "",
        "namespace ShopCarts", "",
        "/-- Scenarios that were run. -/", "def zxCartsChecked : Nat := %d" % len(report["scenarios"]), "",
        "/-- Rules a scenario broke (scenario, rule). -/", "def zxCartViolations : List String :=", "  " + body.replace("\n", "\n  "), "",
        "/-- %sEvery scenario kept every rule: %s -/" % ("" if proved else "OPEN. ",
                                                       " ".join(t for _, t in RULES)),
        "theorem carts_keep_invariants :", "    zxCartViolations = [] := by", "  " + ("rfl" if proved else "sorry"), "",
        "end ShopCarts", ""])
