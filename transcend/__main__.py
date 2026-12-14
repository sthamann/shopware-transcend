"""CLI over the same package and transition protocol used by the authoring tools."""

import argparse
import json
import sys
import zipfile
import sqlite3
from pathlib import Path
from contextlib import closing

from .model import blank, Program, decode, identity
from .link import connect
from .author import Studio, synthesize, local_model
from .machine import Machine, Instance
from .surface import Surface, mcp, form


def read(path):
    return decode(path.read_bytes())


def save(app, blobs, out):
    data = app.pack(blobs)
    with out.open("xb") as f:
        f.write(data)
    return app.index()


def argument_parser():
    root = argparse.ArgumentParser(prog="python3 -m transcend", description=__doc__)
    sub = root.add_subparsers(dest="op", required=True)
    for op in (
        "new",
        "build",
        "generate",
        "inspect",
        "slice",
        "patch",
        "connect",
        "author",
        "tools",
        "form",
        "mcp",
        "preview",
        "commit",
        "pending",
        "upgrade",
    ):
        p = sub.add_parser(op)
        if op == "new":
            p.add_argument("name")
        elif op == "generate":
            p.add_argument("--ollama", required=True)
            p.add_argument("--prompt", required=True)
        else:
            p.add_argument("app", type=Path)
        if op in ("new", "build", "generate", "patch", "connect", "author"):
            p.add_argument("-o", "--out", required=True, type=Path)
        if op == "author":
            p.add_argument("--provider", type=Path, action="append", default=[])
        if op == "patch":
            p.add_argument("patch", type=Path)
        if op == "connect":
            p.add_argument("port")
            p.add_argument("provider", type=Path)
            p.add_argument("action")
            p.add_argument("--namespace", required=True)
        if op in ("slice", "preview"):
            p.add_argument("action")
        if op == "preview":
            p.add_argument("--input", type=Path, required=True)
        if op in ("preview", "commit"):
            p.add_argument("--answers", type=Path)
        if op in ("tools", "form", "mcp", "preview", "commit", "pending", "upgrade"):
            p.add_argument("--policy", type=Path, required=True)
            p.add_argument("--db", type=Path, required=op in ("commit", "pending", "upgrade"))
        if op == "commit":
            p.add_argument("proposal", type=Path)
            p.add_argument("--approve", required=True)
        if op == "upgrade":
            p.add_argument("next", type=Path)
            p.add_argument("--next-policy", required=True, type=Path)
            p.add_argument("--approve")
    return root


def run(a):
    if a.op == "new":
        return save(Program(blank(a.name)), {}, a.out)
    if a.op == "build":
        return save(Program(read(a.app)), {}, a.out)
    if a.op == "generate":
        return save(synthesize(a.prompt, local_model(a.ollama)), {}, a.out)
    app, blobs = Program.unpack(a.app.read_bytes())
    if a.op == "inspect":
        return app.index()
    if a.op == "slice":
        return app.slice(a.action)
    if a.op == "author":
        providers = [Program.unpack(path.read_bytes())[0] for path in a.provider]
        return mcp(Studio(app, a.out, blobs, providers))
    if a.op == "patch":
        revised, report = app.change(read(a.patch))
        save(revised, blobs, a.out)
        return report
    if a.op == "connect":
        source, _ = Program.unpack(a.provider.read_bytes())
        revised, report = connect(app, a.port, source, a.action, a.namespace)
        save(revised, blobs, a.out)
        return report
    machine = Machine(app, read(a.policy))
    if a.op == "tools":
        return machine.tools()
    with closing(Instance(a.db or ":memory:", machine)) as host:
        if a.op == "pending":
            return host.pending()
        if a.op == "upgrade":
            other, _ = Program.unpack(a.next.read_bytes())
            target = Machine(other, read(a.next_policy))
            record = host.upgrade_plan(target)
            if not a.approve:
                return {"transition": record, "approval": identity(record)}
            return {"version": host.upgrade(target, a.approve)}
        if a.op == "mcp":
            return mcp(Surface(machine, host))
        if a.op == "form":
            return form(Surface(machine, host))
        answers = read(a.answers) if a.answers else {}
        if a.op == "preview":
            return host.preview(a.action, read(a.input), answers)
        return {"version": host.apply(read(a.proposal), a.approve, answers)}


def main():
    try:
        result = run(argument_parser().parse_args())
        if result is not None:
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OSError,
        IndexError,
        RecursionError,
        sqlite3.Error,
        zipfile.BadZipFile,
    ) as e:
        print("transcend:", str(e)[:256], file=sys.stderr)
        return 2
    return 0


sys.exit(main())
