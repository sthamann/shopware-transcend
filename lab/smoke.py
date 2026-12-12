"""Build time loopback test. Only built-in public examples, no external API calls."""

import base64
import hashlib
import io
import json
import random
import subprocess
import sys
import time
import urllib.request
import zipfile

from .server import CHUNK, DEMOS, ROOT


def provider_test(post):
    def archive(name, filename, source):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            z.writestr(name + "/" + filename, source)
        return {"name": name + ".zip", "data": base64.b64encode(data.getvalue()).decode()}

    inputs = {
        "files": [
            archive("RateCaller", "a.php", "<?php function quote($subtotal){return merchant_rate($subtotal)+1;}"),
            archive("RateMath", "b.js", "export function rate(amount) {return amount * 2;}"),
        ],
        "routes": [
            {"event": "price", "owner": "RateCaller", "name": "quote", "inputs": ["/subtotal"]},
            {
                "owner": "RateCaller",
                "import": "function:merchant_rate",
                "provider": "RateMath",
                "name": "rate",
                "inputs": ["/0"],
            },
        ],
    }
    app = post("compile", inputs)["application"]
    assert app["providers"] == 1
    tx = {"tenant": app["tenant"], "steps": [{"event": "price", "payload": {"subtotal": 7}}]}
    reply = post("dispatch", dict(inputs, pin=app["pin"], transaction=tx))
    assert reply["status"] == "committed" and reply["values"][0]["results"] == [15]
    assert [t["owner"] for t in reply["trace"]] == ["RateCaller", "RateMath"]
    print("Cross package provider OK")


def check():
    from websockets.sync.client import connect

    for _ in range(50):
        try:
            with urllib.request.urlopen("http://127.0.0.1:8889/api/status", timeout=3) as response:
                assert json.load(response)["rust"]
            break
        except OSError:
            time.sleep(0.1)
    else:
        raise RuntimeError("no loopback connection")

    def post(path, body):
        req = urllib.request.Request(
            "http://127.0.0.1:8889/api/" + path,
            data=json.dumps(body).encode(),
            headers={"X-Transcend": "1", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as reply:
            return json.load(reply)

    provider_test(post)
    together = post("compile", {"demo": "all", "mode": "static"})
    assert not together["failed"] and together["bundle"] and len(together["rows"]) == 4
    assert {r["platform"] for r in together["rows"]} == {
        "shopware-app",
        "shopware-plugin",
        "woocommerce",
        "magento2",
    }
    print("Combined release OK", together["sha"])
    frame = {
        "tenant": "demo",
        "today": "2026-12-12",
        "now": "2026-12-12T10:00:00+00:00",
        "steps": [
            {"event": "ui.SwagCompleteApp.E0"},
            {"event": "cart.fees", "payload": {"cart": {"subtotal": 30}}},
            {
                "event": "checkout.order.before",
                "payload": {"quote": {"acme_delivery_date": "2026-12-19"}, "order": {"id": "order-1"}},
            },
            {"event": "checkout.order.placed", "payload": {"order": {"id": "order-1"}, "context": {}}},
        ],
    }
    frame["answers"] = []

    def dispatch():
        return post("dispatch", {"demo": "all", "pin": together["application"]["pin"], "transaction": frame})

    query = dispatch()["call"]
    assert query["symbol"] == "method:search"
    frame["answers"].append({"call": query, "result": [{"id": "bundle"}]})
    export = dispatch()["call"]
    assert export["symbol"] == "method:request" and export["args"][3]["timeout"] == 5
    frame["answers"].append({"call": export, "error": {"type": "RuntimeException", "message": "offline"}})
    failed = dispatch()
    assert failed["status"] == "raised" and not failed.get("effects") and not failed.get("state")
    frame["answers"][-1] = {"call": export, "result": {"status": 202}}
    receipt = dispatch()
    assert receipt["status"] == "committed" and len(receipt["trace"]) == 5
    assert receipt["state"]["SwagCompleteApp"]["Surface"]["is-followed"]
    assert [row["kind"] for row in receipt["effects"]] == ["cart.fee", "record.set", "config.set"]
    print("Application transaction OK", receipt["calls"])
    row = next(r for r in together["rows"] if r["platform"] == "shopware-app")
    template = next(v for v in row["interface"]["fragments"] if v["path"].endswith("brands.html.twig"))
    context = template["sample"] | {"brands": [{"name": "Orchid"}, {"name": "Amber"}]}
    page = post(
        "run",
        {
            "demo": "all",
            "interface": True,
            "owner": row["id"],
            "entry": template["entry"],
            "args": {"context": context},
        },
    )
    assert page["status"] == "returned" and all(
        label in json.dumps(page["value"]) for label in ["Unsere Marken", "Orchid", "Amber"]
    )
    print("Rust template projection OK")
    event = row["interface"]["events"][0]
    state = {}
    for expected in [True, False]:
        answer = post(
            "run",
            {
                "demo": "all",
                "interface": True,
                "owner": row["id"],
                "entry": event["entry"],
                "args": {"this": state},
            },
        )
        state = answer["state"]
        assert state[event["class"]] is expected
    print("Storefront event in Rust OK")
    row = post("compile", {"demo": "woo", "mode": "static"})["rows"][0]
    opts = {"demo": "woo", "source": row["source"], "owner": row["id"], "entry": "P0", "args": {"cart": "token"}}
    first = post("run", opts)
    assert first["call"]["symbol"] == "method:get_subtotal"
    fee = post("run", dict(opts, answers=[{"call": first["call"], "result": 44}]))
    assert fee["call"]["symbol"] == "method:add_fee" and fee["call"]["args"][2] == 2.5
    free = post("run", dict(opts, answers=[{"call": first["call"], "result": 45}]))
    assert free == {"status": "returned", "value": None}
    print("WooCommerce HTTP test OK")
    buf = io.BytesIO((ROOT / "examples" / DEMOS["shopware"]).read_bytes())
    with zipfile.ZipFile(buf, "a") as z:
        asset = "src/Resources/public/probe.bin"
        z.writestr(asset, random.Random(42).randbytes(5 << 20))
    data = buf.getvalue()
    with connect(
        "ws://127.0.0.1:8889/api/stream",
        origin="http://127.0.0.1:8889",
        subprotocols=["transcend.v1"],
        proxy=None,
        compression=None,
    ) as ws:
        ws.send(json.dumps({"action": "compile", "files": [{"name": "extension.zip", "size": len(data)}]}))
        for i in range(0, len(data), CHUNK):
            ws.send(data[i : i + CHUNK])
        assert json.loads(ws.recv())["accepted"]

        def read(size):
            buf = bytearray()
            while len(buf) < size:
                buf.extend(ws.recv(timeout=60))
            assert len(buf) == size
            return buf

        header = json.loads(ws.recv(timeout=60))
        assert "metadata" in header, header
        meta = json.loads(read(header["metadata"]))
        archive = read(meta["size"])
        assert hashlib.sha256(archive).hexdigest() == meta["digest"]
        assert meta["result"]["rows"][0]["values"] > 0
        with zipfile.ZipFile(io.BytesIO(archive)) as release:
            content = release.read(next(x for x in release.namelist() if x.endswith("/shopware.zip")))
        with zipfile.ZipFile(io.BytesIO(content)) as restored, zipfile.ZipFile(buf) as source:
            assert restored.read(next(x for x in restored.namelist() if x.endswith("/" + asset))) == source.read(
                asset
            )
        print("WebSocket byte roundtrip OK", len(data), len(archive))


if __name__ == "__main__":
    with subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "lab.server:asgi",
            "--port",
            "8889",
            "--lifespan",
            "off",
            "--ws",
            "websockets",
        ]
    ) as server:
        try:
            check()
        finally:
            server.terminate()
