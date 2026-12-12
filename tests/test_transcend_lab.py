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

    @unittest.skipUnless(logic.analyzer_ready(), "install PHP parser")
    def test_interactive_woocommerce_replay(self):
        row = server.demo("static", "woo")["rows"][0]
        self.assertTrue(row["methods"][0]["runnable"])
        opts = {
            "demo": "woo",
            "source": row["source"],
            "owner": row["id"],
            "entry": "P0",
            "args": {"cart": "token"},
            "answers": [],
        }

        def step():
            code, reply, _ = request("/api/run", opts)
            self.assertEqual(code, 200)
            return reply

        first = step()
        self.assertEqual(first["call"], {"seq": 0, "symbol": "method:get_subtotal", "args": ["token"]})
        opts["answers"].append({"call": first["call"], "result": 44})
        second = step()
        self.assertEqual(
            second["call"], {"seq": 1, "symbol": "method:add_fee", "args": ["token", "Handling", 2.5, True]}
        )
        opts["answers"].append({"call": second["call"], "result": None})
        self.assertEqual(step(), {"status": "returned", "value": None})
        opts["answers"][0]["result"] = 45
        self.assertEqual(step()["status"], "rejected")
        opts["answers"].pop()
        self.assertEqual(step(), {"status": "returned", "value": None})
        opts["source"] = "stale"
        self.assertEqual(request("/api/run", opts)[0], 400)

    def test_binary_transfer_limits(self):
        import asyncio
        import os

        data = os.urandom(3 * 1024 * 1024 + 15)
        frames = [{"text": json.dumps({"action": "compile", "files": [{"name": "test.zip", "size": len(data)}]})}]
        frames.extend({"bytes": data[i : i + server.CHUNK]} for i in range(0, len(data), server.CHUNK))

        async def receive():
            return frames.pop(0)

        self.assertEqual(asyncio.run(server.receive_files(receive))["files"][0]["data"], data)
        frames.append(
            {
                "text": json.dumps(
                    {"action": "compile", "files": [{"name": "test.zip", "size": server.MAX_UPLOAD + 1}]}
                )
            }
        )
        with self.assertRaises(server.UserError):
            asyncio.run(server.receive_files(receive))
        frames.extend(
            [
                {"text": json.dumps({"action": "run", "files": [{"name": "test.zip", "size": 10}]})},
                {"bytes": b"short"},
            ]
        )
        with self.assertRaises(server.UserError):
            asyncio.run(server.receive_files(receive))

    def test_socket_requires_same_origin(self):
        import asyncio

        sent = []

        async def send(frame):
            sent.append(frame)

        scope = {
            "path": "/api/stream",
            "headers": [(b"host", b"lab.example"), (b"origin", b"https://other.example")],
            "subprotocols": ["transcend.v1"],
        }
        asyncio.run(server.stream(scope, None, send))
        self.assertEqual(sent, [{"type": "websocket.close", "code": 1008}])

    def test_learn_blind_test(self):
        from test_ucir_languages import Proposal

        row = server.demo("static", "woo")["rows"][0]
        opts = {
            "demo": "woo",
            "owner": row["id"],
            "source": row["source"],
            "probe": {"customerName": 15},
            "cases": [
                {"args": {"customerName": i}, "expected": i * 2, "holdout": i > 100} for i in [3, 20, 8713, 500]
            ],
        }
        with patch.object(server, "KEY", "test"), patch.object(server, "Responses", return_value=Proposal()):
            code, reply, _ = request("/api/learn", opts)
            self.assertEqual(code, 200)
            self.assertEqual(reply["probe"], {"status": "returned", "value": 30})
            self.assertEqual(reply["calls"], 2)
        opts["cases"][-1]["expected"] = 5
        with patch.object(server, "KEY", "test"), patch.object(server, "Responses", return_value=Proposal()):
            code, reply, _ = request("/api/learn", opts)
            self.assertEqual(code, 200)
            self.assertEqual(reply["report"]["entries"]["behavior"]["status"], "holdout_mismatch")
            self.assertNotIn("module", reply)

    def test_mixed_release(self):
        code, sample, _ = request("/api/example", QUERY_STRING="demo=all")
        self.assertEqual(code, 200)
        self.assertNotIn("archive", sample)
        self.assertEqual(len(sample["rows"]), 4)
        self.assertEqual(
            {r["platform"] for r in sample["rows"]}, {"shopware-app", "shopware-plugin", "magento2", "woocommerce"}
        )
        self.assertTrue(sample["bundle"])
        self.assertIsNone(sample["ai"])
        self.assertFalse(sample["failed"])
        self.assertTrue(all(not r["errors"] for r in sample["rows"]))

    def test_interface_fields_and_class_transitions(self):
        sample = server.demo("static", "app")["rows"][0]
        view = sample["interface"]
        credential = next(f for f in view["fields"] if f["key"] == "apiKey")
        self.assertTrue(credential["restricted"])
        self.assertIsNone(credential["default"])
        self.assertTrue(any(f["key"] == "sandbox" for f in view["fields"]))
        self.assertTrue(any(s["kind"] == "entity" for s in view["screens"]))
        event = view["events"][0]
        self.assertEqual(event["class"], "is-followed")
        opts = {
            "demo": "app",
            "interface": True,
            "entry": event["entry"],
            "owner": sample["id"],
            "args": {"this": {}},
        }
        for value in (True, False, True):
            code, reply, _ = request("/api/run", opts)
            self.assertEqual((code, reply["value"]), (200, value))
            self.assertEqual(reply["state"], {"is-followed": value})
            opts["args"]["this"] = reply["state"]
        for src, key in [("magento/Acme_MinimumOrder", "amount"), ("woocommerce/wc-smart-fees", "wcsf_threshold")]:
            code, reply, _ = request("/api/compile", {"files": [fixture(src)]})
            self.assertEqual(code, 200)
            self.assertTrue(any(f["key"] == key for f in reply["rows"][0]["interface"]["fields"]))

    def test_verify_session(self):
        sample = server.demo("static", "shopware")["rows"][0]
        method = next(m for m in sample["methods"] if m["name"].endswith("PriceDecorator::__construct"))
        opts = {
            "demo": "shopware",
            "entry": method["id"],
            "owner": sample["id"],
            "args": {"this": {}, "inner": "service"},
        }
        reply = request("/api/run", opts)[1]
        self.assertEqual(reply["state"], {"inner": "service"})
        step = {"entry": method["id"], "args": opts["args"], "answers": [], "reply": reply}
        opts["session"] = {
            "schema": "transcend.session/1",
            "owner": opts["owner"],
            "source": sample["source"],
            "steps": [step],
        }
        self.assertEqual(request("/api/run", opts)[1], {"verified": True})
        step["reply"]["state"] = {}
        self.assertEqual(request("/api/run", opts)[0], 400)

    def test_erp_sessions_preserve_state_and_stop_on_service_failure(self):
        for name, expected in (("success", "returned"), ("failure", "raised")):
            path = FIX.parents[1] / "examples" / "ucir" / f"erp-{name}.json"
            session = json.loads(path.read_bytes())
            opts = {"demo": "shopware", "owner": session["owner"], "session": session}
            self.assertEqual(request("/api/run", opts)[1], {"verified": True})
            ctor, push = session["steps"]
            self.assertEqual(push["args"]["this"], ctor["reply"]["state"])
            self.assertEqual(push["reply"]["status"], expected)
            self.assertEqual(len(push["answers"]), 4 if name == "success" else 2)
            push["answers"][1]["call"]["args"][3]["timeout"] = 9
            self.assertEqual(request("/api/run", opts)[0], 400)

    def test_application_pinned_dispatch_and_planner(self):
        sample = server.demo("static", "all")
        tx = json.loads((FIX.parents[1] / "examples/ucir/transaction.json").read_bytes())
        opts = {"demo": "all", "pin": sample["application"]["pin"], "transaction": tx}
        status, reply, _ = request("/api/dispatch", opts)
        self.assertEqual((status, reply["status"]), (200, "committed"))
        self.assertEqual(reply["effects"][0]["data"]["cents"], 250)
        tx["answers"][1] = {
            "call": tx["answers"][1]["call"],
            "error": {"type": "RuntimeException", "message": "offline"},
        }
        failed = request("/api/dispatch", opts)[1]
        self.assertEqual(failed["status"], "raised")
        self.assertFalse(failed.get("effects") or failed.get("state"))
        self.assertEqual(request("/api/dispatch", dict(opts, pin="a" * 64))[0], 400)
        with patch.object(server, "KEY", ""):
            self.assertEqual(request("/api/explore", opts)[0], 400)
        with (
            patch.object(server, "KEY", "mock-credential"),
            patch.object(server.explore, "plan", return_value={"calls": 1}) as mock,
        ):
            self.assertEqual(request("/api/explore", opts)[1], {"calls": 1})
            mock.assert_called_once()

    def test_import_provider_over_http(self):
        from lab.smoke import provider_test

        def post(path, payload):
            code, result, _ = request("/api/" + path, payload)
            self.assertEqual(code, 200, result.get("error"))
            return result

        provider_test(post)

    def test_fragment_and_recorded_service(self):
        sample = server.demo("static", "all")
        app = next(r for r in sample["rows"] if r["platform"] == "shopware-app")
        t = next(t for t in app["interface"]["fragments"] if t["path"].endswith("brands.html.twig"))
        data = t["sample"] | {"brands": [{"name": "Orchid"}, {"name": "Amber"}]}
        result = request(
            "/api/run",
            {"demo": "all", "interface": True, "entry": t["entry"], "owner": app["id"], "args": {"context": data}},
        )[1]
        self.assertIn("Unsere Marken", json.dumps(result))
        self.assertIn("Amber", json.dumps(result))
        with patch.object(server, "KEY", ""):
            self.assertEqual(
                request("/api/specialize", {"demo": "all", "pin": sample["application"]["pin"]})[0], 400
            )
        with (
            patch.object(server, "KEY", "mock-credential"),
            patch.object(
                server.specialize, "specialize", return_value=({"calls": 1}, {"application.json": b"{}"})
            ),
        ):
            status, reply, _ = request(
                "/api/specialize", {"demo": "all", "pin": sample["application"]["pin"], "recordings": {}}
            )
            self.assertEqual(status, 200)
            self.assertEqual(package.archive(base64.b64decode(reply["archive"]))["application.json"], b"{}")
