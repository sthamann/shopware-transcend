#!/usr/bin/env python3
"""Capture what a shop shows for a list of requests, and compare it with an earlier capture.

A scenario file lists requests: Store API calls (JSON, compared field by field) and storefront pages
(HTML, compared as normalized text). Run once with the plugin installed natively to get the reference,
then again with it virtualized, with --compare reference.json.

    python3 tools/page_compare.py tests/scenarios/ZxShowcase.json --shop http://localhost:8180 \
        --key SWSC... -o native.json
    python3 tools/page_compare.py tests/scenarios/ZxShowcase.json ... -o bus.json --compare native.json
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request

VOLATILE = {"sw-context-token", "contextToken", "token"}


HOST: str | None = None
SHOP: str = ""


class SameShop(urllib.request.HTTPRedirectHandler):
    """A redirect to the shop's own domain goes to where the shop is reached."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urllib.parse.urlsplit(newurl)
        if HOST and parts.hostname == HOST.split(":")[0]:
            newurl = SHOP.rstrip("/") + urllib.parse.urlunsplit(("", "", parts.path, parts.query, ""))
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and HOST:
            new.add_unredirected_header("Host", HOST)
        return new


OPENER = urllib.request.build_opener(SameShop)


def fetch(shop: str, key: str, request: dict) -> tuple[int, bytes, float]:
    url = shop.rstrip("/") + request["path"]
    body = None
    headers = {"Accept": "application/json" if request["kind"] == "api" else "text/html"}
    if HOST and request["kind"] == "page":
        headers["Host"] = HOST  # the storefront answers only on its domain
    if request["kind"] == "api":
        headers["sw-access-key"] = key
        headers["Content-Type"] = "application/json"
        body = json.dumps(request.get("body", {})).encode()
    req = urllib.request.Request(url, data=body, headers=headers, method=request.get("method", "POST" if body else "GET"))
    started = time.perf_counter()
    try:
        with OPENER.open(req, timeout=60) as r:
            return r.status, r.read(), (time.perf_counter() - started) * 1000
    except urllib.error.HTTPError as e:
        return e.code, e.read(), (time.perf_counter() - started) * 1000


def clean_json(value):
    if isinstance(value, dict):
        return {k: clean_json(v) for k, v in value.items() if k not in VOLATILE}
    if isinstance(value, list):
        return [clean_json(v) for v in value]
    return value


def clean_html(raw: bytes, keep: str | None) -> list[str]:
    text = raw.decode("utf-8", "replace")
    if keep:
        m = re.search(keep, text, re.S)
        text = m.group(0) if m else ""
    text = re.sub(r"<(script|style|noscript)\b.*?</\1>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    # values that change on every request
    text = re.sub(r'(nonce|data-csrf[\w-]*|value)="[0-9a-f]{32,}"', r'\1=""', text)
    text = re.sub(r"\?\d{9,}", "", text)
    lines = []
    for tag in re.split(r"(?=<)", text):
        tag = re.sub(r"\s+", " ", tag).strip()
        if tag:
            lines.append(html.unescape(tag))
    return lines


def capture(scenarios: list[dict], shop: str, key: str) -> dict:
    out = {}
    for s in scenarios:
        status, raw, ms = fetch(shop, key, s)
        if s["kind"] == "api":
            try:
                content = clean_json(json.loads(raw))
            except ValueError:
                content = raw.decode("utf-8", "replace")[:2000]
        else:
            content = clean_html(raw, s.get("keep"))
        out[s["name"]] = {"status": status, "ms": round(ms, 1), "content": content}
    return out


def differences(a, b, path="", limit=8) -> list[str]:
    found: list[str] = []

    def walk(x, y, p):
        if len(found) >= limit:
            return
        if type(x) is not type(y) and not (isinstance(x, (int, float)) and isinstance(y, (int, float))):
            found.append(f"{p or '/'}: {json.dumps(x)[:160]} <> {json.dumps(y)[:160]}")
        elif isinstance(x, dict):
            for k in sorted(set(x) | set(y)):
                if k not in x or k not in y:
                    found.append(f"{p}/{k}: {'missing' if k not in x else json.dumps(x[k])[:160]} <> {'missing' if k not in y else json.dumps(y[k])[:160]}")
                else:
                    walk(x[k], y[k], f"{p}/{k}")
        elif isinstance(x, list):
            if len(x) != len(y):
                found.append(f"{p}: {len(x)} entries <> {len(y)}")
            for i, (u, v) in enumerate(zip(x, y)):
                walk(u, v, f"{p}/{i}")
        elif x != y:
            found.append(f"{p or '/'}: {json.dumps(x)[:160]} <> {json.dumps(y)[:160]}")

    walk(a, b, path)
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("scenarios")
    ap.add_argument("--shop", required=True)
    ap.add_argument("--key", required=True, help="sales channel access key")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--compare")
    ap.add_argument("--host", help="Host header for storefront pages, when the shop's domain is not where it is reached")
    ap.add_argument("--warm", type=int, default=1, help="requests before the measured one, to fill caches")
    args = ap.parse_args()
    global HOST, SHOP
    HOST, SHOP = args.host, args.shop
    scenarios = json.load(open(args.scenarios))["requests"]
    for _ in range(args.warm):
        capture(scenarios, args.shop, args.key)
    got = capture(scenarios, args.shop, args.key)
    json.dump(got, open(args.output, "w"), indent=1, ensure_ascii=False)
    for name, r in got.items():
        print(f"  {r['status']}  {r['ms']:7.1f} ms  {name}")
    if not args.compare:
        return 0
    ref = json.load(open(args.compare))
    same = 0
    for name, r in got.items():
        diff = differences(ref.get(name, {}).get("content"), r["content"])
        if ref.get(name, {}).get("status") != r["status"]:
            diff.insert(0, f"status {ref.get(name, {}).get('status')} <> {r['status']}")
        if diff:
            print(f"  DIFFERENT  {name}")
            for d in diff:
                print(f"    {d}")
        else:
            same += 1
    print(f"compared with {args.compare}: {same} of {len(got)} equal")
    return 0 if same == len(got) else 1


if __name__ == "__main__":
    sys.exit(main())
