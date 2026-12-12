"""Cross-language execution and the model/verification boundary."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from zx import logic
from zx.ucir import convert, infer, link, package
from zx.ucir.module import compile_module


def run_vm(module, entry, args):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "module.json"
        path.write_bytes(package.encode(module))
        return json.loads(
            subprocess.check_output(
                [link.binary(), "invoke", path], input=json.dumps({"entry": entry, "args": args}).encode()
            )
        )


@unittest.skipUnless(
    shutil.which("node") and (Path(logic.ANALYZER) / "node_modules/typescript").exists(), "install UI parser"
)
class UserInterface(unittest.TestCase):
    def test_ui_procedures_execute_in_rust(self):
        files = {
            "admin.vue": """<template>Überblick</template><script lang="ts">
            export const describe = (item: any) => ({name:item.name || 'empty', count:item.tags.length})
            </script>""".encode(),
            "worker.ts": b"export function compute(x: number) {const y=x*3; if(y>6) return y; return 0;}",
            "client.js": b"export function send(doc){return api.publish(doc)}",
            "registration.js": b"window.PluginManager.register('Reader',Reader);",
        }
        artifacts = {}
        module = compile_module(files, {"id": "Mixed", "platform": "custom"}, artifacts=artifacts)
        self.assertFalse(module["parseErrors"])
        self.assertEqual(len(artifacts), 4)
        keys = {v["symbol"]: k for k, v in module["procedures"].items()}
        self.assertEqual(set(keys), {"describe", "compute", "send"})
        start, end = module["procedures"][keys["describe"]]["range"]
        self.assertTrue(files["admin.vue"][start:end].startswith(b"(item: any)"))
        self.assertEqual(module["registrations"][0]["event"], "Reader")
        self.assertEqual(
            run_vm(module, keys["describe"], {"item": {"name": "0", "tags": [1, 2]}})["value"],
            {"name": "0", "count": 2},
        )
        for x in (0, 2, 3, 111):
            self.assertEqual(run_vm(module, keys["compute"], {"x": x})["value"], 3 * x if x > 2 else 0)
        self.assertEqual(module["procedures"][keys["send"]]["mode"], "linked")

    def test_source_registration_and_invalid_input(self):
        path = Path(__file__).parent / "fixtures/SwagCompleteApp"
        module = compile_module(package.inputs(path)[1], {"id": "SwagCompleteApp", "platform": "shopware-app"})
        self.assertTrue(any(item["event"] == "BrandFollow" for item in module["registrations"]))
        bad = compile_module({"invalid.ts": b"const a=;"}, {"id": "bad", "platform": "unknown"})
        self.assertTrue(bad["parseErrors"])


class Proposal:
    model = "offline"
    calls = 0
    limit = 8

    def __init__(self):
        self.usage = {}

    def check_sources(self, files):
        pass

    def ask(self, query, *, schema, instructions, name):
        self.calls += 1
        if name == "extension_map":
            return {"action": "abstain", "features": [], "inspect": []}
        assert name == "infer_function"
        assert "8713" not in str(query) and "customerName" not in str(query)
        return {
            "action": "propose",
            "nodes": [
                {"op": "arg", "value": "A0", "inputs": []},
                {"op": "int", "value": "2", "inputs": []},
                {"op": "+" if self.calls == 1 else "*", "value": "", "inputs": [0, 1]},
            ],
        }


class Inference(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "Legacy"
        self.src.mkdir()
        (self.src / "service.rb").write_text("def adjust(n); 2*n; end")
        self.obs = self.root / "cases"
        self.obs.mkdir()
        self.module = compile_module(package.inputs(self.src)[1], {"id": "Legacy", "platform": "unresolved"})
        self.trace = {
            "schema": "transcend.observations/1",
            "source": self.module["sourceDigest"],
            "entries": {
                "adjust": [
                    {"args": {"customerName": x}, "expected": x * 2, "holdout": x >= 100}
                    for x in (3, 4, 125, 8713)
                ]
            },
        }

    def test_repair_then_blind_execution(self):
        (self.obs / "Legacy.json").write_bytes(package.encode(self.trace))
        index = convert.convert([self.src], self.root / "release", observations=self.obs, client=Proposal())
        self.assertFalse(index["failed"])
        row = index["extensions"][0]
        self.assertEqual(row["target"], "unresolved")
        self.assertEqual(row["inferred"], ["adjust"])
        base = self.root / "release/extensions/Legacy"
        learned = json.loads((base / "inferred.module.json").read_bytes())
        self.assertEqual(run_vm(learned, "adjust", {"customerName": 999})["value"], 1998)
        entry = json.loads((base / "inference.json").read_bytes())["entries"]["adjust"]
        self.assertEqual(len(entry["attempts"]), 2)
        self.assertEqual(entry["status"], "matched_cases")

    def test_private_partition_cannot_guide_repair(self):
        self.trace["entries"]["adjust"][-1]["expected"] = 42
        agent = Proposal()
        learned, report = infer.learn(self.module, self.trace, agent)
        self.assertFalse(learned["procedures"])
        self.assertEqual(report["entries"]["adjust"]["status"], "holdout_mismatch")
        self.assertEqual(agent.calls, 2)
        _, preview = infer.learn(self.module, self.trace)
        self.assertNotIn("8713", str(preview))
        self.trace["source"] = "stale"
        with self.assertRaises(ValueError):
            infer.learn(self.module, self.trace, agent)
