"""Integration checks. Build the runtime and install zx/analyzer first."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from zx import logic, source
from zx.ucir import link, package

FIX = Path(__file__).resolve().parent / "fixtures"
EX = FIX.parents[1] / "examples/ucir"
WOO = FIX / "woocommerce/wc-smart-fees"
MG = FIX / "magento/Acme_MinimumOrder"
DATE = FIX / "magento/Acme_GiftRule"


class PackageTests(unittest.TestCase):
    def test_authentication_and_source_integrity(self):
        key = b"x" * 32
        data = package.capsule(EX / "Delivery", key=key)
        self.assertEqual(data, package.capsule(EX / "Delivery", key=key))
        for wrong in (None, b"y" * 32):
            with self.assertRaises(ValueError):
                package.unpack(data, wrong)
        members = package.archive(data)
        members[next(k for k in members if k.startswith("blobs/"))] = b"changed"
        with self.assertRaises(ValueError):
            package.unpack(source.zip_bytes(members), key)

    def test_paths(self):
        for path in ["../unsafe", "/root", "x/../y", "x\\y", "x//y"]:
            with self.assertRaises(ValueError):
                package.archive(source.zip_bytes({path: b"bad"}))

    @unittest.skipUnless(logic.analyzer_ready(), "install the PHP parser")
    def test_restore(self):
        for path in [WOO, MG, DATE, FIX / "ZxCartRule", FIX / "SwagCompleteApp", FIX / "SwagExamplePlugin"]:
            blob = package.capsule(path)
            doc, files, extra = package.unpack(blob)
            self.assertEqual(files, package.inputs(path)[1])
            self.assertIn("shopware/extension.leanui.json", extra)
            self.assertIn("veyndo/coverage.json", extra)
            self.assertEqual(doc["coverage"], "partial")

    @unittest.skipUnless(logic.analyzer_ready(), "install the PHP parser")
    def test_an_unrelated_plugin_name_and_changed_condition(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d, "different")
            folder.mkdir()
            main = folder / "test.php"
            src = """<?php
/* Plugin Name: Alternative
 * Requires Plugins: woocommerce
 */
add_action('woocommerce_cart_calculate_fees', 'bonus');
function bonus($c) { if ($c->get_subtotal() <= 37.25) { $c->add_fee('Postage', 1.75, false); } }
"""
            main.write_text(src)
            doc = package.unpack(package.capsule(folder))[0]
            self.assertEqual(doc["behavior"][0]["rule"]["when"], [["net", "le", 3725]])
            self.assertEqual(doc["behavior"][0]["rule"]["emit"]["net"], 175)
            for changed in [
                src.replace("<= 37.25", "> 37.25"),
                src.replace("woocommerce_cart_calculate_fees", "woocommerce_another_action"),
            ]:
                main.write_text(changed)
                self.assertFalse(package.unpack(package.capsule(folder))[0]["behavior"])


@unittest.skipUnless(
    any((link.ROOT / "runtime/target" / p / "transcend").exists() for p in ["debug", "release"]),
    "build runtime/Cargo.toml",
)
class RuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)

    def run_plan(self, dist, cart):
        path = self.path / "plan.json"
        path.write_bytes(dist["plan.json"])
        return json.loads(
            subprocess.check_output([link.binary(), "run", path], input=package.encode(cart).replace(b"\n", b" "))
        )

    def test_direct_and_component(self):
        blobs = [package.capsule(EX / source_name) for source_name in ("Delivery", "Service")]
        dist = link.build(blobs, "demo", "review")
        cart = json.loads((EX / "cart.json").read_bytes())
        cart["checkout"] = {"today": "2026-12-10", "fields": {"delivery_date": "2026-12-14"}}
        out = self.run_plan(dist, cart)
        self.assertEqual(out["order_fields"], {"delivery_date": "2026-12-14"})
        self.assertEqual(out["proposals"][0]["net"], 46)
        self.assertEqual(out["plan"], package.sha(dist["plan.json"]))
        with self.assertRaises(ValueError):
            link.build(blobs * 2, "demo", "review")

    def test_agent_stdio(self):
        dist = link.build([package.capsule(EX / "Delivery")], "demo", "review")
        for p, b in dist.items():
            (self.path / p).write_bytes(b)
        commands = [
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "validate_checkout", "arguments": {"delivery_date": "2001-01-01"}},
            },
        ]
        data = "\n".join(map(json.dumps, commands))
        replies = subprocess.check_output(
            [sys.executable, "-m", "zx.ucir.agent", self.path, EX / "cart.json"],
            text=True,
            input=data,
            cwd=link.ROOT,
        )
        info, result = map(json.loads, replies.splitlines())
        self.assertEqual(info["result"]["tools"][0]["inputSchema"]["required"], ["delivery_date"])
        self.assertTrue(result["result"]["isError"])

    @unittest.skipUnless(logic.analyzer_ready(), "install the PHP parser")
    def test_link_edits_overrides_and_conflict(self):
        blobs = [
            package.capsule(WOO, {"wcsf_threshold": 60}),
            package.capsule(MG),
            package.capsule(FIX / "ZxCartRule"),
            package.capsule(DATE),
        ]
        dist = link.build(blobs, "demo", "review", edits={"ZxCartRule.discount.1": {"bps": 700}})
        report = json.loads(dist["report.json"])
        self.assertEqual(len(report["evidence"]), 5)
        self.assertIn("including other extensions", report["packages"][0]["diagnostics"][0])
        cart = json.loads((EX / "cart.json").read_bytes())
        self.assertEqual(self.run_plan(dist, cart)["errors"], ["fee_overlap"])
        cart["items"][0].update(gross=10000, net=8403)
        self.assertEqual(self.run_plan(dist, cart)["proposals"][0]["bps"], 700)
        cart["items"][0].update(qty=11)
        self.assertTrue(self.run_plan(dist, cart)["errors"])
        files = package.archive(dist["ZxPortable.zip"])
        self.assertEqual(files["ZxPortable/src/Resources/plan.json"], dist["plan.json"])
        self.assertIn(b"acme_delivery_date", dist["order-mail.twig"])
        for path, data in files.items():
            if path.endswith(".php"):
                subprocess.run(["php", "-l"], input=data, check=True, stdout=subprocess.PIPE)
        with self.assertRaises(ValueError):
            link.build(blobs, "demo", "review", edits={"absent": {"net": 500}})
