"""HTTP contract tests. No provider requests or listening socket required."""

import base64
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import server
from zx import logic, source
from zx.ucir import package

FIX = Path(__file__).parent / "fixtures"


def request(path, data=None, **extra):
    raw = json.dumps(data).encode()
    env = {
        "PATH_INFO": path,
        "REQUEST_METHOD": "GET" if data is None else "POST",
        "CONTENT_TYPE": "application/json",
        "CONTENT_LENGTH": str(len(raw)),
        "HTTP_X_TRANSCEND": "1",
        "HTTP_HOST": "lab.example",
        "HTTP_ORIGIN": "https://lab.example",
        "wsgi.input": io.BytesIO(raw),
        **extra,
    }
    meta = {}
    body = b"".join(server.app(env, lambda status, headers: meta.update(status=status, headers=dict(headers))))
    if meta["headers"]["Content-Type"].startswith("application/json"):
        body = json.loads(body)
    return int(meta["status"][:3]), body, meta["headers"]


def fixture(subdir):
    path = FIX / subdir
    zipdata = source.zip_bytes(package.inputs(path)[1], path.name)
    return {"name": path.name + ".zip", "data": base64.b64encode(zipdata).decode()}


class TestLab(unittest.TestCase):
    def test_request_boundary(self):
        for opts in (
            {"HTTP_X_TRANSCEND": ""},
            {"HTTP_ORIGIN": "https://other.example"},
            {"CONTENT_LENGTH": "4500000"},
        ):
            self.assertEqual(request("/api/compile", {"demo": "app"}, **opts)[0], 400)
        for name in (".env", "config/key.pem", "../outside"):
            data = source.zip_bytes({name: b"not-a-secret"})
            code, _, _ = request(
                "/api/compile", {"files": [{"name": "bad.zip", "data": base64.b64encode(data).decode()}]}
            )
            self.assertIn(code, (400, 422))
        for path in (
            "/server.py",
            "/.env",
            "/Dockerfile.vercel",
            "/../README.md",
            "/api/sample-check",
            "/api/translation-check",
        ):
            self.assertNotEqual(request(path)[0], 200)

    def test_ui_and_status(self):
        with patch.object(server, "KEY", "fake-credential-1234"):
            for path in [*server.STATIC_TYPES, "/api/status"]:
                code, body, headers = request(path)
                self.assertEqual(code, 200)
                self.assertIn("no-store", headers["Cache-Control"])
                self.assertNotIn(server.KEY, str(body))
            self.assertTrue(request("/api/status")[1]["openai"])

    @unittest.skipUnless(logic.analyzer_ready(), "install PHP parser")
    def test_demo_to_rust(self):
        code, data, _ = request("/api/compile", {"demo": "shopware", "mode": "static"})
        self.assertEqual(code, 200)
        row = data["rows"][0]
        self.assertIsNone(data["ai"])
        entry = next(m["id"] for m in row["methods"] if m["name"].endswith("::getDefaultInterval"))
        code, answer, _ = request("/api/run", {"demo": "shopware", "owner": row["id"], "entry": entry, "args": {}})
        self.assertEqual((code, answer), (200, {"status": "returned", "value": 3600}))
        self.assertEqual(
            request("/api/run", {"demo": "shopware", "owner": "../", "entry": entry, "args": {}})[0], 400
        )

    @unittest.skipUnless(logic.analyzer_ready(), "install PHP parser")
    def test_two_platforms_one_release(self):
        inputs = [fixture("magento/Acme_MinimumOrder"), fixture("woocommerce/wc-smart-fees")]
        code, data, _ = request("/api/compile", {"files": inputs})
        self.assertEqual(code, 200)
        self.assertFalse(data["failed"])
        result = package.archive(base64.b64decode(data["archive"]))
        self.assertEqual(package.sha(result["release.json"]), data["sha"])
        self.assertIn("bundle/virtualized.zip", result)
        self.assertIn("rust/plan.json", result)
        rules = json.loads(result["rust/plan.json"])["rules"]
        self.assertEqual(data["rules"], rules)
        cart = {"items": [{"id": "sku", "net": 3000, "gross": 3570, "qty": 1, "topseller": False}]}
        code, answer, _ = request("/api/simulate", {"cart": cart, "rules": rules})
        self.assertEqual(code, 200)
        self.assertIn("effects", answer)
        rules[0]["emit"]["op"] = "wasm_fee"
        self.assertEqual(request("/api/simulate", {"cart": cart, "rules": rules})[0], 400)
        self.assertEqual({r["platform"] for r in data["rows"]}, {"magento2", "woocommerce"})
