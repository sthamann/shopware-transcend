"""Replay JSON observations against a regenerated linked module, never invoking native code."""

import json
import subprocess
import tempfile
from pathlib import Path

from . import link, package

SCHEMA = "transcend.scenario/1"
SESSION = "transcend.session/1"


def invoke(module, entry, args, answers):
    proc = module["procedures"].get(entry, {})
    if not proc.get("public") or not proc.get("body"):
        raise ValueError("not a public program")
    if not isinstance(args, dict) or not isinstance(answers, list) or len(answers) > 256:
        raise ValueError("invalid scenario")
    wire = json.dumps({"entry": entry, "args": args, "answers": answers}, allow_nan=False).encode()
    if len(wire) > 192000:
        raise ValueError("scenario exceeds budget")
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "program.json"
        path.write_bytes(package.encode({"schema": module["schema"], "procedures": module["procedures"]}))
        raw = subprocess.check_output(
            [link.binary(), "invoke", path], input=wire, timeout=8, stderr=subprocess.DEVNULL
        )
        if len(raw) > 100000:
            raise ValueError("reply exceeds budget")
        return json.loads(raw)


def check(module, scenario):
    if scenario["source"] != module["sourceDigest"] or scenario["owner"] != module["id"]:
        raise ValueError("scenario and source disagree")
    if scenario.get("schema") == SCHEMA:
        steps = [{**scenario, "reply": {"status": "returned", "value": scenario["expected"]}}]
    elif scenario.get("schema") == SESSION:
        steps = scenario["steps"]
    else:
        raise ValueError("unknown scenario")
    if not isinstance(steps, list) or not 1 <= len(steps) <= 64:
        raise ValueError("invalid step count")
    states = {}
    for i, step in enumerate(steps, 1):
        entry = step["entry"]
        p = module["procedures"][entry]
        owner = p["symbol"].rpartition("::")[0]
        scope = (p["file"], owner)
        args = step["args"]
        if "this" in args and owner:
            if scope in states and package.encode(states[scope]) != package.encode(args["this"]):
                raise ValueError(f"receiver diverged at step {i}")
            states[scope] = args["this"]
        reply = invoke(module, entry, args, step["answers"])
        if reply.get("status") not in ("returned", "raised") or package.encode(reply) != package.encode(
            step["reply"]
        ):
            raise ValueError(f"scenario diverged at step {i}")
        if "state" in reply and owner:
            states[scope] = reply["state"]
    return reply


def command(a):
    from .convert import convert

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "rebuild"
        index = convert([a.extension], root)
        if index["failed"] or len(index["extensions"]) != 1:
            raise ValueError("expected one compilable extension")
        module = json.loads(
            (root / "extensions" / index["extensions"][0]["id"] / "linked.module.json").read_bytes()
        )
        for path in a.scenarios:
            check(module, json.loads(path.read_bytes()))
        print(json.dumps({"verified": len(a.scenarios), "source": module["sourceDigest"]}))
    return 0
