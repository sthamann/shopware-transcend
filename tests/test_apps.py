"""Portable app protocol and cross-host demonstrations. No network services needed."""

import re
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path

from tools import transcend_demo as demo
from zx.apps import bundle
from zx.apps.cli import compare
from zx.apps.journal import Journal
from zx.apps.runtime import Installation, compact, digest, read, sha, strict
from zx.apps.surfaces import Surface, server
from zx.ucir import package


class Apps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.dest = Path(tmp.name) / "demo"
        cls.evidence = demo.demo(cls.dest)
        cls.original = cls.dest / "workspace.tapp"
        cls.local = cls.dest / "local.tapp"
        cls.operator = demo.policy()
        ctx = demo.bind(cls.local, cls.operator)
        cls.app = ctx.__enter__()
        cls.addClassCleanup(ctx.__exit__, None, None, None)

    def test_application(self):
        self.assertEqual(len(self.evidence["packages"]), 5)
        self.assertTrue(self.evidence["twoHosts"]["allMatched"])
        self.assertEqual(self.evidence["learningEvidence"]["replayed"], 6)
        self.assertEqual(self.evidence["learningEvidence"]["evidence"]["holdout"], 2)
        self.assertFalse(self.evidence["handoff"]["nextDecision"])
        self.assertEqual(self.app.preview("storage_cost", {"pages": 7})["value"], 15)
        files = package.archive(self.local.read_bytes())
        self.assertEqual(len([s for s in files if s.startswith("ui/")]), 5)
        self.assertFalse(any(s.startswith("sources/") for s in files))
        self.assertNotIn(b"original.php", files["app.json"])

    def test_checkout(self):
        cart = read(demo.FIX / "cart.json")
        self.assertTrue(compare(self.app, read(demo.FIX / "checkout-cases.json"))["allMatched"])
        self.assertFalse(
            self.app.preview("preview_checkout", {"acme_delivery_date": "2000-01-01"}, cart)["value"][
                "accepted"
            ]
        )
        for args in ({"other": True}, {"acme_delivery_date": "2027-02-29"}):
            with self.assertRaises(ValueError):
                self.app.preview("preview_checkout", args, cart)
        with self.assertRaises(ValueError):
            self.app.preview("preview_checkout", {}, dict(cart, tenant="other"))

    def test_recorded_dependency_and_contract(self):
        policy = demo.policy()
        call = read(self.dest / "recording.json")["samples"][0]["transaction"]["answers"][0]
        call["call"].pop("seq")
        policy["actions"]["storage_cost"]["reads"] = [call]
        with demo.bind(self.original, policy) as app:
            self.assertEqual(app.preview("storage_cost", {"pages": 3})["value"], 7)
            with self.assertRaisesRegex(ValueError, "dependency"):
                app.preview("storage_cost", {"pages": 4})
        policy["actions"]["storage_cost"]["output"] = "boolean"
        with self.assertRaisesRegex(ValueError, "contract"), demo.bind(self.original, policy):
            pass

    def test_reject_bad_blind_answer(self):
        trace = read(self.dest / "recording.json")
        trace["samples"][-1]["transaction"]["answers"][0]["result"] += 1
        release = self.dest / "release"
        with self.assertRaisesRegex(ValueError, "holdout_mismatch"):
            bundle.pack(
                release, digest(release / "release.json"), read(demo.FIX / "contract.json"), learn=trace
            )

    def test_no_implicit_authority(self):
        policy = demo.policy()
        policy["context"]["quota"] = 51
        with self.assertRaisesRegex(ValueError, "execution profile changed"):
            Installation(self.app.root, policy, expected=self.app.id, mounted={"contract": self.app.contract})
        with self.assertRaises(ValueError), bundle.open_app(self.original, "0" * 64):
            pass
        del policy["grants"]["Acme_GiftRule"]
        with self.assertRaisesRegex(ValueError, "not granted"), demo.bind(self.local, policy):
            pass
        for action, args in [
            ("can_publish", {"pages": True, "reviewed": True}),
            ("can_publish", {"pages": 1, "reviewed": True, "quota": 4}),
            ("apply", {}),
        ]:
            with self.assertRaises(ValueError):
                self.app.preview(action, args)
        with self.assertRaises(ValueError):
            strict('{"a":1,"a":2}')

    def test_journal(self):
        path = self.dest / "journal.sqlite"
        with closing(Journal(path, self.app)) as j:
            j.lifecycle("install")
            proposal = Surface(self.app, journal=j).preview("toggle_follow", {})["proposal"]
            old = dict(proposal["plan"], clock="2000-01-01T00:00:00+00:00")
            with self.assertRaisesRegex(ValueError, "expired"):
                j.apply(old, sha(compact(old)))
            with self.assertRaisesRegex(ValueError, "digest"):
                j.apply(dict(proposal["plan"], scope="elsewhere"), proposal["approval"])
            self.assertEqual(j.snapshot("default"), (0, {}))
            receipt = j.apply(**proposal)
            self.assertEqual(receipt, j.apply(**proposal))
            self.assertEqual(j.snapshot("another"), (0, {}))
            with self.assertRaisesRegex(ValueError, "migration"):
                j.lifecycle("upgrade", self.app.id)
            pending = j.proposal("toggle_follow", {}, "default")[0]
            j.compensate(proposal["approval"])
            self.assertEqual(j.snapshot("default"), (2, {}))
            with self.assertRaisesRegex(ValueError, "stale"):
                j.apply(**pending)
            j.lifecycle("disable", self.app.id)
            with self.assertRaisesRegex(ValueError, "inactive"):
                j.target()
            j.lifecycle("enable", self.app.id)
            with self.assertRaisesRegex(ValueError, "deployment changed"):
                j.apply(**pending)
        with closing(Journal(path, self.app)) as j:
            self.assertEqual(j.lookup(proposal["approval"]), receipt)
            self.assertEqual(j.lifecycle("upgrade", self.app.id)["epoch"], 4)

    def test_lost_ack(self):
        adapter = self.dest / "delivery"
        adapter.write_text(
            "#!"
            + sys.executable
            + "\n"
            + """
import sys,json,pathlib
row=json.load(sys.stdin)
key=row['key']
path=pathlib.Path(__file__).with_name(key)
if row['operation']=='deliver':
    path.touch(exist_ok=False)
    sys.exit(1)
print(json.dumps(dict(key=key,status='delivered' if path.is_file() else 'absent',reference='confirmed')))
"""
        )
        adapter.chmod(0o700)
        p = demo.policy()
        p["actions"]["toggle_follow"]["delivery"] = str(adapter)
        with demo.bind(self.local, p) as app, closing(Journal(self.dest / "outbox.sqlite", app)) as j:
            j.lifecycle("install")
            proposal = j.proposal("toggle_follow", {}, "scope")[0]
            key = proposal["approval"]
            self.assertEqual(j.apply(**proposal)["status"], "pending")
            with self.assertRaisesRegex(ValueError, "adapter failed"):
                j.deliver(key)
            self.assertEqual(j.lookup(key)["status"], "uncertain")
            with self.assertRaisesRegex(ValueError, "reconcile"):
                j.deliver(key)
            with self.assertRaisesRegex(ValueError, "reconcile"):
                j.checkpoint()
            self.assertEqual(j.deliver(key, True)["status"], "delivered")
            self.assertEqual(j.deliver(key)["proof"]["reference"], "confirmed")

    def test_ui(self):
        with server(Surface(self.app, read(demo.FIX / "cart.json"))) as http:
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                host = "127.0.0.1:" + str(http.server_port)
                with closing(HTTPConnection(host, timeout=10)) as client:
                    client.request("GET", "/")
                    nonce = re.search(r'<script nonce="([^"]+)">', client.getresponse().read().decode())[1]
                    for origin, expected in [("https://example.invalid", 403), ("http://" + host, 200)]:
                        client.request(
                            "POST",
                            "/preview",
                            b'{"action":"preview_checkout","args":{}}',
                            {"Content-Type": "application/json", "Origin": origin, "X-Session": nonce},
                        )
                        response = client.getresponse()
                        self.assertEqual(response.status, expected)
                        if expected == 200:
                            self.assertEqual(strict(response.read())["value"]["fees"][0]["net"], 250)
                        else:
                            response.read()
            finally:
                http.shutdown()
                thread.join()

    def test_cli_mcp(self):
        args = [
            sys.executable,
            "-m",
            "zx",
            "app",
            "mcp",
            str(self.local),
            "--sha256",
            self.app.id,
            "--policy",
            str(self.dest / "operator.json"),
            "--cart",
            str(demo.FIX / "cart.json"),
            "--journal",
            str(self.dest / "second.sqlite"),
        ]
        commands = [
            ("initialize", {}),
            ("tools/list", {}),
            ("tools/call", {"name": "toggle_follow"}),
            ("tools/call", {"name": "apply"}),
            ("tools/call", {"name": "preview_checkout"}),
        ]
        requests = b"".join(
            compact(dict(jsonrpc="2.0", id=i, method=m, params=p)) + b"\n"
            for i, (m, p) in enumerate(commands)
        )
        output = subprocess.check_output(args, cwd=demo.ROOT, input=requests, timeout=30)
        rows = [strict(line) for line in output.splitlines()]
        self.assertEqual(len(rows[1]["result"]["tools"]), 4)
        self.assertFalse(rows[2]["result"]["structuredContent"]["proposal"]["plan"]["value"])
        self.assertIn("error", rows[3])
        self.assertEqual(rows[4]["result"]["structuredContent"]["value"]["fees"][0]["net"], 250)
