"""Whole-package integration and VM protocol tests. Only execute trusted test sources."""

import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from zx import logic, source
from zx.ucir import convert, discovery, link, package, verify_release
from zx.ucir.openai_api import validate
from zx.ucir.package import encode, sha

FIX = Path(__file__).parent / "fixtures"
PHP = """<?php
namespace AnyVendor;
final class Export {
    public function transform(array $documents, string $unit): array {
        $rows = [];
        foreach ($documents as $doc) {
            if ($doc['published'] && $doc['units'] > 0) {
                $rows[]=['value'=>$doc['units'] * 7,'caption'=>$doc['name'] . $unit];
            }
        }
        return $rows;
    }
    public function send($service, $value) {
        return $service->deliver($value);
    }
    public function dynamic($object, $method) {
        return $object->$method();
    }
    private function hidden() { return 'never exported'; }
}
"""


@unittest.skipUnless(logic.analyzer_ready(), "install PHP parser")
class ModuleConversion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "release"
        self.src = self.root / "Vendor"
        shutil.copytree(FIX / "SwagExamplePlugin", self.src)
        (self.src / "src/Export.php").write_text(PHP)

    def convert(self):
        index = convert.convert([self.src], self.out)
        self.assertFalse(index["failed"])
        self.report = index["extensions"][0]
        self.base = self.out / "extensions" / self.report["id"]
        self.module = json.loads((self.base / "module.json").read_bytes())
        self.keys = {
            v["symbol"].split("::")[-1]: k
            for k, v in self.module["procedures"].items()
            if "AnyVendor" in v["symbol"]
        }

    def run_vm(self, method, args, answers=None):
        data = {"entry": self.keys[method], "args": args, "answers": answers or []}
        return json.loads(
            subprocess.check_output(
                [link.binary(), "invoke", self.base / "module.json"], input=json.dumps(data).encode()
            )
        )

    def test_collection_roundtrip_and_conversion(self):
        index = convert.convert([FIX], self.out, host_base="https://lab.invalid")
        self.assertFalse(index["failed"])
        rows = index["extensions"]
        self.assertGreaterEqual(len(rows), 10)
        self.assertEqual(
            {r["platform"] for r in rows}, {"shopware-app", "shopware-plugin", "magento2", "woocommerce"}
        )
        self.assertTrue((self.out / "ZxBus.zip").exists())
        self.assertTrue((self.out / "rust/plan.json").exists())
        for r in rows:
            unit = self.out / "extensions" / r["id"]
            self.assertTrue((unit / "shopware.zip").exists())
            if r["target"] != "app":
                self.assertTrue((unit / "hosted/app.zip").exists())
                self.assertTrue((unit / "hosted/host.zip").exists())
            _, files, extra = package.unpack((unit / "extension.ucir").read_bytes())
            module = json.loads(extra["module.json"])
            self.assertEqual(r["files"], len(files))
            self.assertEqual(sum(r["areas"].values()), len(files))
            self.assertFalse(module["parseErrors"])
            self.assertEqual(
                {n["path"]: n["sha256"] for n in module["files"].values()}, {k: sha(v) for k, v in files.items()}
            )
            if r["id"] == "SwagCompleteApp":
                for role in [
                    "administration",
                    "storage",
                    "assets",
                    "storefront",
                    "translations",
                    "workflow",
                    "api",
                ]:
                    self.assertIn(role, module["areas"])
                self.assertTrue(any("tree" in n for n in module["files"].values()))
        self.assertFalse(next(r for r in rows if r["id"] == "SwagCompleteApp")["schemas"]["errors"])

    def test_real_vm_and_import_binding(self):
        self.convert()
        args = {
            "documents": [
                {"units": 5, "name": "Alpha", "published": True},
                {"units": 8, "name": "Other", "published": False},
            ],
            "unit": " pcs",
        }
        self.assertEqual(
            self.run_vm("transform", args),
            {"status": "returned", "value": [{"value": 35, "caption": "Alpha pcs"}]},
        )
        foreign = {"service": "delivery", "value": 35}
        first = self.run_vm("send", foreign)
        self.assertEqual(first["status"], "import")
        answer = {"call": first["call"], "result": "ok"}
        self.assertEqual(self.run_vm("send", foreign, [answer])["value"], "ok")
        answer["call"]["args"] = []
        self.assertEqual(self.run_vm("send", foreign, [answer])["status"], "rejected")
        self.assertEqual(self.run_vm("dynamic", {})["status"], "requires_host")
        self.assertEqual(self.run_vm("hidden", {})["status"], "rejected")
        node = self.module["files"][self.module["procedures"][self.keys["dynamic"]]["file"]]
        self.assertIn(b"Expr_MethodCall", gzip.decompress((self.base / node["syntax"]).read_bytes()))

    def test_cross_language_handoff(self):
        self.convert()
        lib = link.binary().parent / ("libtranscend.dylib" if sys.platform == "darwin" else "libtranscend.so")
        if not lib.exists() or "FFI" not in subprocess.check_output(["php", "-m"], text=True).splitlines():
            self.skipTest("build shared library and install PHP FFI")
        products = package.archive((self.base / "virtualized.zip").read_bytes())
        convert.output(self.root / "unpacked", products)
        entry = self.root / "unpacked" / self.report["installRoot"] / "src/Export.php"
        prog = r"""
        require $argv[1];
        $o=new AnyVendor\Export;
        $cfg=json_decode(file_get_contents($argv[2]),true)['virtualized'];
        $docs=[['name'=>'Blue','units'=>42,'published'=>true]];
        putenv('ZX_UCIR_MODULES');
        $a=$o->transform($docs,' units');
        putenv('ZX_UCIR_MODULES='.$cfg['pin']);
        $b=$o->transform($docs,' units');
        $c=$cfg['class'];
        echo json_encode([$a===$b,$c::$returned,$b]);
        """
        raw = subprocess.check_output(
            ["php", "-d", "ffi.enable=true", "-r", prog, entry, self.base / "report.json"],
            env=dict(os.environ, ZX_UCIR_LIB=str(lib)),
        )
        self.assertEqual(json.loads(raw), [True, 1, [{"value": 294, "caption": "Blue units"}]])

    def test_signed_rebuild_and_tamper(self):
        key = b"x" * 32
        folder = FIX / "SwagCompleteApp"
        src = self.root / "input.zip"
        src.write_bytes(source.zip_bytes(package.inputs(folder)[1], "wrapper"))
        index = convert.convert([src], self.out, key=key)
        self.assertFalse(index["failed"])
        unit = self.out / "extensions/SwagCompleteApp"
        stats = verify_release.verify(self.out, sha(encode(index)), key)
        self.assertEqual(stats["extensions"], 1)
        output = self.root / "rebuild"
        second = convert.convert([unit / "extension.ucir"], output, key=key)
        self.assertEqual(index, second)
        (unit / "module.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            verify_release.verify(self.out, key=key)

    def test_unknown_platform_and_duplicate(self):
        src = self.root / "unknown"
        src.mkdir()
        (src / "other.py").write_text("raise Exception('do not run')")
        index = convert.convert([src, self.src, self.src], self.out)
        self.assertEqual(len(index["failed"]), 1)
        self.assertIn("unresolved", [x["target"] for x in index["extensions"]])
        self.assertFalse((self.out / "extensions/unknown/shopware.zip").exists())
        self.assertTrue((self.out / "extensions/unknown/extension.ucir").exists())

    def test_discovery_checks_evidence(self):
        self.convert()
        module = self.module

        class Agent:
            model = "offline"
            calls = 0
            limit = 3

            def ask(self, query, **kw):
                self.calls += 1
                self.input = json.dumps(query)
                k = next(iter(query["catalogue"]))
                feature = {
                    "name": "Publishing",
                    "area": "logic",
                    "description": "Prepare an export",
                    "requires": [],
                    "evidence": ["F999999" if self.calls == 2 else k],
                }
                result = (
                    {"action": "inspect", "inspect": [k], "features": []}
                    if self.calls == 1
                    else {"action": "map", "inspect": [], "features": [feature]}
                )
                validate(result, kw["schema"])
                return result

        agent = Agent()
        report = discovery.discover(module, agent)
        self.assertEqual([x["action"] for x in report["steps"]], ["inspect", "rejected", "map"])
        self.assertEqual(len(report["features"]), 1)
        self.assertNotIn("never exported", agent.input)
        self.assertNotIn("<?php", agent.input)
