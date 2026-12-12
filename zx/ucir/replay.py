"""Replay JSON observations against a regenerated linked module, never invoking native code."""

import json
import subprocess
import tempfile
from pathlib import Path

from . import link, package

SCHEMA = "transcend.scenario/1"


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
    if (
        scenario.get("schema") != SCHEMA
        or scenario["source"] != module["sourceDigest"]
        or scenario["owner"] != module["id"]
    ):
        raise ValueError("scenario and source disagree")
    reply = invoke(module, scenario["entry"], scenario["args"], scenario["answers"])
    if package.encode(reply) != package.encode({"status": "returned", "value": scenario["expected"]}):
        raise ValueError("scenario diverged")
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
