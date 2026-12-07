#!/usr/bin/env python3
"""Plays Shopware's side of the app protocol against server.py.

Registers a shop, confirms it, then calls every declared endpoint once with
a signed request and checks the signature of every answer. Uses a temporary
shop file and a test secret; nothing leaves this machine.
"""
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

import handlers
import server

APP_SECRET, SHOP_ID, SHOP_URL = "selftest-app-secret", "selftestShop0001", "https://shop.invalid"


def http(method, url, body=None, headers=None):
    request = urllib.request.Request(url, body, headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, dict((k.lower(), v) for k, v in response.headers.items()), response.read()
    except urllib.error.HTTPError as e:
        return e.code, dict((k.lower(), v) for k, v in e.headers.items()), e.read()


def main():
    os.environ["QUIET"] = "1"
    tmp = tempfile.mkdtemp()
    httpd, app = server.serve(handlers, APP_SECRET, "http://127.0.0.1:0", os.path.join(tmp, "shops.json"))
    port = httpd.server_address[1]
    app.url = base = "http://127.0.0.1:%d" % port
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    done, failed = [], []

    def check(what, ok):
        (done if ok else failed).append(what)

    try:
        if server.REGISTRATION:
            query = urllib.parse.urlencode({"shop-id": SHOP_ID, "shop-url": SHOP_URL, "timestamp": "1700000000"})
            url = base + server.REGISTRATION + "?" + query
            status, _, _ = http("GET", url, headers={"shopware-app-signature": "wrong"})
            check("registration with a wrong signature is refused", status == 401)
            status, _, raw = http("GET", url, headers={"shopware-app-signature": server.sign(query, APP_SECRET)})
            reply = json.loads(raw.decode("utf-8")) if status == 200 else {}
            check("registration answers with the proof",
                  reply.get("proof") == server.sign(SHOP_ID + SHOP_URL + server.APP_NAME, APP_SECRET))
            secret = reply.get("secret") or ""
            body = json.dumps({"apiKey": "SWIATEST", "secretKey": "test", "timestamp": "1700000001",
                               "shopUrl": SHOP_URL, "shopId": SHOP_ID}).encode("utf-8")
            confirm = reply.get("confirmation_url") or base + "/register/confirm"
            status, _, _ = http("POST", confirm, body, {"shopware-shop-signature": "wrong"})
            check("confirmation with a wrong signature is refused", status == 401)
            status, _, _ = http("POST", confirm, body, {"shopware-shop-signature": server.sign(body, secret)})
            check("confirmation is accepted", status == 204)
            status, _, _ = http("GET", url, headers={"shopware-app-signature": server.sign(query, APP_SECRET)})
            check("a second registration without the shop's signature is refused", status == 401)
            status, _, raw = http("GET", url, headers={
                "shopware-app-signature": server.sign(query, APP_SECRET),
                "shopware-shop-signature": server.sign(query, secret)})
            rotated = json.loads(raw.decode("utf-8")).get("secret") if status == 200 else None
            check("re-registration hands out a different secret", bool(rotated) and rotated != secret)
        else:
            secret = "selftest-shop-secret"
            app.shops.update(SHOP_ID, lambda r: r.update({"secret": secret, "shopUrl": SHOP_URL}))

        for path, route in sorted(server.ROUTES.items()):
            for entry in route:
                what = "%s %s" % (entry["type"], path)
                if entry["how"] == "iframe":
                    query = urllib.parse.urlencode({"shop-id": SHOP_ID, "shop-url": SHOP_URL,
                                                    "timestamp": "1700000002", "sw-version": "6.7.0.0"})
                    status, _, _ = http("GET", "%s%s?%s&shopware-shop-signature=wrong" % (base, path, query))
                    check(what + " refuses a wrong signature", status == 401)
                    signed = "%s&shopware-shop-signature=%s" % (query, server.sign(query, secret))
                    status, _, _ = http("GET", "%s%s?%s" % (base, path, signed))
                    check(what + " answers", status in (200, 501))
                    continue
                body = json.dumps({"source": {"url": SHOP_URL, "shopId": SHOP_ID, "appVersion": "1.0.0"},
                                   "data": {"event": entry.get("event"), "payload": []},
                                   "timestamp": 1700000003}).encode("utf-8")
                status, _, _ = http("POST", base + path, body, {"shopware-shop-signature": "wrong"})
                check(what + " refuses a wrong signature", status == 401)
                status, headers, raw = http("POST", base + path, body,
                                            {"shopware-shop-signature": server.sign(body, secret)})
                check(what + " answers", status in (200, 204, 501))
                if status == 200:
                    check(what + " signs its answer",
                          headers.get("shopware-app-signature") == server.sign(raw, secret))
        status, _, _ = http("POST", base + "/not-declared", b"{}")
        check("an undeclared path is 404", status == 404)
    finally:
        httpd.shutdown()
        httpd.server_close()
    for what in failed:
        print("FAILED  " + what)
    print("%d checks, %d failed" % (len(done) + len(failed), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
