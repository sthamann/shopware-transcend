"""Execute only trusted test extensions. No live shop, network, or API key required."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from zx import logic
from zx.ucir import convert, link, package, virtualize
from zx.ucir.module import compile_module

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests/fixtures"
SOURCE = rb"""<?php
final class Processor {
    public array $writes = [];
    public function handle(object $service, int $count, bool $fail): int {
        $limit = $count * 2;
        while ($count > 0) {
            $this->record($service, $count);
            $count--;
        }
        if ($fail) throw new RuntimeException('aborted');
        elseif ($limit === 0) return 7;
        try {
            $service->ack++;
        } finally {
            $service->done++;
        }
        return $limit + 1; // trailing comment
    }
    private function record($service, $value): void {
        $service->touched++;
        $this->writes[] = $value;
    }
    public function stream() { yield 1; yield 2; }
}
"""
SAMPLE = r"""
require $argv[1];
$p = new Processor;
$s = (object)['touched'=>0,'done'=>0,'ack'=>0];
$a = $p->handle($s, 2, false);
$b = $p->handle($s, 0, false);
try { $p->handle($s, 1, true); } catch (RuntimeException $e) { $message = $e->getMessage(); }
echo json_encode([$a,$b,$message,$s,$p->writes,iterator_to_array($p->stream())]);
"""
COUNTERS = r"""<?php
register_shutdown_function(static function() {
    $out=[];
    foreach(json_decode(getenv('TEST_CLASSES'),true) as $key=>$class) {
        if (class_exists($class,false)) $out[$key]=[$class::$started,$class::$closed,$class::$steps,$class::$returned];
    }
    file_put_contents(getenv('TEST_OUT'),json_encode($out));
});
"""


@unittest.skipUnless(logic.analyzer_ready(), "install PHP parser")
class ControlFlow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lib = link.binary().parent / ("libtranscend.dylib" if sys.platform == "darwin" else "libtranscend.so")
        if not self.lib.exists() or "FFI" not in subprocess.check_output(["php", "-m"], text=True).splitlines():
            self.skipTest("build shared library and install PHP FFI")
        self.pre = self.root / "counters.php"
        self.pre.write_text(COUNTERS)

    def invoke(self, programs, script, *args, active=True, ffi=True, data=""):
        stats = self.root / "stats.json"
        env = dict(
            os.environ,
            ZX_UCIR_LIB=str(self.lib),
            ZX_UCIR_FLOWS="1",
            ZX_UCIR_MODULES=",".join(v["pin"] for v in programs.values()) if active else "",
            TEST_CLASSES=json.dumps({k: v["class"] for k, v in programs.items()}),
            TEST_OUT=str(stats),
        )
        output = subprocess.check_output(
            ["php", "-d", f"ffi.enable={int(ffi)}", "-d", f"auto_prepend_file={self.pre}", script, *args],
            text=True,
            input=data,
            env=env,
        )
        return output, json.loads(stats.read_text())

    def test_nested_callbacks_no_replay_and_original_fallback(self):
        files = {"src/Test.php": SOURCE}
        module = compile_module(files, {"id": "test", "platform": "custom", "version": "1"})
        variant, info = virtualize.bind(module, files)
        self.assertEqual(len(info["hybrid"]), 2)
        self.assertEqual(len(info["native"]), 1)
        convert.output(self.root, variant)
        script = self.root / "run.php"
        script.write_text("<?php " + SAMPLE)
        args = ({"test": info}, script, self.root / "src/Test.php")
        baseline, empty = self.invoke(*args, active=False)
        self.assertFalse(empty)
        self.assertEqual(
            json.loads(baseline), [5, 7, "aborted", {"touched": 3, "done": 1, "ack": 1}, [2, 1, 1], [1, 2]]
        )
        self.assertEqual(self.invoke(*args, ffi=False)[0], baseline)
        live, counters = self.invoke(*args)
        self.assertEqual(live, baseline)
        started, closed, steps, returned = counters["test"]
        self.assertEqual((started, closed), (6, 6))
        self.assertGreater(steps, 20)
        self.assertGreater(returned, 5)

    def test_combined_platforms(self):
        out = self.root / "release"
        index = convert.convert([FIX / "magento", FIX / "woocommerce"], out)
        self.assertFalse(index["failed"])
        bundle = index["bundle"]
        self.assertFalse(bundle["schemas"]["errors"])
        members = bundle["members"]
        programs = {k: v["virtualized"] for k, v in members.items()}
        settings = self.root / "settings.json"
        config = {v["configPrefix"] + "Active": True for v in members.values()}
        prefix = members["Acme_MinimumOrder"]["configPrefix"]
        config.update(
            {prefix + k: v for k, v in {"Mode": "surcharge", "Amount": 50, "Fee": 4.95, "Enabled": True}.items()}
        )
        settings.write_text(json.dumps(config))
        dirs = []
        for name in ("shopware", "virtualized"):
            dest = self.root / name
            convert.output(dest, package.archive((out / "bundle" / f"{name}.zip").read_bytes()))
            dirs.append(dest / bundle["installRoot"])
        totals = set()
        for gross in (1, 49.99, 50, 50.01, 100, 800):
            overlay = self.root / "overlay.json"
            overlay.write_text(
                json.dumps({"totals": {"subtotalInclTax": gross, "subtotal": round(gross / 1.19, 2)}})
            )

            def scenario(folder, overlay=overlay):
                return self.invoke(programs, ROOT / "zx/portkit/tests/ports.php", folder, settings, overlay)

            native, _ = scenario(dirs[0])
            actual, counters = scenario(dirs[1])
            self.assertEqual(json.loads(actual), json.loads(native))
            self.assertEqual(len(json.loads(actual)["platforms"]), 2)
            for key, (started, closed, steps, _) in counters.items():
                self.assertEqual(started, closed)
                if steps:
                    totals.add(members[key]["platform"])
        self.assertEqual(totals, {"magento2", "woocommerce"})

    def test_shopware_processor(self):
        out = self.root / "release"
        index = convert.convert([FIX / "ZxCartRule"], out, host_base="https://lab.invalid")
        row = index["extensions"][0]
        self.assertEqual(row["hosted"]["virtualized"]["pin"], row["virtualized"]["pin"])
        programs = {row["id"]: row["virtualized"]}
        convert.output(
            self.root / "tests/fixtures",
            package.archive((out / "extensions/ZxCartRule/virtualized.zip").read_bytes()),
        )
        carts = [{"goods_gross": g, "eligible_count": k} for g in range(1, 30000, 97) for k in (0, 1)]
        data = "".join(json.dumps(cart) + "\n" for cart in carts)
        script = ROOT / "tests/ucir/shopware_probe.php"
        baseline, _ = self.invoke(programs, script, ROOT, data=data)
        actual, counters = self.invoke(programs, script, self.root, data=data)
        self.assertEqual(actual, baseline)
        self.assertEqual(len(actual.splitlines()), len(carts))
        started, closed, steps, _ = counters[row["id"]]
        self.assertEqual(started, closed)
        self.assertGreaterEqual(started, len(carts))
        self.assertGreater(steps, len(carts))
