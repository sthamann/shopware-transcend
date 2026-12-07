"""Backend generator: the service an app's manifest points to.

Everything an app declares as a URL (registration, webhooks, action buttons,
admin modules, payment, tax, gateways, flow actions, MCP tools) has to be
answered by a server that speaks Shopware's app protocol: the registration
handshake, HMAC-signed requests and signed responses. That part is the same
for every app, so it is generated. What the endpoints *do* is the app's own
logic: one stub per endpoint in handlers.py, and for a plugin the stub names
the PHP class and method it has to take over.

The generated service uses only the Python standard library and ships a
self-test that plays Shopware's side of the protocol against it.
"""
from __future__ import annotations

import json
import pprint
import re
from urllib.parse import urlsplit

from .compile import compile_graph
from .xmlcodec import aslist

PAYMENT_URLS = ("pay-url", "finalize-url", "validate-url", "capture-url", "refund-url", "recurring-url")
# endpoint type -> (how the request arrives, what the stub answers)
_UNPAID = '{"message": "%(name)s is not implemented"}'
TYPES = {
    "webhook": ("post", "None", "An event of the shop. Return nothing."),
    "action": ("post", '{"actionType": "notification", "payload": {"status": "success", "message": %(label)r}}',
               "A button in the Administration. Return a notification, openModal, openNewTab or reload action."),
    "module": ("iframe", '"<!doctype html><title>%(name)s</title><h1>%(name)s</h1>"',
               "A page shown inside the Administration. Return its HTML."),
    # The answers below are what a Shopware 6.7 shop was seen to accept. `status` is a transition of the
    # transaction (paid, authorize, process, ...); `message` makes the shop treat the payment as failed.
    "payment-pay": ("post", _UNPAID,
                    'Start a payment. Return {"status": "paid"} or {"redirectUrl": ...}; {"message": ...} fails it.'),
    "payment-finalize": ("post", _UNPAID, 'The customer came back. Return {"status": "paid"}; {"message": ...} fails it.'),
    "payment-validate": ("post", '{"preOrderPayment": {}}',
                         'Validate before the order exists. Return {"preOrderPayment": {...}}, which the shop hands '
                         'to pay; {"message": ...} refuses the order.'),
    "payment-capture": ("post", _UNPAID, 'Capture a prepared payment. Return {"status": "paid"}; {"message": ...} fails it.'),
    "payment-refund": ("post", _UNPAID, 'Refund. Return {"status": "complete"}; {"message": ...} fails it.'),
    "payment-recurring": ("post", _UNPAID, 'Charge a subscription. Return {"status": "paid"}; {"message": ...} fails it.'),
    "tax": ("post", "{}",
            'Calculate taxes. Return {"lineItemTaxes": {...}, "deliveryTaxes": {...}, "cartPriceTaxes": [...]}; '
            "{} keeps the shop's own taxes."),
    "gateway-checkout": ("post", "[]", "Change what checkout offers. Return a list of commands; [] changes nothing."),
    "gateway-context": ("post", "[]", "Change the customer's context. Return a list of commands; [] changes nothing."),
    "gateway-inAppPurchases": ("post", '{"purchases": payload.get("purchases", [])}',
                               "Filter the in-app purchases the shop may use. Return the ones that stay."),
    "flow-action": ("post", "None", "An action of the Flow Builder. Return nothing."),
    "mcp-tool": ("post", '{"success": False, "error": "%(name)s is not implemented"}',
                 'A tool call of an AI agent. Return {"success": True, "data": {...}}; the agent gets the JSON as text.'),
    "mcp-prompt": ("post", '{"success": False, "error": "%(name)s is not implemented"}',
                   'A prompt requested by an AI agent. Return a list of messages: [{"role": "user", "content": "..."}].'),
    "mcp-resource": ("post", '{"success": False, "error": "%(name)s is not implemented"}',
                     'A resource read by an AI agent. Return {"success": True, "data": {...}}; the agent gets the JSON.'),
}


def _ident(text):
    s = re.sub(r"[^a-z0-9]+", "_", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(text or "")).lower()).strip("_")
    return s or "x"


def _path(url):
    return urlsplit(str(url or "")).path or "/"


def endpoints(app):
    """Every URL the app declares. -> (registration path or None, [endpoint])

    endpoint: {type, name, fn, path, host, ref, event}
    """
    out, taken, registration = [], set(), None

    def add(kind, name, url, node, event=None):
        if not isinstance(url, str) or not re.match(r"https?://", url):
            return                      # empty, or dispatched inside the shop (a path to an app script)
        fn, i = _ident("%s_%s" % (kind.replace("payment-", "payment_").replace("gateway-", "gateway_"), name)), 1
        base = fn
        while fn in taken:
            i += 1
            fn = "%s_%d" % (base, i)
        taken.add(fn)
        out.append({"type": kind, "name": str(name), "fn": fn, "path": _path(url),
                    "host": urlsplit(url).netloc, "ref": node.id, "event": event})

    for n in app.nodes.values():
        k, c = n.kind, n.config
        if k == "app.setup" and c.get("registrationUrl"):
            registration = _path(c["registrationUrl"])
        elif k == "app.webhook":
            add("webhook", c.get("name") or c.get("event"), c.get("url"), n, c.get("event"))
        elif k == "app.action-button":
            add("action", c.get("action"), c.get("url"), n)
        elif k == "app.admin-module":
            add("module", c.get("name"), c.get("source"), n)
        elif k == "app.main-module":
            add("module", "main", c.get("source"), n)
        elif k == "app.base-app-url":
            add("module", "sdk", c.get("url"), n)
        elif k == "app.payment-method":
            for key in PAYMENT_URLS:
                add("payment-" + key[:-4], c.get("identifier"), c.get(key), n)
        elif k == "app.tax-provider":
            add("tax", c.get("identifier"), c.get("process-url"), n)
        elif k == "app.gateways":
            for key in ("checkout", "context", "inAppPurchases"):
                add("gateway-" + key, key, c.get(key), n)
        elif k == "app.flow-action":
            meta = c.get("meta") if isinstance(c.get("meta"), dict) else {}
            add("flow-action", meta.get("name"), meta.get("url"), n)
        elif k in ("app.mcp-tool", "app.mcp-prompt", "app.mcp-resource"):
            add(k[len("app."):], c.get("name"), c.get("url"), n)
    return registration, out


_URL_KINDS = ("app.setup", "app.webhook", "app.action-button", "app.admin-module", "app.main-module",
              "app.base-app-url", "app.payment-method", "app.tax-provider", "app.gateways", "app.flow-action",
              "app.mcp-tool", "app.mcp-prompt", "app.mcp-resource")


def rehost(app, base, secret=None):
    """Point every backend URL of the app at `base`, keeping the paths. -> number of URLs changed

    For trying an app against the generated backend: the shop then calls the
    address the backend runs at instead of the vendor's. <allowed-hosts> gains
    the new host. `secret` is written as <setup><secret>: a shop that did not
    get the app from the store signs the registration with it (development only)."""
    base = base.rstrip("/")
    registration, eps = endpoints(app)
    setup = app.first("app.setup")
    hosts = set(e["host"] for e in eps)
    if setup and setup.config.get("registrationUrl"):
        hosts.add(urlsplit(setup.config["registrationUrl"]).netloc)
    changed = [0]

    def walk(value):
        if isinstance(value, dict):
            return dict((k, walk(v)) for k, v in value.items())
        if isinstance(value, list):
            return [walk(v) for v in value]
        if isinstance(value, str) and re.match(r"https?://", value) and urlsplit(value).netloc in hosts:
            parts = urlsplit(value)
            moved = base + (parts.path or "") + ("?" + parts.query if parts.query else "")
            changed[0] += moved != value
            return moved
        return value

    for n in app.nodes.values():
        if n.kind in _URL_KINDS:
            n.config = walk(n.config)
    if secret and setup is not None:
        setup.config["secret"] = secret
    allowed = app.first("app.allowed-hosts")
    host = urlsplit(base).hostname or ""          # a host name, as Shopware compares it: no port
    if allowed is not None and changed[0]:
        listed = allowed.config.get("host")
        listed = listed if isinstance(listed, list) else ([listed] if listed else [])
        if host not in listed:
            allowed.config["host"] = listed + [host]
    return changed[0]


def _handlers(eps, contract):
    ported = dict((w["event"], w.get("handlers") or []) for w in (contract or {}).get("webhooks") or [])
    lines = ['"""What the app does. One function per endpoint the manifest declares.',
             "",
             "server.py has already checked the signature when a function is called.",
             "shop.id and shop.url identify the shop; shop.api calls its Admin API, for example",
             '    shop.api.post("/api/search/product", {"limit": 1})',
             "",
             "Each function starts with the answer that changes nothing in the shop, where Shopware has one",
             "(taxes, gateways, payment validation). A payment starts with a message, which the shop shows as a",
             "failed payment. Raise NotImplementedError to answer 501 instead: a shop in production then logs it",
             'and goes on where it can, a shop in development mode stops with the error."""', "", ""]
    for ep in eps:
        how, answer, doc = TYPES[ep["type"]]
        args = "shop, query" if how == "iframe" else "shop, payload"
        lines.append("def %s(%s):" % (ep["fn"], args))
        text = ['r"""%s' % doc, "", "Declared by %s%s." % (ep["ref"], " for the event " + ep["event"] if ep["event"] else "")]
        for h in ported.get(ep["event"], []) if ep["event"] else []:
            text.append("Takes over %s::%s%s." % (h.get("class"), h.get("method"),
                                                 " (priority %s)" % h["priority"] if h.get("priority") else ""))
        text[-1] += '"""'
        lines += ["    " + t if t else "" for t in text]
        if answer == "NotImplemented":
            lines.append('    raise NotImplementedError("%s")' % ep["fn"])
        else:
            lines.append("    return " + answer % {"name": ep["name"], "label": "%s received" % ep["name"]})
        lines += ["", ""]
    for job in (contract or {}).get("jobs") or []:
        fn = "job_" + _ident(job.get("name") or job.get("class"))
        lines += ["def %s(shops):" % fn,
                  '    r"""Scheduled job, every %s seconds. Takes over %s.\n\n    `shops` are the registered shops."""'
                  % (job.get("interval") or "?", job.get("class")),
                  "    return None", "", ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def _porting(name, contract, plan):
    lines = ["# Porting %s" % name, "",
             "The app package holds everything Shopware runs itself. What is listed here is the plugin's PHP",
             "that has to run in this backend instead. `legacy/` holds the original files for reference.", ""]
    hooks = (contract or {}).get("webhooks") or []
    if hooks:
        lines += ["## Event handlers", "", "| Event | Was | Now |", "|---|---|---|"]
        for w in hooks:
            for h in w.get("handlers") or [{}]:
                lines.append("| `%s` | `%s::%s` | `handlers.py` |" % (w["event"], h.get("class", "-"), h.get("method", "-")))
        lines.append("")
    if (contract or {}).get("jobs"):
        lines += ["## Scheduled jobs", "", "| Job | Every | Was |", "|---|---|---|"]
        for j in contract["jobs"]:
            lines.append("| `%s` | %s s | `%s` |" % (j.get("name"), j.get("interval"), j.get("class")))
        lines.append("")
    code = (contract or {}).get("code") or []
    if code:
        verdicts = dict((p["node"], p) for p in plan or [])
        lines += ["## Classes", "", "| Class | Kind | What to do |", "|---|---|---|"]
        for c in code:
            p = verdicts.get("php:" + str(c.get("class"))) or {}
            lines.append("| `%s` | %s | %s |" % (c.get("class"), c.get("kind"),
                                                (p.get("why") or "").replace("|", "/").replace("\n", " ")))
        lines.append("")
    return "\n".join(lines)


def generate(app, contract=None, plan=None, source=None):
    """-> {path: bytes}, the backend for the app graph `app`.

    contract, plan: from the projection of a plugin (cloud.project), to name what each stub takes over.
    source: the plugin graph; its PHP files are added under legacy/ for reference.
    """
    registration, eps = endpoints(app)
    name = app.meta.get("name") or "App"
    routes = {}
    for ep in eps:
        routes.setdefault(ep["path"], []).append(
            {"type": ep["type"], "fn": ep["fn"], "event": ep["event"], "how": TYPES[ep["type"]][0]})
    jobs = [{"fn": "job_" + _ident(j.get("name") or j.get("class")), "interval": j.get("interval") or 3600}
            for j in (contract or {}).get("jobs") or []]
    server = (_SERVER.replace("__APP_NAME__", repr(str(name)))
              .replace("__REGISTRATION__", repr(registration))
              .replace("__ROUTES__", pprint.pformat(routes, width=110))
              .replace("__JOBS__", pprint.pformat(jobs, width=110)))
    hosts = sorted(set(ep["host"] for ep in eps))
    readme = _README % {
        "name": name, "count": len(eps),
        "registration": registration or "(the manifest has no <setup>; nothing can be verified)",
        "hosts": ", ".join(hosts) or "-",
        "table": "\n".join("| `%s` | %s | `%s` |" % (ep["path"], ep["type"], ep["fn"]) for ep in eps) or "| - | - | - |"}
    files = {
        "server.py": server.encode("utf-8"),
        "handlers.py": _handlers(eps, contract).encode("utf-8"),
        "selftest.py": _SELFTEST.encode("utf-8"),
        "README.md": readme.encode("utf-8"),
        "endpoints.json": (json.dumps({"app": name, "registration": registration, "endpoints": eps,
                                       "jobs": jobs}, indent=2) + "\n").encode("utf-8"),
    }
    if contract and (contract.get("code") or contract.get("webhooks") or contract.get("jobs")):
        files["PORTING.md"] = _porting(name, contract, plan).encode("utf-8")
    if source is not None and contract:
        compiled = compile_graph(source)
        for c in contract.get("code") or []:
            for path in aslist(c.get("files")):
                if path in compiled and path.endswith(".php"):
                    files["legacy/" + path] = compiled[path]
    return files


_README = """# Backend of %(name)s

Generated by ZX from the app's manifest. It answers the %(count)d URLs the app declares and speaks
Shopware's app protocol: the registration handshake, signed requests, signed responses.

    APP_SECRET=... APP_URL=https://your-host python3 server.py     # serves on $PORT, default 8000
    python3 selftest.py                                             # plays Shopware's side against it

- `server.py` is the protocol. Regenerate it when the manifest changes; do not edit it.
- `handlers.py` is yours: one function per endpoint. Regenerating does not touch a handlers.py that exists.
- `shops.json` (or $SHOPS_FILE) holds the shops that registered, with their secrets. Keep it private.

APP_SECRET is the secret Shopware knows for this app (from the Store, or `<secret>` in a development
manifest). APP_URL is the public address of this service; the manifest's URLs must point to it
(hosts in the manifest: %(hosts)s).

Registration: `%(registration)s`

| Path | Kind | Function in handlers.py |
|---|---|---|
%(table)s
"""

_SERVER = r'''#!/usr/bin/env python3
"""App backend. Generated by ZX; the logic lives in handlers.py.

Protocol, as Shopware implements it (src/Core/Framework/App):
  registration  GET  ?shop-id&shop-url&timestamp, header shopware-app-signature = HMAC(query, APP_SECRET)
                -> {"proof": HMAC(shopId + shopUrl + appName, APP_SECRET), "secret": new, "confirmation_url"}
  confirmation  POST {"apiKey","secretKey","shopUrl","shopId","timestamp"},
                header shopware-shop-signature = HMAC(body, the new secret)
  requests      POST body with source.shopId, header shopware-shop-signature = HMAC(body, shop secret)
  iframes       GET  ?shop-id&...&shopware-shop-signature = HMAC(query before the signature, shop secret)
  responses     header shopware-app-signature = HMAC(body, shop secret) on every answer to such a POST,
                an empty or failing one included: the shop checks it before it looks at the status
"""
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_NAME = __APP_NAME__
REGISTRATION = __REGISTRATION__
ROUTES = __ROUTES__
JOBS = __JOBS__
MAX_BODY = 8 * 1024 * 1024


def sign(data, secret):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hmac.new(secret.encode("utf-8"), data, hashlib.sha256).hexdigest()


def same(a, b):
    return hmac.compare_digest(str(a or ""), str(b or ""))


class Refused(Exception):
    def __init__(self, status, message):
        Exception.__init__(self, message)
        self.status = status


class Api(object):
    """The shop's Admin API, with the credentials the shop handed over at registration."""

    def __init__(self, record):
        self.record, self.token, self.until = record, None, 0

    def _token(self):
        if self.token and time.time() < self.until - 30:
            return self.token
        reply = self._send("POST", "/api/oauth/token", {
            "grant_type": "client_credentials", "client_id": self.record["apiKey"],
            "client_secret": self.record["secretKey"]}, auth=False)
        self.token, self.until = reply["access_token"], time.time() + int(reply.get("expires_in", 600))
        return self.token

    def _send(self, method, path, body=None, auth=True):
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + self._token()
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(self.record["shopUrl"].rstrip("/") + path, data, headers, method=method)
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
        return json.loads(raw.decode("utf-8")) if raw else None

    def get(self, path):
        return self._send("GET", path)

    def post(self, path, body=None):
        return self._send("POST", path, body if body is not None else {})

    def patch(self, path, body):
        return self._send("PATCH", path, body)

    def delete(self, path):
        return self._send("DELETE", path)


class Shop(object):
    def __init__(self, shop_id, record):
        self.id, self.url, self.record = shop_id, record.get("shopUrl"), record
        self.api = Api(record)


class Shops(object):
    """Registered shops in one JSON file. Writes are atomic; one process at a time."""

    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()

    def _read(self):
        try:
            with open(self.path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def get(self, shop_id):
        return self._read().get(str(shop_id))

    def all(self):
        return [Shop(k, v) for k, v in self._read().items() if v.get("secret")]

    def update(self, shop_id, change):
        with self.lock:
            data = self._read()
            record = data.get(str(shop_id)) or {}
            change(record)
            data[str(shop_id)] = record
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=1)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
            return record


class App(object):
    def __init__(self, handlers, app_secret, app_url, shops_file):
        self.handlers, self.secret, self.url = handlers, app_secret, app_url.rstrip("/")
        self.shops = Shops(shops_file)
        self.confirmation = (REGISTRATION or "/register").rstrip("/") + "/confirm"

    # -- registration --------------------------------------------------------
    def register(self, query, headers):
        if not same(sign(query, self.secret), headers.get("shopware-app-signature")):
            raise Refused(401, "The registration request is not signed with the app secret.")
        values = urllib.parse.parse_qs(query, keep_blank_values=True)
        shop_id, shop_url = values.get("shop-id", [""])[0], values.get("shop-url", [""])[0]
        if not shop_id or not shop_url:
            raise Refused(400, "shop-id and shop-url are required.")
        known = self.shops.get(shop_id)
        if known and known.get("secret") and os.environ.get("ALLOW_UNSIGNED_REREGISTRATION") != "1":
            # A shop we know proves that it is the same shop by signing with its current secret.
            if not same(sign(query, known["secret"]), headers.get("shopware-shop-signature")):
                raise Refused(401, "This shop is registered; the request does not carry its current signature.")
        secret = secrets.token_hex(32)

        def pending(record):
            record["pending"] = {"secret": secret, "shopUrl": shop_url}

        self.shops.update(shop_id, pending)
        return {"proof": sign(shop_id + shop_url + APP_NAME, self.secret), "secret": secret,
                "confirmation_url": self.url + self.confirmation}

    def confirm(self, body, headers):
        try:
            data = json.loads(body.decode("utf-8"))
        except ValueError:
            raise Refused(400, "The confirmation is not JSON.")
        record = self.shops.get(data.get("shopId")) or {}
        waiting = record.get("pending")
        if not waiting or not same(sign(body, waiting["secret"]), headers.get("shopware-shop-signature")):
            raise Refused(401, "The confirmation is not signed with the secret of the registration.")

        def confirmed(rec):
            rec.pop("pending", None)
            rec.update({"secret": waiting["secret"], "shopUrl": data.get("shopUrl") or waiting["shopUrl"],
                        "apiKey": data.get("apiKey"), "secretKey": data.get("secretKey")})

        self.shops.update(data["shopId"], confirmed)

    # -- requests of a registered shop -----------------------------------------
    def shop(self, shop_id):
        record = self.shops.get(shop_id)
        if not record or not record.get("secret"):
            raise Refused(401, "Unknown shop.")
        return Shop(str(shop_id), record)

    def call(self, name, *args):
        fn = getattr(self.handlers, name, None)
        if fn is None:
            raise Refused(501, "handlers.py has no function %s." % name)
        try:
            return fn(*args)
        except NotImplementedError as e:
            raise Refused(501, "%s is not implemented." % (e.args[0] if e.args else name))

    def sender(self, route, body, headers):
        """Who sent a signed POST, and which function it is for. Calls nothing yet."""
        try:
            payload = json.loads(body.decode("utf-8"))
        except ValueError:
            raise Refused(400, "The request is not JSON.")
        source = payload.get("source") if isinstance(payload, dict) else None
        shop = self.shop((source or {}).get("shopId"))
        if not same(sign(body, shop.record["secret"]), headers.get("shopware-shop-signature")):
            raise Refused(401, "The request is not signed with the shop's secret.")
        event = (payload.get("data") or {}).get("event") if isinstance(payload.get("data"), dict) else None
        entry = next((r for r in route if r.get("event") and r["event"] == event), route[0])
        return shop, entry, payload

    def iframe(self, route, query):
        marker = "&shopware-shop-signature="
        cut = query.rfind(marker)
        values = urllib.parse.parse_qs(query, keep_blank_values=True)
        shop = self.shop(values.get("shop-id", [""])[0])
        if cut < 0 or not same(sign(query[:cut], shop.record["secret"]), query[cut + len(marker):]):
            raise Refused(401, "The request is not signed with the shop's secret.")
        return shop, self.call(route[0]["fn"], shop, dict((k, v[0]) for k, v in values.items()))


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        server_version = "zx-app-backend"

        def log_message(self, fmt, *args):
            if os.environ.get("QUIET") != "1":
                sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

        def reply(self, status, body=b"", kind="application/json", secret=None):
            self.send_response(status)
            if body:
                self.send_header("Content-Type", kind)
            if secret:      # also for an empty body and for an error: the shop checks this before the status
                self.send_header("shopware-app-signature", sign(body, secret))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def handle_one(self, method):
            parts = urllib.parse.urlsplit(self.path)
            headers = dict((k.lower(), v) for k, v in self.headers.items())
            secret = None       # the shop's secret, once the request is known to come from that shop
            try:
                length = int(headers.get("content-length") or 0)
                if length > MAX_BODY:
                    raise Refused(413, "The request is too large.")
                body = self.rfile.read(length) if length else b""
                if method == "GET" and REGISTRATION and parts.path == REGISTRATION:
                    return self.reply(200, json.dumps(app.register(parts.query, headers)).encode("utf-8"))
                if method == "POST" and parts.path == app.confirmation:
                    app.confirm(body, headers)
                    return self.reply(204)
                if method == "GET" and parts.path == "/health":
                    return self.reply(200, b'{"status": "ok"}')
                route = ROUTES.get(parts.path)
                if not route:
                    raise Refused(404, "Nothing is declared at %s." % parts.path)
                if method == "GET" and route[0]["how"] == "iframe":
                    shop, result = app.iframe(route, parts.query)
                    return self.reply(200, str(result or "").encode("utf-8"), "text/html; charset=utf-8")
                if method == "POST" and route[0]["how"] == "post":
                    shop, entry, payload = app.sender(route, body, headers)
                    secret = shop.record["secret"]
                    result = app.call(entry["fn"], shop, payload)
                    if result is None:
                        return self.reply(204, secret=secret)
                    return self.reply(200, json.dumps(result).encode("utf-8"), secret=secret)
                raise Refused(405, "%s is not how %s is called." % (method, parts.path))
            except Refused as e:
                self.reply(e.status, json.dumps({"error": str(e)}).encode("utf-8"), secret=secret)
            except Exception as e:      # a handler failed: say so, do not take the server down
                sys.stderr.write("handler failed: %r\n" % (e,))
                self.reply(500, json.dumps({"error": "The handler failed."}).encode("utf-8"), secret=secret)

        def do_GET(self):
            self.handle_one("GET")

        def do_POST(self):
            self.handle_one("POST")

    return Handler


def run_jobs(app, stop):
    due = dict((job["fn"], time.time() + job["interval"]) for job in JOBS)
    while not stop.wait(1):
        for job in JOBS:
            if time.time() >= due[job["fn"]]:
                due[job["fn"]] = time.time() + job["interval"]
                try:
                    app.call(job["fn"], app.shops.all())
                except Exception as e:
                    sys.stderr.write("job %s failed: %r\n" % (job["fn"], e))


def serve(handlers, app_secret, app_url, shops_file, port=0, host="127.0.0.1"):
    """-> (server, app). The caller runs server.serve_forever()."""
    app = App(handlers, app_secret, app_url, shops_file)
    return ThreadingHTTPServer((host, port), make_handler(app)), app


def main():
    import handlers
    secret = os.environ.get("APP_SECRET")
    if not secret:
        sys.exit("Set APP_SECRET to the secret Shopware knows for this app.")
    port = int(os.environ.get("PORT") or 8000)
    url = os.environ.get("APP_URL") or "http://localhost:%d" % port
    server, app = serve(handlers, secret, url, os.environ.get("SHOPS_FILE") or "shops.json", port,
                        os.environ.get("HOST") or "0.0.0.0")
    stop = threading.Event()
    if JOBS:
        threading.Thread(target=run_jobs, args=(app, stop), daemon=True).start()
    print("%s backend on port %d, %d endpoints, public address %s" % (APP_NAME, port, len(ROUTES), url))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
'''

_SELFTEST = r'''#!/usr/bin/env python3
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
                check(what + " signs its answer, whatever the status",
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
'''
