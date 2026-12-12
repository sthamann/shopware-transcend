"""More expressive linked programs while retaining stable signed source capsules."""

import base64
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zx import logic
from zx.ucir import convert, linkage, module, package, replay


@unittest.skipUnless(
    shutil.which("node") and (Path(logic.ANALYZER) / "node_modules/typescript").exists(), "install UI parser"
)
class ProjectedInterface(unittest.TestCase):
    def setUp(self):
        files = {
            "main.ts": b"""
          export function receipt({items, currency: unit}, limit) {
            const lines=items.filter(x=>x.cost>limit).map((x,i)=>({name:`${i}:${x.label}`,cost:x.cost}));
            const total=lines.reduce((acc,x)=>acc+x.cost,0);
            return {lines,caption:`${unit} ${total}`,ok:lines.every(x=>x.cost>0)};
          }
          class Panel {
            add(delta) {this.total += delta;return this.total;}
          }
          export function choose(items, x) {return [items.some(x=>allowed(x)),x]}
          export function blocked(items) {return items.map(async y=>y.price)}
        """
        }
        syntax = {}
        base = module.compile_module(files, {"id": "Example", "platform": "custom"}, artifacts=syntax)
        before = package.encode(base)
        self.m, self.contract = linkage.project(base, syntax, files)
        self.assertEqual(package.encode(base), before)
        self.ids = {p["symbol"]: k for k, p in self.m["procedures"].items()}

    def test_collection_pipeline(self):
        args = {
            "@arg0": {
                "items": [{"label": "A", "cost": 1}, {"label": "B", "cost": 6}, {"label": "C", "cost": 7}],
                "currency": "EUR",
            },
            "limit": 2,
        }
        result = replay.invoke(self.m, self.ids["receipt"], args, [])
        self.assertEqual(
            result,
            {
                "status": "returned",
                "value": {
                    "lines": [{"name": "0:B", "cost": 6}, {"name": "1:C", "cost": 7}],
                    "caption": "EUR 13",
                    "ok": True,
                },
            },
        )
        self.assertEqual(self.m["procedures"][self.ids["blocked"]]["mode"], "host")

    def test_receiver_fields_and_state(self):
        entry = self.ids["Panel::add"]
        self.assertEqual(self.contract["methods"][entry]["receiverFields"], ["total"])
        self.assertEqual(
            replay.invoke(self.m, entry, {"this": {"total": 3}, "delta": 4}, []),
            {"status": "returned", "value": 7, "state": {"total": 7}},
        )

    def test_short_circuit_import(self):
        entry = self.ids["choose"]
        args = {"items": [10, 20, 30], "x": "outside"}
        first = replay.invoke(self.m, entry, args, [])
        self.assertEqual(first["call"], {"seq": 0, "symbol": "js:function:allowed", "args": [10]})
        reply = replay.invoke(self.m, entry, args, [{"call": first["call"], "result": True}])
        self.assertEqual(reply["value"], [True, "outside"])


@unittest.skipUnless(logic.analyzer_ready(), "install PHP parser")
class DeclarationDiagnostics(unittest.TestCase):
    def test_static_analysis_files_preserve_parser_diagnostics(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "Original"
            (root / "phpstan-stubs").mkdir(parents=True)
            (root / "plugin.php").write_text("<?php /* Plugin Name: Cart */\nfunction load_me(){return 1;}")
            for name in ("phpstan-stubs/cli.php", "bad.php"):
                (root / name).write_text("<?php function broken( {")
            out = Path(d) / "out"
            index = convert.convert([root], out)
            row = index["extensions"][0]
            m = json.loads((out / "extensions" / row["id"] / "module.json").read_bytes())
            self.assertEqual(len(m["parseErrors"]), 2)
            self.assertEqual(row["declarationDiagnostics"][0]["file"], "phpstan-stubs/cli.php")
            self.assertEqual([x["file"] for x in row["parseErrors"]], ["bad.php"])

    def test_callable_reference_does_not_invoke_a_service(self):
        src = b"<?php class Checkout { function calls($gateway) { $send=$gateway->send(...); return $gateway->ready(); } }"
        result = subprocess.run(
            [logic.php_binary(), str(Path(logic.ANALYZER) / "portable.php")],
            input=json.dumps({"Gateway.php": base64.b64encode(src).decode()}).encode(),
            capture_output=True,
            check=True,
        )
        self.assertNotIn(b"Warning", result.stderr)
        self.assertEqual([x["name"] for x in json.loads(result.stdout)["methods"][0]["calls"]], ["ready"])
        files = {"Gateway.php": src}
        syntax = {}
        base = module.compile_module(files, {"id": "Gateway", "platform": "custom"}, artifacts=syntax)
        m, contract = linkage.project(base, syntax, files)
        self.assertEqual([x["symbol"] for x in contract["sites"]], ["method:ready"])
        self.assertEqual(m["procedures"]["P0"]["mode"], "host")

    def test_batch_versions_rebuild_across_clock_changes(self):
        src = Path(__file__).parent / "fixtures" / "ZxCartRule"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            url = "https://lab.invalid"
            with patch("zx.host.build_stamp", return_value=351) as clock:
                first = convert.convert([src], root / "one", host_base=url)
                clock.assert_called_once_with()
            self.assertEqual(first["hostStamp"], 351)
            self.assertIn("hosted", first["extensions"][0])
            capsule = root / "one" / "extensions" / "ZxCartRule" / "extension.ucir"
            with patch("zx.host.build_stamp", return_value=355) as clock:
                second = convert.convert([capsule], root / "two", host_base=url, host_stamp=first["hostStamp"])
                clock.assert_not_called()
            self.assertEqual(first, second)
            with self.assertRaisesRegex(ValueError, "host-stamp"):
                convert.convert([src], root / "bad", host_base=url, host_stamp=-5)
