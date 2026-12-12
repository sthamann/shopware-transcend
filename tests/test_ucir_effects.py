"""Stateful and failing extensions, including live lexical bindings with no network calls."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from zx import logic
from zx.ucir import link, linkage, module, replay, virtualize

SOURCE = rb"""<?php declare(strict_types=1);
class Cart {
    public function __construct(private Repo $repo, private int $limit) {}
    public function apply(array $lines): int {
        $sum=0;
        foreach ($lines as $id=>$item) {
            if (empty($item['active'])) continue;
            $value=(int)$item['units'];
            $this->items[$id]=$value;
            $sum+=$value;
        }
        $this->total=$sum;
        return $sum;
    }
    public function commit(string $id): string {
        try {
            if ($this->total > $this->limit) throw new DomainException("over $id");
            return $this->repo->save($id,$this->total);
        } catch (DomainException $e) {
            $this->invalid=true;
            return 'declined';
        } finally {
            $this->checked=true;
        }
    }
    public function send($order, $enabled) {
        if (!$enabled) return null;
        $result=$this->repo->send($order);
        return $this->repo->done($result);
    }
    public function setLimit(int $limit): void { $this->limit=$limit; }
    public function limit(): int { return $this->limit; }
    public function fail() { throw new DomainException('rejected'); }
    public function dispatch($method) { return $this->$method(); }
    public function counter(int $n) { while ($n > 0) { $n--; } return $n; }
}
"""


@unittest.skipUnless(logic.analyzer_ready(), "install PHP parser")
class State(unittest.TestCase):
    def setUp(self):
        syntax = {}
        self.files = {"Cart.php": SOURCE}
        self.base = module.compile_module(self.files, {"platform": "unresolved", "id": "Cart"}, artifacts=syntax)
        self.module, self.contract = linkage.project(self.base, syntax, self.files)
        self.ids = {p["symbol"].split("::")[-1]: k for k, p in self.module["procedures"].items()}
        self.steps = []
        self.state = {}

    def run_step(self, method, answers=None, **args):
        entry = self.ids[method]
        args["this"] = self.state
        reply = replay.invoke(self.module, entry, args, answers or [])
        if reply["status"] in ("returned", "raised"):
            self.steps.append({"entry": entry, "args": args, "answers": answers or [], "reply": reply})
            self.state = reply.get("state", self.state)
        return reply

    def test_state_and_exception(self):
        self.run_step("__construct", repo="catalogue", limit=4)
        self.assertEqual(self.state, {"repo": "catalogue", "limit": 4})
        lines = {"x": {"active": True, "units": "7"}, "y": {}, "z": {"active": True, "units": 2}}
        self.assertEqual(self.run_step("apply", lines=lines)["value"], 9)
        self.assertEqual(self.state["items"], {"x": 7, "z": 2})
        self.assertEqual(self.run_step("commit", id="cart")["value"], "declined")
        self.assertTrue(self.state["checked"])
        self.assertTrue(self.state["invalid"])
        self.assertEqual(self.run_step("fail")["status"], "raised")
        self.assertEqual(self.run_step("counter", n=5)["value"], 0)
        session = {
            "schema": replay.SESSION,
            "owner": "Cart",
            "source": self.module["sourceDigest"],
            "steps": self.steps,
        }
        replay.check(self.module, session)
        stale = json.loads(json.dumps(session))
        stale["steps"][1]["args"]["this"]["limit"] = 30
        with self.assertRaisesRegex(ValueError, "receiver diverged"):
            replay.check(self.module, stale)
        self.assertEqual(self.module["procedures"][self.ids["dispatch"]]["mode"], "host")
        self.assertEqual(self.base["procedures"][self.ids["apply"]]["mode"], "host")

    def test_replay_and_cleanup(self):
        self.state = {"repo": "test", "total": 10, "limit": 100}
        first = self.run_step("commit", id="cart")
        self.assertEqual(
            first, {"status": "import", "call": {"seq": 0, "symbol": "method:save", "args": ["test", "cart", 10]}}
        )
        self.assertNotIn("checked", self.state)
        response = self.run_step(
            "commit", [{"call": first["call"], "error": {"type": "DomainException"}}], id="cart"
        )
        self.assertEqual(response["value"], "declined")
        self.assertTrue(response["state"]["checked"])
        self.assertEqual(self.run_step("commit", [{"call": {}, "result": 2}], id="cart")["status"], "rejected")

    def test_calls_are_ordered_and_never_repeat_after_failure(self):
        lib = link.binary().parent / ("libtranscend.dylib" if sys.platform == "darwin" else "libtranscend.so")
        if not lib.exists() or "FFI" not in subprocess.check_output(["php", "-m"], text=True).splitlines():
            self.skipTest("build shared library and install PHP FFI")
        bridge, meta = virtualize.bind(self.module, self.files)
        self.assertIn(self.ids["send"], meta["calls"])
        self.assertIn(self.ids["setLimit"], meta["calls"])
        code = r"""
            class Repo {
                public int $calls=0;
                public function send($object) {++$this->calls;return $object;}
                public function done($object) {
                    if ($this->calls===2) throw new DomainException("stopped");
                    return $object;
                }
            }
            require 'Cart.php';
            $service=new Repo;
            $cart=new Cart($service,1);
            $o=static fn()=>42;
            $cart->setLimit(20);
            $out=[$cart->limit(),$cart->send($o,false),$cart->send($o,true)===$o];
            try { $cart->send($o,true); } catch(DomainException $e) { $out[]=$e->getMessage(); }
            $out[]=$service->calls;
            $c=$argv[1];
            echo json_encode([$out,class_exists($c,false)?$c::$completed:0]);
        """
        with tempfile.TemporaryDirectory() as d:
            for path, data in bridge.items():
                (Path(d) / path).write_bytes(data)
            for active in (False, True):
                env = dict(
                    os.environ,
                    ZX_UCIR_CALLS="1",
                    ZX_UCIR_LIB=str(lib),
                    ZX_UCIR_MODULES=meta["pin"] if active else "",
                )
                raw = subprocess.check_output(
                    ["php", "-d", "ffi.enable=true", "-r", code, meta["class"]], cwd=d, env=env
                )
                self.assertEqual(json.loads(raw), [[20, None, True, "stopped", 2], 3 if active else 0])
