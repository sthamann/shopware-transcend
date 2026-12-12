"""Build time loopback test. Only built-in public examples, no external API calls."""

import hashlib
import io
import json
import random
import subprocess
import sys
import time
import urllib.request
import zipfile

from websockets.sync.client import connect

from .server import CHUNK, DEMOS, ROOT


def check():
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

    together = post("compile", {"demo": "all", "mode": "static"})
    assert not together["failed"] and together["bundle"] and len(together["rows"]) == 4
    assert {r["platform"] for r in together["rows"]} == {
        "shopware-app",
        "shopware-plugin",
        "woocommerce",
        "magento2",
    }
    print("Combined release OK", together["sha"])
    row = next(r for r in together["rows"] if r["platform"] == "shopware-app")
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
