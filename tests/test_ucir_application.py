"""Run the same multi-extension transactions as the CLI using real Rust dispatch."""

import json
import tempfile
import unittest
from pathlib import Path

from zx.ucir import application, convert, explore, verify_release

ROOT = Path(__file__).resolve().parents[1]
DEMO = [
    ROOT / "examples/SwagExamplePlugin.roundtrip.zip",
    ROOT / "examples/SwagCompleteApp.roundtrip.zip",
    ROOT / "tests/fixtures/magento/Acme_GiftRule",
    ROOT / "examples/ucir/guarded-fee",
]


class Application(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.build = Path(tmp.name) / "build"
        cls.release = convert.convert(DEMO, cls.build)

    def setUp(self):
        self.tx = json.loads((ROOT / "examples/ucir/transaction.json").read_bytes())

    def dispatch(self, **fields):
        return application.dispatch(self.build / "application.json", self.tx | fields)

    def test_from_four_packages_to_nested_service(self):
        result = self.dispatch()
        self.assertEqual(result["status"], "committed")
        self.assertEqual([e["kind"] for e in result["effects"]], ["cart.fee", "record.set", "config.set"])
        self.assertEqual(result["effects"][0]["data"]["cents"], 250)
        self.assertEqual(result["effects"][1]["data"]["value"], "2026-12-19")
        self.assertEqual(result["effects"][2]["data"]["value"], self.tx["now"])
        self.assertIs(result["state"]["SwagCompleteApp"]["Surface"]["is-followed"], True)
        self.assertEqual(len(result["trace"]), 5)
        self.assertEqual(result["trace"][-1]["depth"], 1)
        self.assertEqual(len({t["owner"] for t in result["trace"]}), 4)
        second = self.dispatch(state=result["state"], steps=self.tx["steps"][:1], answers=[])
        self.assertIs(second["state"]["SwagCompleteApp"]["Surface"]["is-followed"], False)
        self.assertEqual(self.dispatch(), result)

    def test_abort_discards_ui_and_fee_and_host_writes(self):
        self.tx["steps"][2]["payload"]["quote"]["acme_delivery_date"] = "2026-12-01"
        bad_date = self.dispatch(answers=[])
        self.assertEqual(bad_date["status"], "raised")
        self.tx["steps"][2]["payload"]["quote"]["acme_delivery_date"] = "2026-12-19"
        self.tx["answers"][1] = {
            "call": self.tx["answers"][1]["call"],
            "error": {"type": "RuntimeException", "message": "offline"},
        }
        failed = self.dispatch()
        self.assertEqual(failed["status"], "raised")
        self.assertEqual(failed["error"]["message"], "offline")
        for reply in [failed, bad_date]:
            self.assertNotIn("state", reply)
            self.assertNotIn("effects", reply)

    def test_host_calls_are_matched_in_sequence(self):
        for i, answer in enumerate(self.tx["answers"]):
            result = self.dispatch(answers=self.tx["answers"][:i])
            self.assertEqual(result["status"], "import")
            self.assertEqual(result["call"], answer["call"])
            self.assertNotIn("effects", result)
        self.assertEqual(self.dispatch(tenant="unrelated")["status"], "rejected")
        self.assertEqual(self.dispatch(active=["guarded-fee"])["status"], "rejected")
        self.tx["answers"][1]["call"]["args"][3]["timeout"] = 9
        self.assertEqual(self.dispatch()["status"], "rejected")

    def test_application_pins_and_artifacts(self):
        self.assertEqual(verify_release.verify(self.build)["extensions"], 4)
        p = self.build / "catalog.json"
        saved = p.read_bytes()
        try:
            p.write_bytes(saved + b" ")
            with self.assertRaisesRegex(ValueError, "release files changed"):
                verify_release.verify(self.build)
        finally:
            p.write_bytes(saved)

    def test_cross_language_filters_and_piped_methods(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            a, b, out = root / "ExampleOne", root / "ExampleTwo", root / "out"
            a.mkdir()
            b.mkdir()
            (a / "a.php").write_text("<?php function add($price){return $price+1;}")
            (b / "b.js").write_text("export function double(price) {return price * 2;}")
            common = {"inputs": [""], "event": "pricing", "filter": True}
            bindings = [
                dict(common, owner=b.name, name="double"),
                dict(common, owner=a.name, name="add", priority=90),
            ]
            convert.convert([a, b], out, routes=bindings, tenant="example")
            request = {"tenant": "example", "steps": [{"event": "pricing", "payload": 5}]}
            path = out / "application.json"
            self.assertEqual(application.dispatch(path, request)["values"][0]["output"], 12)
            self.assertEqual(application.dispatch(path, dict(request, active=[b.name]))["values"][0]["output"], 10)
            request["steps"] = [
                {"owner": a.name, "entry": "P0", "args": {"price": 9}},
                {"owner": b.name, "entry": "P0", "pipe": "price"},
            ]
            self.assertEqual(application.dispatch(path, request)["values"], [10, 20])
            bindings[0]["name"] = "missing"
            with self.assertRaisesRegex(ValueError, "unique public"):
                convert.convert([a, b], root / "invalid", routes=bindings)

    def test_openai_planner_can_repair_but_cannot_supply_a_program(self):
        class Model:
            model = "mock"
            limit = 3
            calls = 0

            def ask(self, request, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return {"action": "propose", "steps": [{"target": "unknown", "inputs": "{}"}]}
                self.last = request["previous"]
                key = next(k for k, v in request["targets"].items() if v.get("event") == "cart.fees")
                return {
                    "action": "propose",
                    "steps": [{"target": key, "inputs": json.dumps({"cart": {"subtotal": 30}})}],
                }

        client = Model()
        result = explore.plan(self.build, client)
        self.assertEqual(client.last, {"targets": ["?"], "status": "invalid"})
        self.assertEqual(result["calls"], 2)
        self.assertEqual(result["attempts"][-1]["status"], "committed")
        self.assertEqual(
            application.dispatch(self.build / "application.json", result["transaction"])["effects"][0]["data"][
                "cents"
            ],
            250,
        )
        self.assertEqual(result["pin"], self.release["application"]["pin"])

    def test_explicit_provider_replaces_suspended_call_and_can_be_rebuilt(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            a, b, out = root / "RateCaller", root / "RateMath", root / "out"
            a.mkdir()
            b.mkdir()
            (a / "a.php").write_text("<?php function quote($subtotal){return merchant_rate($subtotal)+1;}")
            (b / "b.js").write_text("export function rate(amount) {return amount * 2;}")
            route = {"event": "price", "owner": a.name, "name": "quote", "inputs": ["/subtotal"]}
            provider = {
                "owner": a.name,
                "import": "function:merchant_rate",
                "provider": b.name,
                "name": "rate",
                "inputs": ["/0"],
            }
            tx = {"tenant": "demo", "steps": [{"event": "price", "payload": {"subtotal": 7}}]}
            convert.convert([a, b], root / "open", routes=[route])
            pending = application.dispatch(root / "open/application.json", tx)
            self.assertEqual(pending["call"]["symbol"], provider["import"])
            build = convert.convert([a, b], out, routes=[route, provider])
            self.assertEqual(build["application"]["providers"], 1)
            self.assertEqual(verify_release.verify(out)["extensions"], 2)
            result = application.dispatch(out / "application.json", tx)
            self.assertEqual(result["values"][0]["results"], [15])
            self.assertEqual([x["owner"] for x in result["trace"]], [a.name, b.name])
            self.assertEqual(
                application.dispatch(out / "application.json", dict(tx, active=[a.name]))["status"], "rejected"
            )
            with self.assertRaisesRegex(ValueError, "ambiguous service"):
                convert.convert([a, b], root / "bad", routes=[provider, provider])
            with self.assertRaisesRegex(ValueError, "unresolved import"):
                convert.convert([a, b], root / "missing", routes=[provider | {"import": "invented"}])
