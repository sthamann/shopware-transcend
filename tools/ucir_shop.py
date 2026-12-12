"""Non-ordering integration probe for an installed ZxPortable in a disposable Shopware lab."""

import argparse
import json
import os
import statistics
import time
import urllib.parse
import urllib.request
import uuid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Sales channel URL including its path")
    parser.add_argument("product", help="In-stock product UUID")
    parser.add_argument("--expect", nargs="*", required=True, help="Expected UCIR decision IDs")
    parser.add_argument("--qty", type=int, default=1)
    parser.add_argument("--samples", type=int, default=20)
    a = parser.parse_args()
    base = urllib.parse.urlparse(a.url)
    if base.scheme != "https" and not (
        base.scheme == "http" and base.hostname in ("localhost", "127.0.0.1", "::1")
    ):
        parser.error("use https or a loopback lab")
    if not 1 <= a.samples <= 1000 or a.qty <= 0:
        parser.error("invalid samples or quantity")
    headers = {
        "sw-access-key": os.environ["SW_ACCESS_KEY"],
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    opener = urllib.request.build_opener(NoRedirect)

    def call(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            a.url.rstrip("/") + "/store-api/checkout/cart" + path, data=data, headers=headers
        )
        with opener.open(req, timeout=30) as resp:
            if "sw-context-token" in resp.headers:
                headers["sw-context-token"] = resp.headers["sw-context-token"]
            return json.load(resp)

    call("")
    if not headers.get("sw-context-token"):
        raise RuntimeError("no disposable context")
    added = call(
        "/line-item",
        {"items": [{"id": uuid.uuid4().hex, "type": "product", "referencedId": a.product, "quantity": a.qty}]},
    )

    def check(cart):
        lines = cart["lineItems"]
        if not any(i.get("referencedId") == a.product and i["quantity"] == a.qty for i in lines):
            raise RuntimeError("product missing")
        errors = cart.get("errors", {})
        if any(e.get("blockOrder") for e in (errors.values() if isinstance(errors, dict) else errors)):
            raise RuntimeError("checkout blocked")
        portable = sorted(
            (i["payload"]["ucir"], i["price"]["totalPrice"]) for i in lines if i["type"] == "zx-portable"
        )
        if sorted(a.expect) != [x[0] for x in portable]:
            raise RuntimeError(f"unexpected decisions {portable}")
        return portable, cart["price"]["totalPrice"]

    signature = check(added)
    times = []
    for _ in range(a.samples):
        started = time.monotonic_ns()
        fresh = call("")
        times.append((time.monotonic_ns() - started) / 1e6)
        if check(fresh) != signature:
            raise RuntimeError("unstable cart")
    print(
        json.dumps(
            {
                "cart": signature,
                "samples": len(times),
                "p50_ms": statistics.median(times),
                "p95_ms": sorted(times)[(95 * len(times) - 1) // 100],
            }
        )
    )


if __name__ == "__main__":
    main()
