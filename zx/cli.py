"""Command line: python3 -m zx <command>"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys

from . import __version__, audit, backend, host, lean, logic, magento, veyndo, woo
from . import shopware as sw
from .apply import apply
from .cloud import project, summarise
from .compile import compile_graph
from .decompile import decompile
from .report import conflicts, html_report, stats, text
from .source import bundle_bytes, load, load_bundle, prune, write, zip_bytes
from .verify import roundtrip


def _load(path):
    """-> (name, files, root) of a package. A WooCommerce extension is read as the Shopware plugin that
    carries it (zx/woo.py), a Magento 2 module as the one that carries that (zx/magento.py): from there it
    is a plugin like any."""
    name, files, root = load(path)
    if woo.is_woocommerce(files):
        name, files, _ = woo.bridge(files, name)
    elif magento.is_magento(files):
        name, files, _ = magento.bridge(files, name)
    return name, files, root


def _decompile(files, name, root):
    g = decompile(files, name, root)
    from . import port
    m = port.manifest(files)
    for ext in (m or {}).get("extensions", []):
        if ext["platform"] == "woocommerce":
            _woo_diagnostics(g, port.report(files, ext))
        elif ext["platform"] == "magento2":
            _magento_diagnostics(g, port.report(files, ext))
    if m:
        g.meta["port"] = {"schema": m["schema"], "extensions": [{k: e.get(k) for k in ("id", "platform", "places")} for e in m["extensions"]]}
    return g


def _woo_diagnostics(g, info):
    g.meta["wordpressReach"] = info.get("reach")
    where = "port/wordpress/wp-content/plugins/%s/" % info.get("slug", "")
    for h in info["hooks"]:
        if not h["carried"]:
            g.diag("warning", "WOO_HOOK_NOT_CARRIED", "%s (%s): %s" % (h["hook"], h["at"], h["note"]), file=where + h["at"].split(":")[0])
    # in code the host may run: defined to end the hook with Zx\Wp\Unsupported when called (wordpress/runtime/missing.php)
    for n, at in sorted(info["missingFunctions"].items()):
        g.diag("warning", "WOO_RUNTIME_MISSING", "%s() is called (%s) and the WordPress runtime does not provide it: if it is reached, the hook ends as its failure mode says" % (n, at), file=where + at.split(":")[0])
    for n, at in sorted(info["missingClasses"].items()):
        g.diag("warning", "WOO_RUNTIME_MISSING", "class %s is used (%s) and the WordPress runtime does not provide it: if it is reached, the hook ends as its failure mode says" % (n, at), file=where + at.split(":")[0])


def _magento_diagnostics(g, info):
    where = "port/magento/%s/module/" % info.get("module", "")
    g.meta["magentoPlaces"] = info.get("carried")
    for n in info["notCarried"]:
        g.diag("warning", "MAGENTO_NOT_CARRIED", "%s %s%s: %s" % (n["kind"], n["name"], " (%s)" % n["class"] if n.get("class") else "", n["why"]),
               file=where + "etc/")
    for n, at in sorted(info["missingClasses"].items()):
        g.diag("warning", "MAGENTO_RUNTIME_MISSING", "class %s is used (%s) and the Magento runtime does not provide it: if it is called, the hook ends as its failure mode says" % (n, at),
               file=where + at)


def _open(path):
    """A .zx bundle or a package (directory / zip) -> Graph."""
    if path.endswith(".zx"):
        return load_bundle(path)
    name, files, root = _load(path)
    return _decompile(files, name, root)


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


def _write_backend(base, g, app, plan, contract, force=False):
    """<base>.backend/: the service the app's URLs point to. -> number of endpoints (0: nothing written)"""
    count = len(backend.endpoints(app)[1])
    if not count:
        return 0
    files = backend.generate(app, contract if app is not g else None, plan, g if app is not g else None)
    for path, data in files.items():
        full = os.path.join(base + ".backend", path)
        if path == "handlers.py" and os.path.exists(full) and not force:
            continue                    # handlers.py is the developer's file once it exists
        _save(full, data)
    return count


DEFAULT_BACKEND = "https://app-backend.invalid"


def _shopware(app):
    """Shopware's own rules for the app package. -> (xsd results or None, errors, warnings)"""
    xsd = sw.check_xsd(compile_graph(app))
    return (xsd, [d for d in app.diagnostics if d["level"] == "error"],
            [d for d in app.diagnostics if d["level"] == "warning"])


def _print_shopware(app, verbose=False):
    xsd, errors, warnings = _shopware(app)
    if xsd is None:
        print("  shopware xsd  not checked (xmllint not found)")
    else:
        bad = [x for x in xsd if x["errors"]]
        print("  shopware xsd  %d file(s) checked against %s: %s" % (
            len(xsd), sw.version(), "valid" if not bad else "%d INVALID" % len(bad)))
        for x in bad:
            for line in x["errors"][:5]:
                print("    " + line)
    print("  shopware rules  %d error(s), %d warning(s)" % (len(errors), len(warnings)))
    for d in errors + (warnings if verbose else []):
        print("    %-7s %-22s %s" % (d["level"], d["code"], d["message"]))
    return not errors and not (xsd and any(x["errors"] for x in xsd))


def cmd_backend(a):
    g = _open(a.source)
    app, plan, contract = project(g, a.backend)
    base = os.path.join(a.out, g.meta.get("name") or "extension")
    count = _write_backend(base, g, app, plan, contract, a.force)
    print(text(g))
    if not count:
        print("  backend       the app declares no URL; it needs no backend")
        return 0
    registration, eps = backend.endpoints(app)
    for ep in eps:
        print("    %-24s %-34s %s" % (ep["type"], ep["path"], ep["fn"]))
    print("  backend       %d endpoint(s), registration %s" % (count, registration or "none"))
    print("  written       %s.backend/ (run: python3 selftest.py)" % base)
    if app is g and a.backend != DEFAULT_BACKEND:
        # An app keeps its vendor's URLs. With --backend, also write it pointing at this backend.
        moved = backend.rehost(app, a.backend, a.dev_secret)
        _save(base + ".rehosted-app.zip", zip_bytes(compile_graph(app), app.meta.get("name") or "App"))
        print("  rehosted      %d URL(s) now point to %s: %s.rehosted-app.zip" % (moved, a.backend, base))
    elif a.backend != DEFAULT_BACKEND:
        # A plugin's app is built for the backend it is given. Write it too: the two belong together.
        if a.dev_secret:
            backend.rehost(app, a.backend, a.dev_secret)
        _save(base + ".cloud-app.zip", zip_bytes(compile_graph(app), app.meta["name"]))
        print("  app           built for %s: %s.cloud-app.zip" % (a.backend, base))
    return 0


def cmd_host(a):
    g = _open(a.source)
    if g.meta.get("origin") != "shopware-plugin":
        print("error  a host runs a plugin's PHP; %s is an app (use: zx backend)" % (g.meta.get("name") or a.source), file=sys.stderr)
        return 2
    if "frontend.gateway.context" not in (sw.symbols().get("routes") or []):
        # The only synchronous, signed way from a storefront request to an app's server with cart and context.
        print("error  %s has no context gateway (it came with Shopware 6.7.1); a storefront request cannot reach "
              "the host there" % sw.version(), file=sys.stderr)
        return 2
    try:
        found = logic.build(g, _open_files(a.source)[1])
    except logic.AnalyzerMissing as e:
        found, missing = None, e
    # a shop service that acts for someone runs only for an app that has the privilege the Admin API asks for the same
    grants = list(a.grant or ()) + host.service_privileges((found or {}).get("services")) + host.event_privileges(found)
    app_files, host_files, plan, info = host.build(g, a.url, a.dev_secret, grants, a.admin_url)
    base = os.path.join(a.out, info["app"])
    if found is not None and (found["hooks"] or found.get("services")):
        # the app carries its bus hooks: the shop's ZxBus plugin finds them when the app is installed
        app_files["Resources/zx-bus.json"] = json.dumps({"app": info["app"], "url": a.url.rstrip("/"), "hooks": found["hooks"], "services": found.get("services", [])},
                                                        indent=1, ensure_ascii=False).encode("utf-8")
    # the plan, settled for the host, and the document that states it: what the host carries is not work to do
    plan, hosted = host.settle(g, plan, found, info)
    doc, _ = lean.specgraph(g, plan, decompile(dict(app_files), info["app"], ""), hosted)
    write(base + ".host", host_files)
    write(base + ".host-app", app_files)
    # what an earlier run generated and this one does not must go: the shop would install a stale script
    stale = prune(base + ".host-app", app_files) + prune(base + ".host", host_files, ("runtime", "plugin", "public"))
    _save(base + ".host-app.zip", zip_bytes(app_files, info["app"]))
    _save(base + ".host-plan.json", json.dumps({"plan": plan, "routes": info["routes"], "entities": info["entities"],
                                                "ticket": info["ticket"]}, indent=1).encode("utf-8"))
    print(text(g))
    for r in info["routes"]:
        print("    %-44s %-8s %-34s -> /storefront/script/%s" % (r["name"], "|".join(r["methods"]) or "ANY", r["path"], r["hook"]))
    print("  host          %d file(s): the plugin's PHP unchanged and the runtime that links it to a shop" % len(host_files))
    print("  bridge        %d storefront route(s) through the context gateway, ticket entity %s" % (len(info["routes"]), info["ticket"]))
    for kind in ("remote", "partial", "manual", "blocked"):
        rows = [p for p in plan if p["verdict"] == kind]
        if rows:
            print("  %-13s %d" % (kind, len(rows)))
    for d in info["diagnostics"]:
        print("    %-7s %-22s %s" % (d["level"], d["code"], d["message"]))
    xsd = sw.check_xsd(app_files)
    for r in xsd or []:
        for e in r["errors"]:
            print("    xsd     %-22s %s" % (r["file"], e))
    if xsd is not None and not any(r["errors"] for r in xsd):
        print("  schemas       %d file(s) valid against Shopware %s" % (len(xsd), sw.version()))
    if found is None:
        print("  bus           not written: %s" % missing)
    else:
        _save(base + ".logic.json", json.dumps(found, indent=1, ensure_ascii=False).encode("utf-8"))
        _save(base + ".bus.json", json.dumps({"app": info["app"], "url": a.url.rstrip("/"), "hooks": found["hooks"], "services": found.get("services", [])},
                                              indent=1, ensure_ascii=False).encode("utf-8"))
        for hk in found["hooks"]:
            print("  bus hook      %s at priority %s, fail-%s: %s" % (hk["hook"], hk["priority"], hk["failure"], hk["service"]))
        for u in found["unserved"]:
            if not u.get("servedBy"):
                print("  no bus hook   %s (%s)" % (u["hook"], u["handler"].split(":", 1)[1]))
    _write_lean(base, doc)
    _print_obligations(doc)
    print("  written       %s.host/  %s.host-app/  %s.host-app.zip  %s.{lean,leanui.json}" % (base, base, base, base))
    if stale:
        print("  removed       %d file(s) of an earlier run that are not generated any more" % len(stale))
    print("  next          in %s.host: php runtime/bin/zx link" % base)
    return 1 if any(d["level"] == "error" for d in info["diagnostics"]) else 0


def cmd_lint(a):
    g = _open(a.source)
    app, plan, _ = project(g, a.backend)
    print(text(g))
    if app is not g:
        print("  as an app:")
    ok = _print_shopware(app, True)
    for d in app.diagnostics:
        if d["level"] == "info":
            print("    %-7s %-22s %s" % (d["level"], d["code"], d["message"]))
    return 0 if ok else 1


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


def cmd_woo(a):
    name, files, _ = load(a.source)
    if not woo.is_woocommerce(files):
        print("error  %s is no WooCommerce extension (no PHP file with a Plugin Name header that uses WooCommerce)" % a.source, file=sys.stderr)
        return 2
    name, out, info = woo.bridge(files, name)
    print("\n".join(woo.report(info)))
    base = os.path.join(a.out, name)
    write(base, out)
    print("  written       %s/  (a Shopware plugin: the extension in port/wordpress/wp-content/plugins/%s/, unchanged)" % (base, info["slug"]))
    print("  next          zx host %s --url <host address>  (or zx host %s directly)" % (base, a.source))
    return 0


def cmd_magento(a):
    name, files, _ = load(a.source)
    if not magento.is_magento(files):
        print("error  %s is no Magento 2 module (no registration.php with etc/module.xml)" % a.source, file=sys.stderr)
        return 2
    name, out, info = magento.bridge(files, name)
    print("\n".join(magento.report(info)))
    if a.app or not info["carried"]:
        name, out = magento.settings_app(files)
        base = os.path.join(a.out, name)
        write(base, out)
        print("  written       %s/  (a Shopware app of its settings: %s)" % (base, "none of its code has a place in the shop" if not info["carried"] else "--app"))
        return 0
    base = os.path.join(a.out, name)
    write(base, out)
    print("  written       %s/  (a Shopware plugin: the module in port/magento/%s/module/, unchanged)" % (base, info["module"]))
    print("  next          zx host %s --url <host address>  (or zx host %s directly)" % (base, a.source))
    return 0


def cmd_bundle(a):
    """Several extensions of any carried platform -> one Shopware plugin (zx/port.py): one host for all of them."""
    from . import platforms
    packages = []
    for src in a.sources:
        name, files, _ = load(src)
        packages.append((name, files))
    try:
        name, out = platforms.bundle(packages, a.name, a.title)
    except (ValueError, NotImplementedError) as e:
        print("error  %s" % e, file=sys.stderr)
        return 2
    from . import port
    m = port.manifest(out)
    for e in m["extensions"]:
        print("  %-11s %-40s %s" % (e["platform"], e["id"][:40], ", ".join(e["places"]) or "settings only"))
    base = os.path.join(a.out, name)
    write(base, out)
    print("  written       %s/  (one Shopware plugin, %d extensions, schema %s)" % (base, len(m["extensions"]), m["schema"]))
    print("  next          zx host %s --url <host address>" % base)
    return 0


def cmd_describe(a):
    """A package of any platform in the port schema (transcend.port/1)."""
    from . import platforms, port
    name, files, _ = load(a.source)
    p = platforms.detect(files)
    if p is None:
        print("error  %s: no platform of TRANSCEND reads it" % a.source, file=sys.stderr)
        return 2
    with contextlib.redirect_stdout(io.StringIO()):
        d = p.descriptor(files, name)
    problems = port.validate(d)
    print(json.dumps(d, indent=1, ensure_ascii=False))
    for x in problems:
        print("invalid  %s" % x, file=sys.stderr)
    return 1 if problems else 0


def audit_package(path, out=None, kernel=False):
    """Review one package: findings, what it does, its settings, the Lean statements. -> report"""
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        name, files, root = load(path)
    kind = "woocommerce" if woo.is_woocommerce(files) else "magento" if magento.is_magento(files) else "app" if "manifest.xml" in files else "plugin"
    reach = woo.reach_of(files)[0] if kind == "woocommerce" else None
    review = audit.review(files, kind, reach)
    with contextlib.redirect_stdout(io.StringIO()):
        g = _open(path)
    doc, _ = lean.specgraph(g)
    audit.lean_section(doc, review["findings"], lean._nid)
    name = g.meta.get("name") or name
    report = {"name": name, "kind": kind, "source": os.path.basename(os.path.normpath(path)),
              "about": audit.describe(g, kind, files), "findings": review["findings"], "stats": review["stats"],
              "counts": audit.counts(review["findings"]), "countsAll": audit.counts(review["findings"], False),
              "statements": [{"name": n["name"], "statement": n["statement"], "proved": n["proved"], "text": n["text"]}
                             for n in lean.obligations(doc)]}
    if kernel:
        checked = lean.kernel_check(lean.lean_source(doc))
        report["kernel"] = None if checked is None else {k: checked[k] for k in ("ok", "version", "open", "errors")}
    if out:
        base = os.path.join(out, name)
        _write_lean(base, doc)
        _save(base + ".audit.json", json.dumps(report, indent=1, ensure_ascii=False).encode("utf-8"))
    return report


def cmd_audit(a):
    worst = 0
    for path in a.sources:
        r = audit_package(path, a.out, a.kernel)
        c = r["counts"]
        print("%-40s %-11s high %d  medium %d  low %d   statements %d/%d proved%s" % (
            r["name"][:40], r["kind"], c["high"], c["medium"], c["low"],
            sum(s["proved"] for s in r["statements"]), len(r["statements"]),
            "" if not r.get("kernel") else "  (Lean %s)" % ("accepted" if r["kernel"]["ok"] else "REJECTED")))
        for f in r["findings"]:
            if f["severity"] != "low" or a.verbose:
                print("    %-6s %s:%d  %s%s" % (f["severity"], f["file"], f["line"], f["title"],
                                             "" if f.get("reached", True) else "  (not reached in the shop)"))
        worst = max(worst, 1 if c["high"] else 0)
    if a.out:
        print("  written       %s/<name>.{audit.json,leanui.json,lean}" % a.out)
    return worst


def cmd_carts(a):
    from . import carts
    shop = carts.Shop(a.shop, a.key, a.host_header)
    print("carts against %s (seed %d, %d scenarios)" % (a.shop, a.seed, a.n))
    report = carts.run(shop, a.n, a.seed, log=print)
    text = carts.lean(report)
    if a.kernel:
        checked = lean.kernel_check(text)
        report["kernel"] = None if checked is None else {k: checked[k] for k in ("ok", "version", "open", "errors")}
    for r in report["rules"]:
        print("  %-20s %s" % (r["name"], "kept" if not r["violations"] else "%d violation(s)" % r["violations"]))
    print("  added by extensions  %s" % (", ".join("%s (%d)" % kv for kv in report["added"].items()) or "nothing"))
    print("  cart errors          %s" % (", ".join("%s (%d)" % kv for kv in report["errors"].items()) or "none"))
    print("  cart read            median %s ms, p95 %s ms" % (report["latency"]["median"], report["latency"]["p95"]))
    if report.get("kernel"):
        print("  lean          %s (%s)" % ("accepted" if report["kernel"]["ok"] else "REJECTED", report["kernel"]["version"]))
    if a.out:
        _save(os.path.join(a.out, "carts.json"), json.dumps(report, indent=1, ensure_ascii=False).encode("utf-8"))
        _save(os.path.join(a.out, "ShopCarts.lean"), text.encode("utf-8"))
        print("  written       %s/{carts.json,ShopCarts.lean}" % a.out)
    return 1 if any(s["violations"] for s in report["scenarios"]) else 0


def cmd_studio(a):
    if a.export:
        from . import workbench
        work = a.work or os.path.join(workbench.ROOT, "zx-out", "studio")
        items = [i for i in workbench.library(work) if (not a.only and not a.group) or i["name"] in a.only
                 or i["group"] in a.group]
        records = []
        if a.bus_log:
            with open(a.bus_log, encoding="utf-8") as fh:
                records = [json.loads(l) for l in fh if l.strip()]
        lib, left = workbench.export(items, work, a.export, redact=True, records=records)
        print("  written       %s/  (%d extensions%s)" % (a.export, len(lib), ", %d left out until their vendors are told" % len(left) if left else ""))
        return 0
    if not a.folder:
        from . import workbench
        return workbench.serve(a.port, a.work, a.open)
    from . import studioapp
    reports, carts = studioapp.collect(a.folder)
    withheld = 0
    if a.redact:
        reports, withheld = studioapp.redact(reports)
    _save(a.out, studioapp.page(reports, carts, withheld=withheld).encode("utf-8"))
    print("  written       %s  (%d extensions%s%s)" % (a.out, len(reports), ", %d carts" % len(carts["scenarios"]) if carts else "",
                                                     ", %d left out until their vendors are told" % withheld if withheld else ""))
    return 0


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
    _write_backend(base, g, app, result["plan"], result["contract"])
    _print_shopware(app)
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
    endpoints = _write_backend(base, g, app, plan, contract)
    xsd, errors, warnings = _shopware(app)
    checked = {"version": sw.version(), "xsd": xsd, "findings": [d for d in app.diagnostics if d["level"] != "info"]}
    _save(base + ".report.html", html_report(g, proof, plan, contract, lean.obligations(doc), as_veyndo, checked,
                                             backend.endpoints(app)))
    _save(base + ".report.json", json.dumps(
        {"meta": g.meta, "stats": stats(g), "proof": proof, "placement": summarise(plan), "plan": plan,
         "diagnostics": g.diagnostics, "surface": g.surface(), "shopware": checked,
         "backend": [dict((k, ep[k]) for k in ("type", "name", "path", "fn")) for ep in backend.endpoints(app)[1]]},
        indent=2, ensure_ascii=False).encode("utf-8"))
    print(text(g, proof, plan))
    _print_obligations(doc)
    _print_veyndo(*as_veyndo)
    _print_shopware(app)
    if endpoints:
        print("  backend       %d endpoint(s) in %s.backend/" % (endpoints, base))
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


def _open_files(path):
    """-> (graph, package files) for a package or a .zx bundle."""
    if path.endswith(".zx"):
        g = load_bundle(path)
        return g, compile_graph(g)
    name, files, root = _load(path)
    return _decompile(files, name, root), files


def cmd_logic(a):
    g, files = _open_files(a.source)
    if g.meta.get("origin") != "shopware-plugin":
        print("error  %s is not a plugin: an app has no PHP to analyse" % a.source, file=sys.stderr)
        return 2
    try:
        found = logic.build(g, files)
    except logic.AnalyzerMissing as e:
        print("error  %s" % e, file=sys.stderr)
        return 3
    if a.trace:
        with open(a.trace, encoding="utf-8") as fh:
            records = [json.loads(line) for line in fh if line.strip()]
        logic.merge_trace(found, records)
    base = os.path.join(a.out, g.meta["name"])
    _save(base + ".logic.json", json.dumps(found, indent=1, ensure_ascii=False).encode("utf-8"))
    if a.json:
        print(json.dumps(found, indent=1, ensure_ascii=False))
        return 0
    s = logic.summary(found)
    print("%s: %d entry points (%d sync, %d async), %d bus hooks, %d sync places without a hook, %d findings" % (
        g.meta["name"], s["handlers"], s["sync"], s["async"], s["hooks"], s["unserved"], s["findings"]))
    for h in found["handlers"]:
        print("  [%-5s] %-14s %s::%s%s" % (h["timing"], h["kind"], h["class"].rsplit("\\", 1)[-1], h["method"],
                                         "  (%s)" % h["event"] if h.get("event") else ""))
        for label, facts in (("read", h["reads"]), ("write", h["writes"])):
            shown = []
            for f in facts:
                line = logic._trace_key(f)
                if f.get("fields"):
                    line += "  fields " + ",".join(f["fields"])
                if f.get("what") == "cart" and f.get("op") == "add" and (f.get("lineItemType") or f.get("priceDefinition")):
                    line += "  %s line item, %s" % (f.get("lineItemType") or "?", f.get("priceDefinition") or "price set directly")
                if line not in shown:
                    shown.append(line)
            for line in shown:
                print("            %-6s %s" % (label, line))
        for e in h["emits"] + h["net"]:
            print("            emit   %s" % (e.get("event") or e.get("message") or ("http " + (e.get("host") or "(host known at runtime)"))))
        if h.get("evidence"):
            ev = h["evidence"]
            print("            trace  %d calls, unseen statically: %s, not exercised: %s" % (
                ev["calls"], ", ".join(ev["unseenStatically"]) or "none", ", ".join(ev["notExercised"]) or "none"))
    for hk in found["hooks"]:
        where = hk.get("event") or hk.get("decorates") or ""
        print("  hook   %-16s %s  priority %s  fail-%s%s  %s" % (
            hk["hook"], where, hk["priority"], hk["failure"], "  money" if hk.get("money") else "",
            ",".join(hk.get("methods") or []) or hk["service"]))
    for u in found["unserved"]:
        print("  %-6s %s  %s" % ("served" if u.get("servedBy") else "open", u["hook"], u.get("servedBy") or u["reason"]))
    for f in found["findings"]:
        print("  finding %s %s" % (f["code"], f.get("at") or f.get("fact") or ""))
    print("  wrote %s.logic.json" % base)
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
    from . import ucir
    ucir.register(sub)
    try:
        sw.default()
    except ValueError as e:                      # $ZX_SHOPWARE names a version that is not here
        print("error  %s" % e, file=sys.stderr)
        return 2
    target = "the Shopware version to check against: %s (default: %s; also $ZX_SHOPWARE)" % (
        ", ".join(sw.available()), sw.default())
    p.add_argument("--shopware", metavar="VERSION", help=target)

    s = sub.add_parser("recompile", help="decompile, prove the round trip, project to a cloud app, report")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("source")
    s.add_argument("-o", "--out", default="zx-out")
    s.add_argument("--backend", default=DEFAULT_BACKEND, help="base URL of the app backend")
    s.set_defaults(fn=cmd_recompile)

    s = sub.add_parser("decompile", help="package -> .zx bundle")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("source")
    s.add_argument("-o", "--out")
    s.set_defaults(fn=cmd_decompile)

    s = sub.add_parser("compile", help=".zx bundle -> package")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("bundle")
    s.add_argument("-o", "--out", required=True, help="a .zip file or a directory")
    s.add_argument("--target", choices=("origin", "cloud", "veyndo"), default="origin")
    s.add_argument("--backend", default=DEFAULT_BACKEND)
    s.add_argument("--strict", action="store_true", help="fail when the graph has errors")
    s.set_defaults(fn=cmd_compile)

    s = sub.add_parser("woo", help="WooCommerce extension -> the Shopware plugin that carries it (zx host reads one directly)")
    s.add_argument("source")
    s.add_argument("-o", "--out", default="zx-out")
    s.set_defaults(fn=cmd_woo)

    s = sub.add_parser("magento", help="Magento 2 module -> the Shopware plugin that carries it (zx host reads one directly)")
    s.add_argument("source")
    s.add_argument("-o", "--out", default="zx-out")
    s.add_argument("--app", action="store_true", help="the app of its settings only (also when none of its code has a place in the shop)")
    s.set_defaults(fn=cmd_magento)

    s = sub.add_parser("bundle", help="extensions of WooCommerce and Magento -> one Shopware plugin that carries all of them (one host)")
    s.add_argument("sources", nargs="+")
    s.add_argument("-o", "--out", default="zx-out")
    s.add_argument("--name", default=None, help="the plugin's name (default: Port + a hash of the extensions)")
    s.add_argument("--title", default=None)
    s.set_defaults(fn=cmd_bundle)

    s = sub.add_parser("describe", help="a package of any platform (Shopware, WooCommerce, Magento) in the port schema transcend.port/1")
    s.add_argument("source")
    s.set_defaults(fn=cmd_describe)

    s = sub.add_parser("audit", help="review packages for security and correctness: findings, Lean statements")
    s.add_argument("sources", nargs="+")
    s.add_argument("-o", "--out", default=None)
    s.add_argument("--kernel", action="store_true", help="let a local Lean 4 check each document")
    s.add_argument("-v", "--verbose", action="store_true", help="list low findings too")
    s.set_defaults(fn=cmd_audit)

    s = sub.add_parser("carts", help="generated carts against a running shop, checked against cart rules")
    s.add_argument("--shop", required=True, help="the shop's address, e.g. http://localhost:8180")
    s.add_argument("--key", required=True, help="a sales channel access key")
    s.add_argument("--host-header", default=None, help="Host header to send (a shop behind a proxy)")
    s.add_argument("-n", type=int, default=30, help="number of scenarios")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--kernel", action="store_true", help="let a local Lean 4 check the result")
    s.add_argument("-o", "--out", default=None)
    s.set_defaults(fn=cmd_carts)

    s = sub.add_parser("studio", help="TRANSCEND Studio: the workbench on this machine; with a folder of zx audit / "
                                      "zx carts results, the static review page instead")
    s.add_argument("folder", nargs="?", help="results of zx audit / zx carts: write the static page")
    s.add_argument("-o", "--out", default="studio.html")
    s.add_argument("--port", type=int, default=8740)
    s.add_argument("--work", default=None, help="the workbench's folder (default zx-out/studio)")
    s.add_argument("--open", action="store_true", help="open the workbench in the browser")
    s.add_argument("--export", metavar="DIR", help="write the workbench as a read-only static site (the published demo)")
    s.add_argument("--only", action="append", default=[], help="with --export: these extensions of the library (by name)")
    s.add_argument("--group", action="append", default=[], help="with --export: the extensions of these library groups")
    s.add_argument("--bus-log", help="with --export: bus log lines (JSONL) for the measured simulations")
    s.add_argument("--redact", action="store_true", help="leave out extensions with high or medium findings")
    s.set_defaults(fn=cmd_studio)

    s = sub.add_parser("lean", help="package or bundle -> LeanUI SpecGraph and Lean 4 module")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("source")
    s.add_argument("-o", "--out", default="zx-out")
    s.set_defaults(fn=cmd_lean)

    s = sub.add_parser("apply", help="edited Lean document + bundle -> updated bundle and packages")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("bundle")
    s.add_argument("document", help="a .leanui.json or a .lean file")
    s.add_argument("-o", "--out", default="zx-out")
    s.set_defaults(fn=cmd_apply)

    s = sub.add_parser("veyndo", help="package or bundle -> Veyndo app package (manifest.json) and its plan")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("source")
    s.add_argument("-o", "--out", default="zx-out")
    s.set_defaults(fn=cmd_veyndo)

    s = sub.add_parser("backend", help="package or bundle -> the service its URLs point to (protocol + stubs)")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("source")
    s.add_argument("-o", "--out", default="zx-out")
    s.add_argument("--backend", default=DEFAULT_BACKEND, help="base URL of the app backend")
    s.add_argument("--force", action="store_true", help="overwrite an existing handlers.py")
    s.add_argument("--dev-secret", metavar="SECRET", help="with --backend: write <secret> into the re-hosted "
                   "app, for installing it in a development shop")
    s.set_defaults(fn=cmd_backend)

    s = sub.add_parser("host", help="plugin -> a PHP service that runs its code unchanged, and the app that reaches it")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("source")
    s.add_argument("-o", "--out", default="zx-out")
    s.add_argument("--url", required=True, help="base URL the host will be reached at by the shop")
    s.add_argument("--dev-secret", metavar="SECRET", help="write <secret> into the app, for a development shop")
    s.add_argument("--admin-url", metavar="URL", help="the address a browser reaches the host at, when it is not "
                   "--url (a shop in a container reaches the host under another name than the browser does)")
    s.add_argument("--grant", action="append", metavar="ENTITY:OP", help="an extra permission the plugin's code "
                   "needs in the shop (repeatable), e.g. product:read")
    s.set_defaults(fn=cmd_host)

    s = sub.add_parser("lint", help="check a package or bundle against Shopware's schemas and install rules")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("source")
    s.add_argument("--backend", default=DEFAULT_BACKEND)
    s.set_defaults(fn=cmd_lint)

    s = sub.add_parser("check", help="let a local Lean 4 check a .lean document (or the document of a package)")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("source")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("verify", help="prove that a package survives the round trip")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("source")
    s.set_defaults(fn=cmd_verify)

    s = sub.add_parser("inspect", help="show the capabilities of a package or bundle")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("source")
    s.add_argument("--effects", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_inspect)

    s = sub.add_parser("logic", help="plugin -> what each entry point reads, writes and calls; the bus hooks it needs")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("source")
    s.add_argument("-o", "--out", default="zx-out")
    s.add_argument("--trace", metavar="FILE", help="ZxTrace records (JSON lines) to compare with")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_logic)

    s = sub.add_parser("surface", help="list the platform symbols an extension depends on")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("source")
    s.set_defaults(fn=cmd_surface)

    s = sub.add_parser("conflicts", help="find claims two extensions both make")
    s.add_argument("--shopware", metavar="VERSION", default=argparse.SUPPRESS, help=target)
    s.add_argument("a")
    s.add_argument("b")
    s.set_defaults(fn=cmd_conflicts)

    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help()
        return 2
    if getattr(a, "shopware", None):
        try:
            sw.use(a.shopware)
        except ValueError as e:
            print("error  %s" % e, file=sys.stderr)
            return 2
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
