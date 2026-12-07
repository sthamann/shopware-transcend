"""Command line: python3 -m zx <command>"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__, lean, veyndo
from .apply import apply
from .cloud import project, summarise
from .compile import compile_graph
from .decompile import decompile
from .report import conflicts, html_report, stats, text
from .source import bundle_bytes, load, load_bundle, write, zip_bytes
from .verify import roundtrip


def _open(path):
    """A .zx bundle or a package (directory / zip) -> Graph."""
    if path.endswith(".zx"):
        return load_bundle(path)
    name, files, root = load(path)
    return decompile(files, name, root)


def _save(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def _write_lean(base, doc):
    _save(base + ".leanui.json", json.dumps(doc, indent=1, ensure_ascii=False).encode("utf-8"))
    _save(base + ".lean", lean.lean_source(doc).encode("utf-8"))


def _print_obligations(doc):
    found = lean.obligations(doc)
    print("  obligations   %d proved, %d open" % (sum(o["proved"] for o in found), sum(not o["proved"] for o in found)))
    for o in found:
        print("    %-6s %s" % ("proved" if o["proved"] else "OPEN", o["name"]))


def _write_veyndo(base, g, plan=None, app=None):
    """<base>.veyndo/manifest.json and <base>.veyndo-plan.json -> (manifest, steps, rule violations)"""
    manifest, steps = veyndo.convert(g, plan, app)
    errors = veyndo.validate(manifest)
    for path, data in veyndo.package(manifest).items():
        _save(os.path.join(base + ".veyndo", path), data)
    _save(base + ".veyndo-plan.json", json.dumps(
        {"app": manifest["id"], "summary": veyndo.summarise(steps), "ruleViolations": errors, "steps": steps},
        indent=2, ensure_ascii=False).encode("utf-8"))
    return manifest, steps, errors


def _print_veyndo(manifest, steps, errors):
    counts = veyndo.summarise(steps)
    print("  veyndo        %s %s, runtime %s: %s" % (manifest["id"], manifest["version"], manifest["runtime"], ", ".join(
        "%d %s" % (counts[v], v) for v in ("auto", "partial", "remote", "manual", "blocked", "dropped") if counts.get(v))))
    print("  veyndo rules  %s" % ("passed" if not errors else "%d violation(s)" % len(errors)))
    for err in errors:
        print("    " + err)


def cmd_veyndo(a):
    g = _open(a.source)
    base = os.path.join(a.out, g.meta.get("name") or "extension")
    manifest, steps, errors = _write_veyndo(base, g)
    print(text(g))
    _print_veyndo(manifest, steps, errors)
    for st in steps:
        print("    %-8s %-46s %s" % (st["verdict"], st["node"].split(":", 1)[-1].split("\\")[-1][:46], st["into"]))
    print("  written       %s.veyndo/manifest.json, %s.veyndo-plan.json" % (base, base))
    return 1 if errors else 0


def cmd_check(a):
    if a.source.endswith(".lean"):
        with open(a.source, "rb") as fh:
            source = fh.read().decode("utf-8")
    else:
        source = lean.lean_source(lean.specgraph(_open(a.source))[0])
    result = lean.kernel_check(source)
    if result is None:
        print("No Lean 4 found (looked in $ZX_LEAN, PATH, ~/.elan/bin, ./.lean/*/bin).\n"
              "Install it with elan: https://lean-lang.org/install/", file=sys.stderr)
        return 3
    for line in result["errors"]:
        print("  " + line)
    print("  %s by %s; %d open obligation(s)" % ("accepted" if result["ok"] else "REJECTED", result["version"] or "Lean",
                                                 result["open"]))
    return 0 if result["ok"] else 1


def cmd_lean(a):
    g = _open(a.source)
    doc, _ = lean.specgraph(g)
    base = os.path.join(a.out, g.meta.get("name") or "extension")
    _write_lean(base, doc)
    print(text(g))
    _print_obligations(doc)
    print("  written       %s.{leanui.json,lean}" % base)
    return 0


def cmd_apply(a):
    g = load_bundle(a.bundle)
    with open(a.document, "rb") as fh:
        raw = fh.read().decode("utf-8")
    try:
        result = apply(g, json.loads(raw) if a.document.endswith(".json") else raw)
    except lean.LeanSyntax as e:
        print("error  %s" % e, file=sys.stderr)
        return 2
    for what, ref, detail in result["log"]:
        print("  %-8s %s  %s" % (what, ref, detail))
    if not result["log"]:
        print("  no changes")
    name = g.meta.get("name") or "extension"
    base = os.path.join(a.out, name)
    _save(base + ".zx", bundle_bytes(g))
    _save(base + ".zip", zip_bytes(compile_graph(g), g.meta.get("archiveRoot", "")))
    app = result["app"]
    if app is not g:
        _save(base + ".cloud-app.zip", zip_bytes(compile_graph(app), app.meta["name"]))
        _save(base + ".backend-contract.json",
              json.dumps(result["contract"], indent=2, ensure_ascii=False).encode("utf-8"))
    _write_lean(base, result["document"])
    _print_veyndo(*_write_veyndo(base, g, result["plan"], app))
    for d in app.diagnostics:
        if d["level"] == "error":
            print("  error    %s  %s" % (d["code"], d["message"]))
    _print_obligations(result["document"])
    print("  written       %s.{zx,zip,leanui.json,lean}" % base)
    return 0


def cmd_recompile(a):
    name, files, root = load(a.source)
    proof, g = roundtrip(files, name, root)
    app, plan, contract = project(g, a.backend)
    base = os.path.join(a.out, g.meta.get("name") or name)
    _save(base + ".zx", bundle_bytes(g))
    _save(base + ".roundtrip.zip", zip_bytes(compile_graph(g), root))
    _save(base + ".cloud-app.zip", zip_bytes(compile_graph(app), app.meta["name"]))
    if app is not g:
        _save(base + ".cloud-app.zx", bundle_bytes(app))
        _save(base + ".backend-contract.json", json.dumps(contract, indent=2, ensure_ascii=False).encode("utf-8"))
    doc, _ = lean.specgraph(g, plan, app)
    _write_lean(base, doc)
    as_veyndo = _write_veyndo(base, g, plan, app)
    _save(base + ".report.html", html_report(g, proof, plan, contract, lean.obligations(doc), as_veyndo))
    _save(base + ".report.json", json.dumps(
        {"meta": g.meta, "stats": stats(g), "proof": proof, "placement": summarise(plan), "plan": plan,
         "diagnostics": g.diagnostics, "surface": g.surface()}, indent=2, ensure_ascii=False).encode("utf-8"))
    print(text(g, proof, plan))
    _print_obligations(doc)
    _print_veyndo(*as_veyndo)
    print("  written       %s.{zx,leanui.json,lean,roundtrip.zip,cloud-app.zip,veyndo/manifest.json,report.html,"
          "report.json}" % base)
    return 0 if proof["identical"] and proof["modelComplete"] else 1


def cmd_decompile(a):
    g = _open(a.source)
    out = a.out or (g.meta.get("name") or "extension") + ".zx"
    _save(out, bundle_bytes(g))
    print(text(g))
    print("  written       " + out)
    return 0


def cmd_compile(a):
    g = load_bundle(a.bundle)
    root = g.meta.get("archiveRoot", "")
    if a.target == "veyndo":
        manifest, _ = veyndo.convert(g)
        errors = veyndo.validate(manifest)
        write(a.out, veyndo.package(manifest), manifest["id"] if a.out.endswith(".zip") else "")
        for err in errors:
            print("error  VEYNDO_RULE  %s" % err, file=sys.stderr)
        print("manifest.json -> %s" % a.out)
        return 1 if errors and a.strict else 0
    if a.target == "cloud":
        g, plan, _ = project(g, a.backend)
        root = g.meta["name"]
    files = compile_graph(g)
    write(a.out, files, root if a.out.endswith(".zip") else "")
    errors = [d for d in g.diagnostics if d["level"] == "error"]
    for d in errors:
        print("error  %s  %s" % (d["code"], d["message"]), file=sys.stderr)
    print("%d files -> %s" % (len(files), a.out))
    return 1 if errors and a.strict else 0


def cmd_verify(a):
    name, files, root = load(a.source)
    proof, g = roundtrip(files, name, root)
    print(text(g, proof))
    return 0 if proof["identical"] and proof["modelComplete"] else 1


def cmd_inspect(a):
    g = _open(a.source)
    if a.json:
        print(json.dumps(g.to_json(), indent=1, ensure_ascii=False))
        return 0
    print(text(g))
    for n in g.nodes.values():
        print("  [%-11s] %-24s %s" % (n.tier, n.kind, n.id.split(":", 1)[-1]))
        if a.effects and n.effects:
            print("  %s%s" % (" " * 15, ", ".join(n.effects)))
    return 0


def cmd_surface(a):
    for kind, names in _open(a.source).surface().items():
        print("%s (%d)" % (kind, len(names)))
        for name in names:
            print("  " + name)
    return 0


def cmd_conflicts(a):
    found = conflicts(_open(a.a), _open(a.b))
    for c in found:
        print("%-5s %s '%s'\n      %s\n      %s" % (c["severity"], c["what"], c["name"], c["a"], c["b"]))
    print("%d shared claim(s)" % len(found))
    return 1 if any(c["severity"] == "hard" for c in found) else 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="zx", description="ZX - universal extension graph for Shopware")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("recompile", help="decompile, prove the round trip, project to a cloud app, report")
    s.add_argument("source")
    s.add_argument("-o", "--out", default="zx-out")
    s.add_argument("--backend", default="https://app-backend.invalid", help="base URL of the app backend")
    s.set_defaults(fn=cmd_recompile)

    s = sub.add_parser("decompile", help="package -> .zx bundle")
    s.add_argument("source")
    s.add_argument("-o", "--out")
    s.set_defaults(fn=cmd_decompile)

    s = sub.add_parser("compile", help=".zx bundle -> package")
    s.add_argument("bundle")
    s.add_argument("-o", "--out", required=True, help="a .zip file or a directory")
    s.add_argument("--target", choices=("origin", "cloud", "veyndo"), default="origin")
    s.add_argument("--backend", default="https://app-backend.invalid")
    s.add_argument("--strict", action="store_true", help="fail when the graph has errors")
    s.set_defaults(fn=cmd_compile)

    s = sub.add_parser("lean", help="package or bundle -> LeanUI SpecGraph and Lean 4 module")
    s.add_argument("source")
    s.add_argument("-o", "--out", default="zx-out")
    s.set_defaults(fn=cmd_lean)

    s = sub.add_parser("apply", help="edited Lean document + bundle -> updated bundle and packages")
    s.add_argument("bundle")
    s.add_argument("document", help="a .leanui.json or a .lean file")
    s.add_argument("-o", "--out", default="zx-out")
    s.set_defaults(fn=cmd_apply)

    s = sub.add_parser("veyndo", help="package or bundle -> Veyndo app package (manifest.json) and its plan")
    s.add_argument("source")
    s.add_argument("-o", "--out", default="zx-out")
    s.set_defaults(fn=cmd_veyndo)

    s = sub.add_parser("check", help="let a local Lean 4 check a .lean document (or the document of a package)")
    s.add_argument("source")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("verify", help="prove that a package survives the round trip")
    s.add_argument("source")
    s.set_defaults(fn=cmd_verify)

    s = sub.add_parser("inspect", help="show the capabilities of a package or bundle")
    s.add_argument("source")
    s.add_argument("--effects", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_inspect)

    s = sub.add_parser("surface", help="list the platform symbols an extension depends on")
    s.add_argument("source")
    s.set_defaults(fn=cmd_surface)

    s = sub.add_parser("conflicts", help="find claims two extensions both make")
    s.add_argument("a")
    s.add_argument("b")
    s.set_defaults(fn=cmd_conflicts)

    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help()
        return 2
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
