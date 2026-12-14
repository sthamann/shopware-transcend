"""Local operator commands. Never pass an unreviewed vendor document as operator policy."""

import json
import os
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path

from . import bundle, graph
from .journal import Journal
from .runtime import Installation, compact, read, require, sha
from .surfaces import Surface, mcp, server

COMMANDS = (
    "bind",
    "inspect",
    "preview",
    "mcp",
    "serve",
    "install",
    "upgrade",
    "enable",
    "disable",
    "propose",
    "apply",
    "status",
    "deliver",
    "reconcile",
    "compensate",
    "check",
    "checkpoint",
    "restore",
)


def register(sub):
    root = sub.add_parser("app", help="bind, inspect, simulate and operate a reviewed application profile")
    actions = root.add_subparsers(dest="op", required=True)
    p = actions.add_parser("pack", help="build a portable .tapp from a verified compiler release")
    p.add_argument("release", type=Path)
    p.add_argument("--sha256", required=True)
    p.add_argument("--contract", type=Path)
    p.add_argument("--learn", type=Path, help="reviewed pure recordings for offline specialization")
    p.add_argument(
        "--include-source", action="store_true", help="private use only, includes all original files"
    )
    p.add_argument("-o", "--out", type=Path, required=True)
    p.set_defaults(fn=bundle.command)
    p = actions.add_parser(
        "graph", help="inspect the capability graph without installing or granting anything"
    )
    p.add_argument("release", type=Path)
    p.add_argument("--sha256", required=True)
    p.set_defaults(fn=command)
    for op in COMMANDS:
        p = actions.add_parser(op)
        p.set_defaults(fn=command)
        p.add_argument("release", type=Path)
        p.add_argument("--policy", type=Path, required=True, help="trusted operator file outside release")
        p.add_argument(
            "--sha256", required=True, help="release digest for bind, installation digest otherwise"
        )
        p.add_argument("--scope", default="default")
        p.add_argument(
            "--journal", type=Path, required=op not in ("bind", "inspect", "preview", "mcp", "serve", "check")
        )
        if op in ("preview", "mcp", "serve"):
            p.add_argument("--cart", type=Path)
        if op in ("preview", "propose"):
            p.add_argument("action")
            p.add_argument("--args", type=Path)
        if op in ("status", "deliver", "reconcile", "compensate"):
            p.add_argument("operation")
        if op in ("upgrade", "enable", "disable"):
            p.add_argument("--previous", required=True)
        if op == "restore":
            p.add_argument("checkpoint", type=Path)
            p.add_argument("--approve", required=True)
        if op == "apply":
            p.add_argument("proposal", type=Path)
            p.add_argument("--approve", required=True)
        if op == "serve":
            p.add_argument("--port", type=int, default=0)
        if op == "check":
            p.add_argument("vectors", type=Path)


def compare(app, cases):
    require(isinstance(cases, list) and 1 <= len(cases) <= 4096, "empty or oversized conformance suite")
    rows = []
    for case in cases:
        actual = app.preview(case["action"], case["args"], case.get("cart"), case.get("state"))
        observed = {k: actual[k] for k in ("value", "effects", "state")}
        require(set(case["expected"]) == set(observed), "check value, state and effects together")
        rows.append(
            {
                "case": sha(compact(case)),
                "observed": sha(compact(observed)),
                "match": compact(observed) == compact(case["expected"]),
            }
        )
    return {
        "schema": "transcend.evidence/1",
        "binding": app.id,
        "cases": rows,
        "allMatched": all(r["match"] for r in rows),
        "scope": "provided vectors only",
    }


def perform(a, app, store):
    if a.op == "bind":
        return {"pin": app.id, "installation": app.binding, "actions": app.schemas}
    if a.op == "check":
        return compare(app, read(a.vectors))
    if a.op in ("install", "upgrade", "enable", "disable"):
        return store.lifecycle(a.op, getattr(a, "previous", None))
    if a.op == "checkpoint":
        return store.checkpoint()
    if a.op == "restore":
        return store.restore(read(a.checkpoint)["snapshot"], a.approve)
    if a.op == "propose":
        return store.proposal(a.action, read(a.args) if a.args else {}, a.scope)[0]
    if a.op == "apply":
        return store.apply(read(a.proposal)["plan"], a.approve)
    if a.op == "status":
        store.target()
        return store.lookup(a.operation)
    if a.op in ("reconcile", "deliver"):
        return store.deliver(a.operation, a.op == "reconcile")
    if a.op == "compensate":
        return store.compensate(a.operation)
    view = Surface(app, read(a.cart) if getattr(a, "cart", None) else None, store, a.scope)
    if a.op == "preview":
        return view.preview(a.action, read(a.args) if a.args else {})
    if a.op == "inspect":
        return {"binding": app.id, "actions": app.schemas, "profile": app.profile, "contract": app.contract}
    if a.op == "mcp":
        return mcp(view)
    with server(view, a.port) as http:
        print("http://127.0.0.1:" + str(http.server_port), flush=True)
        http.serve_forever()


def command(a):
    journal = None
    try:
        if a.op == "graph":
            require(a.release.is_file(), "graph expects a portable .tapp file")
            with bundle.open_app(a.release, a.sha256) as (root, manifest):
                print(json.dumps(graph.describe(root, manifest), indent=2))
            return 0
        require(
            not a.policy.resolve().is_relative_to(a.release.resolve()),
            "operator policy must live outside release",
        )
        opts = {"release": a.sha256} if a.op == "bind" else {"expected": a.sha256}
        policy = read(a.policy)
        with bundle.open_app(a.release, opts.get("release"), policy) as (root, manifest):
            app = Installation(
                root, policy, key=os.getenv("ZX_UCIR_KEY", "").encode() or None, mounted=manifest, **opts
            )
            if a.journal:
                journal = Journal(a.journal, app)
            result = perform(a, app, journal)
        if result is not None:
            print(json.dumps(result, indent=2, allow_nan=False))
            if a.op == "check" and not result["allMatched"]:
                return 1
        return 0
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        zipfile.BadZipFile,
        sqlite3.Error,
        subprocess.SubprocessError,
    ) as err:
        print("app:", err, file=sys.stderr)
        return 2
    finally:
        if journal:
            journal.close()
