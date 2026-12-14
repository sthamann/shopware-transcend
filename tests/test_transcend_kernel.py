"""Run directly to copy only the kernel and its neutral vectors into a clean interpreter."""

import os
import shutil
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__" and "--isolated" not in sys.argv:
    with TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "transcend").mkdir()
        for src in (ROOT / "transcend").glob("*.py"):
            shutil.copy(src, root / "transcend")
        shutil.copytree(ROOT / "examples/kernel", root / "examples/kernel")
        (root / "tests").mkdir()
        shutil.copy(__file__, root / "tests/test_transcend_kernel.py")
        raise SystemExit(
            subprocess.call(
                [sys.executable, "-IS", "tests/test_transcend_kernel.py", "--isolated"],
                cwd=root,
                env={"PATH": os.defpath},
            )
        )
if "--isolated" in sys.argv:
    sys.argv.remove("--isolated")
    sys.path.insert(0, str(ROOT))

from transcend import Program, Machine, Instance, blank, identity
from transcend.author import Studio, synthesize
from transcend.link import connect
from transcend.model import copy, decode, encode, sha
from transcend.surface import Surface


def source(name):
    return decode((ROOT / "examples/kernel" / (name + ".json")).read_bytes())


def policy(**ports):
    return dict(
        instance="a", actor="op", actions=["publish"], read=["revision"], write=["revision"], ports=ports
    )


class Architecture(unittest.TestCase):
    def test_from_blank_to_program_to_persistent_instance(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            blank_app = Program(blank("Signal"))
            author = Studio(blank_app, root)
            signal = source("signal")
            patch = {
                "base": blank_app.id,
                "edits": [
                    dict(section=s, name=k, value=v)
                    for s in ("state", "actions")
                    for k, v in signal[s].items()
                ],
            }
            revision = author.preview("revise", patch)["after"]
            preview = author.preview(
                "simulate", dict(version=revision, action="toggle", input={}, answers={})
            )
            self.assertEqual(preview["record"]["result"], dict(enabled=True, revision=1))
            app, _ = Program.unpack((root / (revision + ".tapp")).read_bytes())
            machine = Machine(app, source("signal.policy"))
            with closing(Instance(root / "db", machine)) as host:
                surface = Surface(machine, host)
                self.assertEqual({t["name"] for t in surface.tools()}, {"inspect", "toggle"})
                self.assertFalse(surface.preview("toggle", {})["canCommit"])
                self.assertEqual(host.snapshot()[0], 0)
                change = host.preview("toggle", {})
                self.assertEqual(host.apply(change, change["approval"]), 1)
            with closing(Instance(root / "db", machine)) as host:
                self.assertEqual(host.preview("inspect", {})["record"]["result"], preview["record"]["result"])
                self.assertEqual(host.apply(change, change["approval"]), 1)
                self.assertEqual(host.snapshot()[0], 1)

    def test_external_read_and_composed_program_have_same_observables(self):
        app = Program(source("publisher"))
        provider = Program(source("render"))
        args = {"value": "ready"}
        missing = Machine(app, policy(updated="sink"))
        self.assertEqual(missing.tools(), [])
        self.assertEqual(missing.describe()["actions"]["publish"]["missing"], ["ports.compose"])
        with self.assertRaises(ValueError):
            missing.preview("publish", args)
        remote = Machine(app, policy(updated="sink", compose="provider"))
        with closing(Instance(":memory:", remote)) as host:
            waiting = host.preview("publish", args)
            self.assertEqual(waiting["status"], "suspended")
            self.assertEqual(host.snapshot(), (0, {"revision": 0}))
            self.assertEqual(host.pending(), [])
            answers = {waiting["request"]["key"]: "Update ready"}
            proposal = host.preview("publish", args, answers)
            with self.assertRaises(ValueError):
                host.apply(proposal, proposal["approval"], {waiting["request"]["key"]: "changed"})
            host.apply(proposal, proposal["approval"], answers)
        linked, report = connect(app, "compose", provider, "render", "local")
        self.assertEqual(report["version"], linked.id)
        self.assertNotIn("compose", linked.doc["ports"])
        local = Machine(linked, policy(updated="sink"))
        with closing(Instance(":memory:", local)) as host:
            result = host.preview("publish", args)
            for key in ("state", "effects", "result"):
                self.assertEqual(proposal["record"][key], result["record"][key])
            stale = host.preview("publish", {"value": "later"})
            host.apply(result, result["approval"])
            host.apply(result, result["approval"])
            with self.assertRaises(ValueError):
                host.apply(stale, stale["approval"])
            [effect] = host.pending()
            self.assertEqual(effect["input"], {"message": "Update ready"})
            host.acknowledge(effect["id"], dict(id=effect["id"], reference="delivered"))
            self.assertFalse(host.pending())

    def test_scoped_edit_and_explicit_upgrade(self):
        app, _ = connect(Program(source("publisher")), "compose", Program(source("render")), "render", "lib")
        subgraph = app.slice("lib__render")
        self.assertEqual(list(subgraph["symbols"]["actions"]), ["lib__render"])
        new_action = copy(subgraph["symbols"]["actions"]["lib__render"])
        new_action["return"] = "$in.value"
        change = dict(base=app.id, edits=[dict(section="actions", name="lib__render", value=new_action)])
        new, delta = app.change(change)
        self.assertEqual(set(delta["affected"]), {"publish", "render", "lib__render"})
        with self.assertRaises(ValueError):
            new.change(change)
        with closing(Instance(":memory:", Machine(app, policy(updated="sink")))) as host:
            before = host.preview("publish", dict(value="ready"))
            host.apply(before, before["approval"])
            next_machine = Machine(new, policy(updated="sink"))
            with self.assertRaises(ValueError):
                host.upgrade_plan(next_machine)
            [pending] = host.pending()
            host.acknowledge(pending["id"], dict(id=pending["id"], reference="accepted"))
            host.upgrade(next_machine, identity(host.upgrade_plan(next_machine)))
            self.assertEqual(host.snapshot(), (2, {"revision": 1}))
            self.assertEqual(host.preview("publish", dict(value="ready"))["record"]["result"], "ready")

    def test_deterministic_distribution(self):
        doc = source("render")
        blob = b"static data"
        doc["assets"] = {"resource": sha(blob)}
        app = Program(doc)
        raw = app.pack({sha(blob): blob})
        other, assets = Program.unpack(raw)
        self.assertEqual(other.id, app.id)
        self.assertEqual(other.pack(assets), raw)

    def test_model_proposes_only_well_typed_programs_reach_execution(self):
        attempts = []

        def ask(spec, prompt, error):
            attempts.append(error)
            return encode(source("signal")).decode() if error else "{}"

        program = synthesize("signal", ask)
        self.assertEqual(program.id, Program(source("signal")).id)
        self.assertTrue(attempts[1])
        bad = source("signal")
        bad["actions"]["inspect"]["return"] = ["call", "inspect", {}]
        with self.assertRaises(ValueError):
            Program(bad)
        with self.assertRaises(ValueError):
            synthesize("invalid", lambda *a: "{}")

    def test_agent_discovers_inspects_composes_and_simulates_without_activation(self):
        consumer = Program(source("publisher"))
        provider = Program(source("render"))
        invalid = source("render")
        invalid["state"]["flag"] = False
        invalid["actions"]["render"]["steps"] = [["put", "flag", True]]
        mutating = Program(invalid)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            studio = Studio(consumer, root, providers=[provider, mutating])
            index = studio.preview("catalog", {})["base"]
            self.assertIn("compose", index["ports"])
            [match] = studio.preview("discover", {"version": index["version"], "port": "compose"})["matches"]
            self.assertEqual(match["provider"], provider.id)
            view = studio.preview("slice", dict(version=match["provider"], action=match["entry"]))
            self.assertEqual(list(view["symbols"]["actions"]), ["render"])
            request = dict(
                base=consumer.id, port="compose", provider=provider.id, entry="render", namespace="src"
            )
            with self.assertRaises(ValueError):
                studio.preview("compose", {**request, "provider": mutating.id})
            linked = studio.preview("compose", request)
            self.assertEqual(consumer.id, studio.preview("catalog", {})["base"]["version"])
            self.assertEqual([f.name for f in root.iterdir()], [linked["version"] + ".tapp"])
            proposal = studio.preview(
                "simulate",
                dict(version=linked["version"], action="publish", input={"value": "ready"}, answers={}),
            )
            self.assertEqual(proposal["record"]["result"], "Update ready")
            self.assertEqual(proposal["record"]["reads"], {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
