"""The same linked code drives the pure VM, interactive replay and PHP projection."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from zx import logic
from zx.ucir import link, linkage, module, replay, virtualize

PHP = {
    "Rates.php": b"""<?php namespace Vendor;
    final class Rates { public static function total(int $x):int{return $x*2;} }""",
    "Invoice.php": b"""<?php namespace Vendor;
    class Invoice {
        const EXTRA=3;
        public function __construct(private Repo $repo){}
        public function quote(int $x):int {return $this->adjust($x)+$x;}
        private function adjust(int $x):int {return Rates::total($x)+self::EXTRA;}
        public function fetch($id){return $this->read($id);}
        private function read($key){return $this->repo->load($key);}
        public function dynamic($n){return $this->adjustable($n);}
        public function adjustable($n){return $n+1;}
        public function unknown($x){try{return $this->repo->search($x);}finally{cleanup();}}
    }""",
}


def compile_files(files):
    a = {}
    m = module.compile_module(files, {"id": "Vendor", "platform": "unresolved"}, artifacts=a)
    return linkage.project(m, a, files)


@unittest.skipUnless(logic.analyzer_ready(), "install PHP parser")
class TestLinkage(unittest.TestCase):
    def setUp(self):
        self.module, self.contract = compile_files(PHP)
        self.ids = {p["symbol"].split("::")[-1]: k for k, p in self.module["procedures"].items()}

    def test_graph(self):
        m = self.contract["methods"]
        self.assertEqual(m[self.ids["quote"]]["host"], [])
        self.assertEqual(m[self.ids["fetch"]]["host"], ["method:load"])
        self.assertEqual(m[self.ids["dynamic"]]["host"], ["method:adjustable"])
        site = next(x for x in self.contract["sites"] if x["symbol"] == "method:search")
        self.assertEqual(site["receiverType"], r"Vendor\Repo")
        self.assertEqual(site["from"], self.ids["unknown"])
        self.assertEqual(replay.invoke(self.module, self.ids["quote"], {"x": 4}, [])["value"], 15)
        with self.assertRaises(ValueError):
            replay.invoke(self.module, self.ids["adjust"], {"x": 4}, [])

    def test_scenario(self):
        args = {"id": 12, "this": {"repo": "catalogue"}}
        entry = self.ids["fetch"]
        request = replay.invoke(self.module, entry, args, [])
        self.assertEqual(request["call"], {"seq": 0, "symbol": "method:load", "args": ["catalogue", 12]})
        case = {
            "schema": replay.SCHEMA,
            "owner": "Vendor",
            "source": self.module["sourceDigest"],
            "entry": entry,
            "args": args,
            "answers": [{"call": request["call"], "result": "ok"}],
            "expected": "ok",
        }
        self.assertEqual(replay.check(self.module, case)["value"], "ok")
        for change in ({"source": "stale"}, {"expected": False}, {"args": dict(args, id=13)}):
            with self.assertRaises(ValueError):
                replay.check(self.module, {**case, **change})

    def test_bridge_calls_private_and_cross_file_in_rust(self):
        lib = link.binary().parent / ("libtranscend.dylib" if sys.platform == "darwin" else "libtranscend.so")
        if not lib.exists() or "FFI" not in subprocess.check_output(["php", "-m"], text=True).splitlines():
            self.skipTest("build shared library and install PHP FFI")
        bridge, meta = virtualize.bind(self.module, PHP)
        self.assertIn(self.ids["quote"], meta["entries"])
        with tempfile.TemporaryDirectory() as d:
            for name, data in bridge.items():
                (Path(d) / name).write_bytes(data)
            code = r"""
                require 'Invoice.php';
                $o=(new ReflectionClass(Vendor\Invoice::class))->newInstanceWithoutConstructor();
                $c=$argv[1];
                echo json_encode([$o->quote(9),$c::$returned]);
            """
            # Rates.php is deliberately absent from the PHP process.
            result = subprocess.check_output(
                ["php", "-d", "ffi.enable=true", "-r", code, meta["class"]],
                cwd=d,
                env=dict(os.environ, ZX_UCIR_LIB=str(lib), ZX_UCIR_MODULES=meta["pin"]),
            )
            self.assertEqual(json.loads(result), [30, 1])

    @unittest.skipUnless((Path(logic.ANALYZER) / "node_modules/typescript").exists(), "install UI parser")
    def test_ui_local_and_shadowed_helpers(self):
        m, _ = compile_files(
            {
                "admin.ts": b"function twice(x:number){return x*2} export function total(y:number){return twice(y)+1}"
            }
        )
        self.assertEqual(replay.invoke(m, "P1", {"y": 12}, [])["value"], 25)
        m, _ = compile_files({"app.js": b"function twice(x){return x*2} function total(twice){return twice(3)}"})
        self.assertEqual(m["procedures"]["P1"]["mode"], "linked")
