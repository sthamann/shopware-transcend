"""Cross-runtime checks for the stateless, already admitted program boundary."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from transcend import Machine, Program
from transcend.link import connect
from transcend.model import decode, encode


def source(name):
    return decode((ROOT / "examples/kernel" / (name + ".json")).read_bytes())


def vectors():
    signal = Program(source("signal"))
    policy = source("signal.policy")
    yield signal, policy, "toggle", {}, {}
    yield signal, policy, "inspect", {}, {"state": {"enabled": True, "revision": 1}, "version": 1}
    yield signal, {**policy, "write": []}, "toggle", {}, {}
    app = Program(source("publisher"))
    policy = dict(
        instance="a",
        actor="op",
        actions=["publish"],
        read=["revision"],
        write=["revision"],
        ports=dict(compose="remote", updated="sink"),
    )
    args = {"value": "Grüße 🌍"}
    yield app, policy, "publish", args, {}
    key = Machine(app, policy).preview("publish", args)["request"]["key"]
    yield app, policy, "publish", args, {"answers": {key: "Update " + args["value"]}}
    yield app, policy, "publish", args, {"answers": {key: False}}
    linked, _ = connect(app, "compose", Program(source("render")), "render", "source")
    cfg = {**policy, "ports": {"updated": "sink"}}
    yield linked, cfg, "publish", args, {}
    yield app, cfg, "publish", args, {}
    branch = source("signal")
    branch["actions"]["toggle"]["steps"] = [
        ["if", "$state.enabled", [["require", False]], branch["actions"]["toggle"]["steps"]]
    ]
    yield Program(branch), source("signal.policy"), "toggle", {}, {"state": {"enabled": True, "revision": 5}}
    yield Program(branch), source("signal.policy"), "toggle", {}, {}


def cases():
    for program, policy, action, args, opts in vectors():
        request = dict(program=program.doc, policy=policy, action=action, input=args, **opts)
        try:
            expected = Machine(program, policy).preview(action, args, **opts)
        except ValueError:
            expected = {"status": "rejected"}
        yield request, expected


@unittest.skipUnless(shutil.which("node"), "Requires Node.js to run second interpreter")
class Interop(unittest.TestCase):
    def test_isolated_node_reproduces_proposals_suspensions_and_refusals(self):
        frozen = (ROOT / "docs/transcend/v2-vectors.jsonl").read_bytes().splitlines()
        vectors = [(item["request"], item["expected"]) for item in map(decode, frozen)]
        self.assertEqual(list(cases()), vectors, "Python semantics drifted from the published vectors")
        requests, expected = zip(*vectors)
        with TemporaryDirectory() as work:
            runner = shutil.copy(ROOT / "tools/kernel-preview.mjs", work)
            output = subprocess.run(
                [shutil.which("node"), runner],
                cwd=work,
                env={},
                input=b"".join(encode(r) + b"\n" for r in requests),
                capture_output=True,
                check=True,
            )
        replies = [decode(line) for line in output.stdout.splitlines()]
        self.assertEqual(len(replies), len(expected))
        for i, (reply, want) in enumerate(zip(replies, expected)):
            with self.subTest(case=i):
                if want["status"] == "rejected":
                    reply.pop("reason", None)
                self.assertEqual(reply, want)
        self.assertEqual(set(x["status"] for x in replies), {"proposed", "suspended", "rejected"})


if __name__ == "__main__":
    if "--vectors" in sys.argv:
        for request, expected in cases():
            print(json.dumps({"request": request, "expected": expected}, ensure_ascii=False, sort_keys=True))
    else:
        unittest.main(verbosity=2)
