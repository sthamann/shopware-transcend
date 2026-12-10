"""TRANSCEND Studio: the workbench. `zx studio` serves it on this machine (stdlib only, no build step).

Choose an extension from the library or upload a ZIP, and follow it through every stage:

  source         the package as it came, and the platform adapter that read it (zx/platforms.py)
  graph          the capability graph: every node, where it runs (tier), what it leans on
  communication  who talks to whom: shop trigger -> ZxBus hook -> the plugin's handler in the host -> the
                 data it reads and the changes it returns; asynchronous entry points (webhooks, messages)
  sandbox core   the host: the plugin's PHP unchanged, the runtime that links it, the plan per capability
  Lean           the document, its obligations, the kernel check; the review's findings as statements
  simulation     one bus call per hook, step by step, with the times measured in the lab when there are any
  shop           one-click install into the lab shop (zx/deploy.py), apps on and off, load profiles with
                 every request and every bus call live
  port           the extension's surfaces (settings, admin, storefront) in the neutral model, rendered for
                 Shopware and Veyndo
  agents         optional: Claude checks a finding or an open obligation (zx/agents.py); never applied

Results of the pipeline are cached per package digest in the work folder (zx-out/studio).
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import statistics
import threading
import time
import traceback
import urllib.parse
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, audit, host, lean, logic, platforms, veyndo, woo
from . import shopware as sw
from . import surfaces as S
from .ir import tree_digest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "studio_ui", "index.html")
STAGES = ("source", "graph", "logic", "host", "lean", "review", "surfaces", "veyndo")


# -- the library ---------------------------------------------------------------------
def _sid(path):
    return hashlib.sha1(os.path.abspath(path).encode("utf-8")).hexdigest()[:12]


def _is_package(path):
    if os.path.isfile(path):
        return path.endswith(".zip")
    names = set(os.listdir(path))
    return bool(names & {"composer.json", "manifest.xml", "registration.php"}) or any(
        n.endswith(".php") and os.path.isfile(os.path.join(path, n)) for n in names)


def library(work):
    """-> [{id, name, path, group}]: the repository's fixtures, the folders in ZX_LIBRARY, the uploads."""
    groups = [("Fixtures", os.path.join(ROOT, "tests", "fixtures"))]
    for d in filter(None, os.environ.get("ZX_LIBRARY", "").split(os.pathsep)):
        groups.append((os.path.basename(os.path.normpath(d)), d))
    groups.append(("Uploads", os.path.join(work, "uploads")))
    out, seen = [], set()

    def add(group, path):
        real = os.path.realpath(path)
        if real in seen:
            return
        seen.add(real)
        out.append({"id": _sid(path), "name": os.path.basename(os.path.normpath(path)).replace(".zip", ""), "path": path, "group": group})

    for group, base in groups:
        if not os.path.isdir(base):
            continue
        for entry in sorted(os.listdir(base)):
            p = os.path.join(base, entry)
            if entry.startswith("."):
                continue
            if os.path.isdir(p) and not _is_package(p):
                # a folder of packages (tests/fixtures/woocommerce/...)
                for sub in sorted(os.listdir(p)):
                    q = os.path.join(p, sub)
                    if not sub.startswith(".") and (os.path.isdir(q) or q.endswith(".zip")) and _is_package(q):
                        add(group + " / " + entry, q)
            elif _is_package(p):
                add(group, p)
    return out


def unpack_upload(data, filename, work):
    """A ZIP the user sent -> its folder under uploads/. Paths are checked; nothing in it is run."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.basename(filename or "upload.zip")).rsplit(".zip", 1)[0] or "upload"
    dest = os.path.join(work, "uploads", stem)
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if not n.endswith("/") and not n.startswith("__MACOSX/")]
        if len(names) > 20000 or sum(i.file_size for i in z.infolist()) > 400 * 1024 * 1024:
            raise ValueError("the archive is too large (more than 20000 files or 400 MB)")
        for n in names:
            target = os.path.realpath(os.path.join(dest, n))
            if not target.startswith(os.path.realpath(dest) + os.sep):
                raise ValueError("the archive has a path outside its folder: %s" % n)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(n) as src, open(target, "wb") as fh:
                shutil.copyfileobj(src, fh)
    tops = [e for e in os.listdir(dest) if not e.startswith(".")]
    if len(tops) == 1 and os.path.isdir(os.path.join(dest, tops[0])):
        inner = os.path.join(dest, tops[0])
        tmp = dest + ".tmp"
        shutil.move(inner, tmp)
        shutil.rmtree(dest)
        shutil.move(tmp, dest)
    return dest


# -- the pipeline -------------------------------------------------------------------
def _quiet(fn, *args, **kw):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kw)


def _lang(path):
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    return {"php": "PHP", "twig": "Twig", "js": "JavaScript", "ts": "TypeScript", "xml": "XML", "json": "JSON", "scss": "SCSS",
            "css": "CSS", "yml": "YAML", "yaml": "YAML", "html": "HTML", "md": "Markdown", "vue": "Vue", "sql": "SQL"}.get(ext, "other")


def _label(n):
    c = n.config or {}
    for k in ("name", "class", "event", "label", "title"):
        v = c.get(k)
        if isinstance(v, str) and v:
            return v.rsplit("\\", 1)[-1]
        if isinstance(v, dict) and v:
            return str(next(iter(v.values())))
    return n.id.split(":", 1)[-1].rsplit("\\", 1)[-1][:60]


def graph_view(g, plan):
    """Capability graph -> nodes (with the plan's verdict) and edges; dependencies on the shop are nodes of their own."""
    verdict = {p["node"]: p for p in plan or []}
    by_class = {}
    for n in g.nodes.values():
        cls = (n.config or {}).get("class")
        if isinstance(cls, str):
            by_class[cls] = n.id
        if n.id.startswith("php:"):
            by_class[n.id[4:]] = n.id
    nodes, edges, outside = [], [], {}
    for n in g.nodes.values():
        p = verdict.get(n.id) or {}
        nodes.append({"id": n.id, "kind": n.kind, "tier": n.tier, "label": _label(n), "effects": n.effects[:40],
                      "deps": n.deps[:40], "files": n.files[:40], "notes": n.notes[:10],
                      "verdict": p.get("verdict"), "target": p.get("target"), "why": p.get("why"),
                      "config": json.loads(json.dumps(n.config, default=str))})
        for d in n.deps:
            kind, _, name = d.partition(":")
            if name in by_class and by_class[name] != n.id:
                edges.append({"from": n.id, "to": by_class[name], "kind": "uses"})
            elif kind in ("service", "class") and name.startswith("Shopware\\"):
                oid = "shop:" + name
                outside.setdefault(oid, {"id": oid, "kind": "shopware." + kind, "tier": "shopware", "label": name.rsplit("\\", 1)[-1],
                                         "full": name, "users": 0})
                outside[oid]["users"] += 1
                edges.append({"from": n.id, "to": oid, "kind": kind})
    shop = sorted(outside.values(), key=lambda o: -o["users"])[:40]
    keep = {o["id"] for o in shop}
    edges = [e for e in edges if not e["to"].startswith("shop:") or e["to"] in keep]
    kinds = {}
    for n in nodes:
        kinds[n["kind"]] = kinds.get(n["kind"], 0) + 1
    return {"nodes": nodes + shop, "edges": edges, "kinds": kinds,
            "diagnostics": [d for d in g.diagnostics if d.get("level") in ("error", "warning")][:200]}


TRIGGER = {"cart.process": "Cart calculation", "cart.collect": "Cart data collection", "rule.match": "Rule evaluation",
           "twig.call": "Template rendering", "service.decorate": "Service call", "service.tagged": "Tagged service",
           "event.sync": "Event", "route.call": "Route"}


def _short(name):
    return str(name or "").rsplit("\\", 1)[-1]


def comm_map(found):
    """Who talks to whom. Lanes: trigger (the shop), bus (ZxBus hook or the asynchronous way), handler (the plugin's
    code in the host), reads, writes, out (events, messages, HTTP to other services)."""
    nodes, edges, seen = {}, [], set()

    def node(nid, lane, label, **kw):
        if nid not in nodes:
            nodes[nid] = dict({"id": nid, "lane": lane, "label": label}, **kw)
        return nid

    def edge(a, b, label="", kind=""):
        key = (a, b, label)
        if key not in seen:
            seen.add(key)
            edges.append({"from": a, "to": b, "label": label, "kind": kind})

    handlers = {h["id"]: h for h in found.get("handlers") or []}
    served = set()
    for hk in found.get("hooks") or []:
        where = hk.get("event") or hk.get("decorates") or hk.get("tag") or hk.get("route") or ""
        trig = node("t:" + hk["hook"] + ":" + where, "trigger", (TRIGGER.get(hk["hook"], hk["hook"]) + (": " + _short(where) if where else "")),
                    full=where, kind=hk["hook"])
        bus = node("b:" + hk["handler"], "bus", "ZxBus " + hk["hook"], kind=hk["hook"], priority=hk.get("priority"),
                   failure=hk.get("failure"), money=hk.get("money"), budgetMs=hk.get("budgetMs"), methods=hk.get("methods"),
                   service=hk["service"])
        h = handlers.get(hk["handler"]) or {}
        hid = node("h:" + hk["handler"], "handler", "%s::%s" % (_short(hk.get("class")), h.get("method") or hk["handler"].rsplit("::", 1)[-1]),
                   full=hk["handler"], timing="sync", kind=h.get("kind"))
        served.add(hk["handler"])
        edge(trig, bus, "fires", "sync")
        edge(bus, hid, "signed HTTP", "sync")
        for e in (hk.get("reads") or {}).get("entities") or []:
            edge(bus, node("r:entity:" + str(e), "reads", str(e), kind="entity"), "sends", "data")
        for c in (hk.get("reads") or {}).get("config") or []:
            edge(bus, node("r:config:" + str(c), "reads", "config " + str(c), kind="config"), "sends", "data")
    for hid, h in handlers.items():
        if hid in served:
            this = "h:" + hid
        else:
            if len(nodes) > 400:
                continue
            ev = h.get("event") or h.get("route") or h.get("path") or h.get("message") or ""
            trig = node("t:%s:%s" % (h["kind"], ev), "trigger", "%s%s" % (h["kind"], (": " + _short(ev)) if ev else ""), kind=h["kind"], full=ev)
            way = {"route": "Route via the context gateway" if "storefront" in (h.get("scope") or []) else "Route (Admin / Store API)",
                   "event": "Webhook (asynchronous)", "message": "Message queue", "task": "Scheduled task"}.get(h["kind"], h["kind"])
            if h.get("timing") == "sync" and h["kind"] not in ("route",):
                way = "Not served: synchronous, no bus hook"
            bus = node("b:way:" + way, "bus", way, kind="async" if h.get("timing") != "sync" else h["kind"])
            this = node("h:" + hid, "handler", "%s::%s" % (_short(h.get("class")), h.get("method")), full=hid, timing=h.get("timing"), kind=h["kind"])
            edge(trig, bus, "", h.get("timing") or "")
            edge(bus, this, "", h.get("timing") or "")
        for r in h.get("reads") or []:
            what = str(r.get("what") or "?")
            label = what + ((" " + str(r["part"])) if r.get("part") else "")
            edge(this, node("r:" + label, "reads", label, kind=what.split(":")[0], at=r.get("at")), "reads", "data")
        for w in h.get("writes") or []:
            what = str(w.get("what") or "?")
            label = what + ((" " + str(w["op"])) if w.get("op") else "")
            edge(this, node("w:" + label, "writes", label, kind=what.split(":")[0], money=bool(w.get("setsPrice")), at=w.get("at")),
                 "sets price" if w.get("setsPrice") else "writes", "money" if w.get("setsPrice") else "data")
        for e in h.get("emits") or []:
            label = e.get("event") or e.get("message") or "event"
            edge(this, node("o:" + label, "out", _short(label), kind="emit"), "dispatches", "async")
        for n in h.get("net") or []:
            label = "HTTP " + (n.get("host") or "(host known at runtime)")
            edge(this, node("o:" + label, "out", label, kind="net"), "calls", "net")
        for u in (h.get("uses") or [])[:12]:
            if str(u.get("service", "")).startswith("Shopware\\"):
                edge(this, node("s:" + u["service"], "reads", "service " + _short(u["service"]), kind="service", full=u["service"]),
                     u.get("method") or "", "service")
    lanes = [{"key": "trigger", "label": "Shop: what fires"}, {"key": "bus", "label": "The way: ZxBus or asynchronous"},
             {"key": "handler", "label": "Plugin code in the host"}, {"key": "reads", "label": "Reads"},
             {"key": "writes", "label": "Changes it returns"}, {"key": "out", "label": "Out: events, messages, HTTP"}]
    return {"lanes": lanes, "nodes": list(nodes.values()), "edges": edges}


def _host_part(path):
    for prefix, label in (("plugin/", "the plugin's PHP, unchanged"), ("runtime/", "runtime: links it to the shop"),
                          ("public/", "public: built admin and storefront assets"), ("wordpress/", "WordPress runtime")):
        if path.startswith(prefix):
            return label
    return "host files"


def analyze(path, work, log=lambda m: None, force=False):
    """Run every stage for the package at `path` -> result (JSON-able). Cached in work/cache/<digest>.json."""
    t0 = time.time()
    timings = {}

    def took(stage, since):
        timings[stage] = int((time.time() - since) * 1000)

    log("reading %s" % path)
    from .source import load
    s = time.time()
    name, files, root = _quiet(load, path)
    plat = platforms.detect(files)
    digest = tree_digest(files)
    cache = os.path.join(work, "cache", "%s-%s.json" % (re.sub(r"[^A-Za-z0-9]+", "-", name)[:40], digest[:16]))
    if os.path.isfile(cache) and not force:
        log("cached result for digest %s" % digest[:16])
        with open(cache, encoding="utf-8") as fh:
            return json.load(fh)
    langs = {}
    for p, b in files.items():
        l = _lang(p)
        langs[l] = langs.get(l, 0) + 1
    res = {"zx": __version__, "name": name, "path": path, "digest": digest, "platform": plat.describe() if plat else None,
           "source": {"files": [{"path": p, "size": len(b), "lang": _lang(p)} for p, b in sorted(files.items())][:3000],
                      "count": len(files), "bytes": sum(len(b) for b in files.values()), "langs": langs}}
    took("source", s)
    if plat is None:
        res["error"] = "No platform adapter recognises this package (see Platforms)."
        return res

    # -- to Shopware: the plugin itself, the bridge, or the port of the surfaces
    s = time.time()
    log("platform: %s" % plat.label)
    src_surfaces = plat.surfaces(files)
    sw_name, sw_files = _quiet(plat.to_shopware, files, name)
    res["bridge"] = {"name": sw_name, "count": len(sw_files), "carriesCode": plat.carries_code,
                     "files": [p for p in sorted(sw_files) if p not in files][:400]}
    from .cli import _decompile
    g = _quiet(_decompile, sw_files, sw_name, root)
    origin = g.meta.get("origin")
    res["origin"] = origin
    took("bridge", s)

    # -- logic, host, plan
    found, plan, info, hosted, app_graph = None, None, None, (), None
    if origin == "shopware-plugin":
        s = time.time()
        log("logic: the plugin's PHP parsed (nikic/php-parser), entry points and bus hooks")
        try:
            found = _quiet(logic.build, g, sw_files)
        except logic.AnalyzerMissing as e:
            res["logicError"] = str(e)
        except Exception as e:      # a parser that fails on one package must not stop the others
            res["logicError"] = "%s: %s" % (type(e).__name__, e)
        took("logic", s)
        s = time.time()
        log("host: the sandbox core and the app that reaches it")
        try:
            grants = host.service_privileges((found or {}).get("services")) + host.event_privileges(found)
            app_files, host_files, plan, info = _quiet(host.build, g, "http://zx-capsule:8040", None, grants)
            plan, hosted = _quiet(host.settle, g, plan, found, info)
            from .decompile import decompile
            app_graph = _quiet(decompile, dict(app_files), info["app"], "")
            xsd = sw.check_xsd(app_files)
            res["host"] = {"app": info["app"], "ticket": info["ticket"], "routes": info["routes"], "reads": sorted(set(info["reads"])),
                           "entities": info["entities"], "diagnostics": info["diagnostics"],
                           "files": [{"path": p, "size": len(b), "part": _host_part(p)} for p, b in sorted(host_files.items())][:2500],
                           "app_files": [{"path": p, "size": len(b)} for p, b in sorted(app_files.items())],
                           "manifest": app_files["manifest.xml"].decode("utf-8", "replace"),
                           "bus": json.loads(app_files["Resources/zx-bus.json"]) if "Resources/zx-bus.json" in app_files else None,
                           "xsd": xsd}
            if found and (found["hooks"] or found.get("services")):
                res["host"]["bus"] = {"hooks": found["hooks"], "services": found.get("services", [])}
        except Exception as e:
            res["hostError"] = "%s: %s" % (type(e).__name__, e)
            traceback.print_exc()
        took("host", s)
    if found is not None:
        res["logic"] = {k: found.get(k) for k in ("handlers", "hooks", "unserved", "findings", "services", "parseErrors")}
        res["logic"]["summary"] = logic.summary(found)
        res["comm"] = comm_map(found)

    s = time.time()
    res["graph"] = graph_view(g, plan)
    took("graph", s)

    # -- Lean
    s = time.time()
    log("Lean: the document and its obligations")
    try:
        doc, model = _quiet(lean.specgraph, g, plan, app_graph, hosted) if app_graph is not None else _quiet(lean.specgraph, g)
    except Exception as e:
        doc, model = None, None
        res["leanError"] = "%s: %s" % (type(e).__name__, e)
    took("lean", s)

    # -- review
    s = time.time()
    kind = {"woocommerce": "woocommerce", "magento2": "magento", "shopware-app": "app", "shopware-plugin": "plugin"}.get(plat.key)
    if kind:
        log("review: findings and what the extension does")
        try:
            reach = woo.reach_of(files)[0] if kind == "woocommerce" else None
            review = audit.review(files, kind, reach)
            if doc is not None:
                audit.lean_section(doc, review["findings"], lean._nid)
            res["review"] = {"findings": review["findings"], "stats": review["stats"], "counts": audit.counts(review["findings"]),
                             "about": audit.describe(g, kind, files)}
        except Exception as e:
            res["reviewError"] = "%s: %s" % (type(e).__name__, e)
    took("review", s)
    if doc is not None:
        res["lean"] = {"source": lean.lean_source(doc), "obligations": lean.obligations(doc), "nodes": len(doc["nodes"]),
                       "edges": len(doc["edges"]), "title": doc.get("title")}
        os.makedirs(os.path.join(work, "lean"), exist_ok=True)
        res["lean"]["file"] = os.path.join(work, "lean", sw_name + ".lean")
        with open(res["lean"]["file"], "w", encoding="utf-8") as fh:
            fh.write(res["lean"]["source"])

    # -- surfaces and the ports
    s = time.time()
    surf = src_surfaces or S.from_graph(g, found)
    settings, notes = S.veyndo_settings(surf)
    res["surfaces"] = {"model": surf, "from": plat.key, "shopwareXml": S.shopware_config_xml(surf),
                       "veyndo": {"settings": settings, "notes": notes}}
    took("surfaces", s)
    s = time.time()
    try:
        m, steps = _quiet(veyndo.convert, g)
        res["veyndo"] = {"steps": steps, "summary": veyndo.summarise(steps), "errors": veyndo.validate(m), "manifest": m}
    except Exception as e:
        res["veyndoError"] = "%s: %s" % (type(e).__name__, e)
    took("veyndo", s)
    res["timings"] = timings
    res["ms"] = int((time.time() - t0) * 1000)
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    with open(cache, "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, default=str)
    return res


# -- simulation --------------------------------------------------------------------------------
def _median(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(statistics.median(xs), 1) if xs else None


def measured(records, app, hook=None, service=None):
    """Medians of the bus calls of one app (and hook) as the shop logged them. Calls answered from the bus's
    memory (the same input seen before in the request) make no HTTP call: they are counted apart."""
    rows = [r for r in records if r.get("app") == app and (hook is None or r.get("hook") == hook)
            and (service is None or r.get("service") in (None, service))]
    if not rows:
        return None
    real = [r for r in rows if not r.get("memo")] or rows
    steps = [r.get("hostSteps") or {} for r in real]
    parts = next((r.get("parts") for r in reversed(real) if r.get("parts")), None)
    return {"calls": len(rows), "real": len([r for r in rows if not r.get("memo")]), "memo": sum(1 for r in rows if r.get("memo")),
            "memoMs": _median([r.get("ms") for r in rows if r.get("memo")]),
            "ms": _median([r.get("ms") for r in real]), "httpMs": _median([r.get("httpMs") for r in real]),
            "hostMs": _median([r.get("hostMs") for r in real]), "pluginMs": _median([r.get("pluginMs") for r in real]),
            "treeMs": _median([r.get("treeMs") for r in real]), "checkMs": _median([r.get("checkMs") for r in real]),
            "bytesOut": _median([r.get("bytesOut") for r in real]), "bytesIn": _median([r.get("bytesIn") for r in real]),
            "rounds": _median([r.get("rounds") for r in real]), "take": _median([s.get("take") for s in steps]),
            "build": _median([s.get("build") for s in steps]), "diff": _median([s.get("diff") for s in steps]),
            "failed": sum(1 for r in rows if r.get("ok") is False), "parts": parts}


def simulate(res, hook_index, records=()):
    """The bus call of one hook, step by step: who sends what to whom, with the medians the lab measured where it
    has them (calls that made an HTTP call), else estimates."""
    found = res.get("logic") or {}
    hooks = found.get("hooks") or []
    if not 0 <= hook_index < len(hooks):
        return None
    hk = hooks[hook_index]
    app = (res.get("host") or {}).get("app")
    m = measured(records, app, hk["hook"], hk["service"]) or {}
    handler = next((h for h in found.get("handlers") or [] if h["id"] == hk["handler"]), {})
    reads = hk.get("reads") or {}
    sends = ["the cart (%s)" % ("whole" if not hk.get("collect") else "the parts the hook asks for")] if hk["hook"].startswith("cart") else []
    if hk["hook"] == "event.sync":
        sends.insert(0, "the event's data (%s)" % _short(hk.get("event") or ""))
    sends += ["entity " + e for e in reads.get("entities") or []] + ["config " + c for c in reads.get("config") or []]
    if m.get("parts"):
        sends = ["%s %.1f KB%s" % (k, v[0] / 1024.0, "" if v[1] else " (unchanged: not sent again)")
                 for k, v in m["parts"].items() if isinstance(v, list) and v]
    writes = [w.get("what", "?") + (" " + w["op"] if w.get("op") else "") + (" (sets a price)" if w.get("setsPrice") else "")
              for w in handler.get("writes") or []] or list(hk.get("writes") or [])

    def v(key, default):
        return (m[key], "measured") if m.get(key) is not None else (default, "estimate")

    tree, s_tree = v("treeMs", 2.0)
    http, s_http = v("httpMs", 8.0)
    host_ms, _ = v("hostMs", 5.0)
    plugin, s_plugin = v("pluginMs", 1.0)
    take, s_take = v("take", 0.8)
    build, _ = v("build", 1.0)
    diff, s_diff = v("diff", 0.5)
    check, s_check = v("checkMs", 0.5)
    out_b, _ = v("bytesOut", 2400)
    in_b, _ = v("bytesIn", 400)
    wire = round(max(http - host_ms, 0.3), 1)
    steps = [
        {"from": "shop", "to": "shop", "label": "%s%s" % (TRIGGER.get(hk["hook"], hk["hook"]),
                                                       (": " + _short(hk.get("event") or hk.get("decorates") or "")) if hk.get("event") or hk.get("decorates") else ""),
         "detail": "The shop reaches the place the plugin hooked into, at priority %s." % hk.get("priority"), "ms": 0, "src": "-"},
        {"from": "shop", "to": "bus", "label": "ZxBus builds what the hook gets",
         "detail": "Budget %s ms, fail-%s%s. The objects become a tree; a part that did not change since the host saw it is "
                   "sent as its hash only." % (hk.get("budgetMs"), hk.get("failure"), ", money: the answer is checked" if hk.get("money") else ""),
         "ms": tree, "src": s_tree},
    ]
    if m.get("memo"):
        steps.append({"from": "bus", "to": "bus", "label": "memory: %d of %d calls answered without the host" % (m["memo"], m["calls"]),
                      "detail": "The same input seen before in this request gets the same answer (median %s ms for those). The steps below are the other %d calls." % (m.get("memoMs"), m["real"]),
                      "ms": 0, "src": "measured"})
    steps += [
        {"from": "bus", "to": "host", "label": "POST /zx/bus/%s  %s" % (hk["hook"], _kb(out_b)), "detail": "Signed with the app's secret. It carries: " + (", ".join(sends) or "the call's arguments") + ".",
         "ms": round(wire / 2, 1), "src": s_http, "bytes": out_b},
        {"from": "host", "to": "host", "label": "runtime: takes the tree, builds the shop's objects", "detail": "take %s ms, build %s ms" % (take, build),
         "ms": round((take or 0) + (build or 0), 1), "src": s_take},
        {"from": "host", "to": "plugin", "label": "%s::%s" % (_short(hk.get("class")), handler.get("method") or hk["handler"].rsplit("::", 1)[-1]),
         "detail": "The plugin's own PHP runs, unchanged. It reads: %s." % (", ".join(sorted({(r.get("what") or "?") for r in handler.get("reads") or []})) or "what it was given"),
         "ms": plugin, "src": s_plugin},
    ]
    if m.get("rounds") and m["rounds"] > 1:
        steps.append({"from": "host", "to": "bus", "label": "asks for more (%s rounds)" % m["rounds"],
                      "detail": "The plugin read something the request did not carry: the bus sends it, the host learns it for the next call.", "ms": 0, "src": "measured"})
    steps += [
        {"from": "host", "to": "host", "label": "diff: only the changes go back", "detail": ", ".join(writes) or "nothing changed", "ms": diff, "src": s_diff},
        {"from": "host", "to": "bus", "label": "answer  %s" % _kb(in_b), "detail": "%d kind(s) of change" % len(writes), "ms": round(wire / 2, 1), "src": s_http, "bytes": in_b},
        {"from": "bus", "to": "bus", "label": "checks the answer", "detail": "Totals, prices and quantities stay well formed; an answer that fails is %s." % (
            "rejected, and the hook fails closed" if hk.get("failure") == "closed" else "dropped, and the shop goes on without it"), "ms": check, "src": s_check},
        {"from": "bus", "to": "shop", "label": "applies the changes", "detail": ", ".join(writes) or "nothing to apply", "ms": 0.1, "src": "estimate"},
    ]
    t = 0.0
    for st in steps:
        st["at"] = round(t, 1)
        t += st["ms"] if isinstance(st["ms"], (int, float)) else 0
    return {"hook": hk, "handler": handler.get("id"), "steps": steps, "total": round(t, 1), "measured": m or None,
            "measuredTotal": m.get("ms"),
            "actors": [{"key": "shop", "label": "Shopware"}, {"key": "bus", "label": "ZxBus (plugin in the shop)"},
                       {"key": "host", "label": "Host runtime"}, {"key": "plugin", "label": "The plugin's PHP"}]}


def _kb(b):
    return "%.1f KB" % (b / 1024.0) if isinstance(b, (int, float)) and b >= 1024 else "%d bytes" % int(b or 0)


# -- load profiles ------------------------------------------------------------------------------------
PRODUCT = os.environ.get("ZX_PRODUCT_ID", "2a88d9b59d474c7e869d8071649be43c")
CATEGORY = os.environ.get("ZX_CATEGORY_ID", "01a1a1777ccd7090a87ca1502551d7d0")
PROFILES = {
    "browse": {"label": "Browse the storefront", "cases": ["home page", "product page", "search page"]},
    "cart": {"label": "Cart (Store API)", "cases": ["new cart", "add to cart", "change quantity", "read cart"]},
    "checkout": {"label": "Storefront cart and checkout", "cases": ["home page", "add to cart (form)", "cart page", "checkout confirm"]},
    "storeapi": {"label": "Store API reads", "cases": ["product", "listing (24)", "search"]},
    "mixed": {"label": "Mixed: browse, cart, Store API", "cases": ["home page", "product page", "product", "add to cart", "read cart", "cart page"]},
}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer of its own (the time of the page it points to is another request)."""

    def redirect_request(self, *a, **kw):
        return None


class Client(object):
    """One visitor: a context token for the Store API and a cookie jar for the storefront."""

    def __init__(self, lab):
        import http.cookiejar
        self.lab, self.token, self.line = lab, None, None
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
                                                  _NoRedirect())

    def call(self, method, path, body=None, api=True, form=None):
        import urllib.error
        h = {"Host": self.lab.host_header}
        data = None
        if api:
            h.update({"sw-access-key": self.lab.access_key() or "", "Content-Type": "application/json", "Accept": "application/json"})
            if self.token:
                h["sw-context-token"] = self.token
            data = json.dumps(body).encode() if body is not None else None
        elif form is not None:
            h["Content-Type"] = "application/x-www-form-urlencoded"
            data = urllib.parse.urlencode(form).encode()
        r = urllib.request.Request(self.lab.url + path, data=data, headers=h, method=method)
        t = time.perf_counter()
        try:
            with (urllib.request.urlopen(r, timeout=60) if api else self.opener.open(r, timeout=60)) as resp:
                payload, status = resp.read(), resp.status
                tok = resp.headers.get("sw-context-token")
        except urllib.error.HTTPError as e:
            payload, status, tok = e.read(), e.code, None
        except Exception:
            payload, status, tok = b"", 0, None
        ms = (time.perf_counter() - t) * 1000
        if tok:
            self.token = tok
        return status, ms, payload

    def case(self, name):
        if name == "home page":
            return self.call("GET", "/", api=False)
        if name == "product page":
            return self.call("GET", "/Main-product/SWDEMO10001", api=False)
        if name == "search page":
            return self.call("GET", "/search?search=main", api=False)
        if name == "cart page":
            return self.call("GET", "/checkout/cart", api=False)
        if name == "checkout confirm":
            return self.call("GET", "/checkout/confirm", api=False)
        if name == "add to cart (form)":
            return self.call("POST", "/checkout/line-item/add", api=False, form={
                "lineItems[%s][id]" % PRODUCT: PRODUCT, "lineItems[%s][type]" % PRODUCT: "product",
                "lineItems[%s][referencedId]" % PRODUCT: PRODUCT, "lineItems[%s][quantity]" % PRODUCT: "1"})
        if name == "new cart":
            self.token = None
            return self.call("GET", "/store-api/checkout/cart")
        if name == "add to cart":
            st, ms, p = self.call("POST", "/store-api/checkout/cart/line-item", {"items": [{"type": "product", "referencedId": PRODUCT, "quantity": 1}]})
            try:
                self.line = next(i["id"] for i in json.loads(p)["lineItems"] if i.get("referencedId") == PRODUCT)
            except Exception:
                pass
            return st, ms, p
        if name == "change quantity":
            if not self.line:
                self.case("add to cart")
            return self.call("PATCH", "/store-api/checkout/cart/line-item", {"items": [{"id": self.line, "quantity": 3}]})
        if name == "read cart":
            return self.call("GET", "/store-api/checkout/cart")
        if name == "product":
            return self.call("POST", "/store-api/product/" + PRODUCT, {})
        if name == "listing (24)":
            return self.call("POST", "/store-api/product-listing/" + CATEGORY, {"limit": 24})
        if name == "search":
            return self.call("POST", "/store-api/search", {"search": "main", "limit": 24})
        raise KeyError(name)


def profile(lab, name, rounds, users, emit, stop, apps_off=()):
    """Run a profile: `users` visitors, `rounds` passes over its cases each. emit(event) for every request and every
    new bus record. -> summary"""
    spec = PROFILES[name]
    off = []
    for app in apps_off:
        emit({"type": "log", "text": "baseline: %s off" % app})
        if lab.set_active(app, False):
            off.append(app)
    try:
        offset = lab.bus_offset()
        results, bus = [], []
        lock = threading.Lock()
        t0 = time.time()

        def visitor(i):
            c = Client(lab)
            for r in range(rounds):
                for case in spec["cases"]:
                    if stop.is_set():
                        return
                    started = time.time() - t0
                    status, ms, payload = c.case(case)
                    row = {"type": "request", "user": i, "round": r, "case": case, "status": status, "ms": round(ms, 1),
                           "bytes": len(payload), "at": round(started * 1000, 1)}
                    with lock:
                        results.append(row)
                    emit(row)

        threads = [threading.Thread(target=visitor, args=(i,), daemon=True) for i in range(users)]
        for th in threads:
            th.start()
        while any(th.is_alive() for th in threads):
            time.sleep(0.7)
            offset, recs = lab.bus_since(offset)
            for r in recs:
                r = {k: r.get(k) for k in ("hook", "app", "service", "ms", "httpMs", "hostMs", "pluginMs", "bytesOut", "bytesIn", "rounds",
                                           "ok", "problem", "memo", "checkMs", "ops")}
                r["type"] = "bus"
                r["at"] = round((time.time() - t0) * 1000, 1)
                bus.append(r)
                emit(r)
        offset, recs = lab.bus_since(offset)
        for r in recs:
            r = dict(r, type="bus", at=round((time.time() - t0) * 1000, 1))
            bus.append(r)
            emit({k: r.get(k) for k in ("type", "hook", "app", "service", "ms", "httpMs", "hostMs", "pluginMs", "bytesOut", "bytesIn", "rounds", "ok", "problem", "at")})
    finally:
        for app in off:
            emit({"type": "log", "text": "baseline: %s on again" % app})
            lab.set_active(app, True)
    return summarize(results, bus, time.time() - t0)


def summarize(results, bus, seconds):
    cases = {}
    for r in results:
        cases.setdefault(r["case"], []).append(r)
    out = {"seconds": round(seconds, 1), "requests": len(results), "errors": sum(1 for r in results if not r["status"] or r["status"] >= 500),
           "cases": {}, "bus": {}}
    for case, rows in cases.items():
        xs = sorted(r["ms"] for r in rows)
        out["cases"][case] = {"n": len(xs), "median": _median(xs), "p95": round(xs[max(0, int(len(xs) * 0.95) - 1)], 1),
                              "statuses": sorted({r["status"] for r in rows})}
    keyed = {}
    for b in bus:
        keyed.setdefault("%s %s" % (b.get("app"), b.get("hook")), []).append(b)
    for key, rows in keyed.items():
        out["bus"][key] = {"calls": len(rows), "median": _median([r.get("ms") for r in rows]), "httpMs": _median([r.get("httpMs") for r in rows]),
                           "sum": round(sum(r.get("ms") or 0 for r in rows), 1), "bytesOut": sum(r.get("bytesOut") or 0 for r in rows),
                           "bytesIn": sum(r.get("bytesIn") or 0 for r in rows), "failed": sum(1 for r in rows if r.get("ok") is False)}
    return out


# -- the published demo ------------------------------------------------------------------------
def _slug(name):
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") or "extension"


def export(items, work, out, redact=True, records=(), kernel=True, log=print):
    """A read-only studio as static files (out/index.html, out/data/*.json): the same page, its calls answered
    from the files. An extension with a finding at high or medium is left out whole when `redact` (its vendor
    hears about it first). records: bus log lines of the lab, for the measured simulations."""
    os.makedirs(os.path.join(out, "data"), exist_ok=True)
    lib, left_out, seen = [], [], set()
    for item in items:
        if item["name"] in seen:
            continue
        seen.add(item["name"])
        res = analyze(item["path"], work, lambda m: None)
        if res.get("error"):
            log("  skipped %s: %s" % (item["name"], res["error"]))
            continue
        counts = (res.get("review") or {}).get("counts") or {}
        if redact and (counts.get("high") or counts.get("medium")):
            left_out.append(item["name"])
            continue
        sid = _slug(item["name"])
        res = json.loads(json.dumps(res))
        res["id"] = sid
        res["path"] = item["name"]
        res["source"]["files"] = res["source"]["files"][:1500]
        res["sims"] = [simulate(res, i, records) for i in range(len((res.get("logic") or {}).get("hooks") or []))]
        app = (res.get("host") or {}).get("app")
        if app and records:
            rows = []
            for hk in sorted({r.get("hook") for r in records if r.get("app") == app and r.get("hook")}):
                m = measured(records, app, hk)
                if m:
                    m.pop("parts", None)
                    rows.append(dict(m, hook=hk))
            res["measured"] = rows or None
        if kernel and res.get("lean"):
            checked = lean.kernel_check(res["lean"]["source"])
            if checked is not None:
                res["kernel"] = {k: checked.get(k) for k in ("ok", "version", "open", "errors")}
        res["lean"].pop("file", None) if res.get("lean") else None
        with open(os.path.join(out, "data", sid + ".json"), "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, separators=(",", ":"), default=str)
        group = "Examples" if item["group"].startswith("Fixtures") else (res.get("platform") or {}).get("label", item["group"]) + "s"
        lib.append({"id": sid, "name": item["name"], "group": group})
        log("  %-44s %s" % (item["name"], (res.get("platform") or {}).get("key")))
    order = {"Examples": 0}
    lib.sort(key=lambda i: (order.get(i["group"], 1), i["group"], i["name"].lower()))
    with open(os.path.join(out, "data", "library.json"), "w", encoding="utf-8") as fh:
        json.dump({"items": lib, "platforms": platforms.all_platforms(), "version": __version__, "agents": None,
                   "static": True, "withheld": len(left_out)}, fh, ensure_ascii=False)
    with open(UI, encoding="utf-8") as fh:
        page = fh.read()
    page = page.replace("<script>\n\"use strict\";", "<script>window.ZX_STATIC = true;</script>\n<script>\n\"use strict\";", 1)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(page)
    return lib, left_out


# -- the server ----------------------------------------------------------------------------------
class State(object):
    def __init__(self, work):
        self.work = work
        os.makedirs(work, exist_ok=True)
        self.results = {}
        self.lock = threading.Lock()
        self.stops = {}
        from .deploy import Lab
        self.lab = Lab()
        self.records = []
        self.records_at = 0

    def find(self, sid):
        for item in library(self.work):
            if item["id"] == sid:
                return item
        return None

    def bus_records(self, max_age=20, wait=False):
        """The last lines of the shop's bus log. Read in the background: a busy Docker must not hold a page up.
        wait=True reads them now."""
        def refresh():
            try:
                n = self.lab.bus_offset()
                _, recs = self.lab.bus_since(max(0, n - 3000))
                if recs or n == 0:
                    self.records = recs
            except Exception:
                pass
            finally:
                self.records_at = time.time()
                self.refreshing = False
        if time.time() - self.records_at > max_age:
            if wait:
                refresh()
            elif not getattr(self, "refreshing", False):
                self.refreshing = True
                threading.Thread(target=refresh, daemon=True).start()
        return self.records


class Handler(BaseHTTPRequestHandler):
    state = None
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 200 * 1024 * 1024:
            raise ValueError("too large")
        return self.rfile.read(n) if n else b""

    def _stream(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        lock = threading.Lock()

        def emit(data):
            with lock:
                self.wfile.write(("data: %s\n\n" % json.dumps(data, ensure_ascii=False, default=str)).encode("utf-8"))
                self.wfile.flush()
        return emit

    def _local(self):
        # the studio installs and profiles: it answers this machine only, and pages of its own origin
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        return origin in (None, "http://" + host) and host.split(":")[0] in ("127.0.0.1", "localhost")

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(url.query).items()}
        st = self.state
        if not self._local():
            return self._json({"error": "forbidden"}, 403)
        try:
            if url.path in ("/", "/index.html"):
                with open(UI, "rb") as fh:
                    body = fh.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            elif url.path == "/api/library":
                self._json({"items": [{k: v for k, v in i.items() if k != "path"} for i in library(st.work)],
                            "platforms": platforms.all_platforms(), "version": __version__,
                            "agents": __import__("zx.agents", fromlist=["mode"]).mode()})
            elif url.path == "/api/analyze":
                item = st.find(q.get("id", ""))
                if not item:
                    return self._json({"error": "unknown id"}, 404)
                emit = self._stream()
                try:
                    res = analyze(item["path"], st.work, lambda m: emit({"type": "log", "text": m}), q.get("force") == "1")
                    res["id"] = item["id"]
                    st.results[item["id"]] = res
                    emit({"type": "result", "result": res})
                except Exception as e:
                    traceback.print_exc()
                    emit({"type": "error", "text": "%s: %s" % (type(e).__name__, e)})
            elif url.path == "/api/simulate":
                res = st.results.get(q.get("id"))
                if not res:
                    return self._json({"error": "analyze first"}, 409)
                self._json(simulate(res, int(q.get("hook", 0)), st.bus_records()) or {"error": "no such hook"})
            elif url.path == "/api/lab":
                status = st.lab.status()
                apps = st.lab.apps() if status.get("shop") else []
                self._json({"status": status, "apps": apps, "key": bool(st.lab.access_key()) if status.get("shop") else False,
                            "profiles": PROFILES})
            elif url.path == "/api/install":
                res = st.results.get(q.get("id"))
                item = st.find(q.get("id", ""))
                if not res or not item:
                    return self._json({"error": "analyze first"}, 409)
                emit = self._stream()
                try:
                    out = self._install(item, res, q.get("what", "app"), lambda m: emit({"type": "log", "text": m}))
                    emit({"type": "done", "result": out})
                except Exception as e:
                    emit({"type": "error", "text": str(e)})
            elif url.path == "/api/profile":
                name = q.get("profile", "browse")
                if name not in PROFILES:
                    return self._json({"error": "unknown profile"}, 400)
                emit = self._stream()
                stop = threading.Event()
                st.stops[q.get("run", "")] = stop
                rounds = max(1, min(int(q.get("rounds", 5)), 200))
                users = max(1, min(int(q.get("users", 1)), 16))
                off = [a for a in (q.get("baseline") or "").split(",") if a]
                try:
                    emit({"type": "start", "profile": name, "cases": PROFILES[name]["cases"], "rounds": rounds, "users": users})
                    s1 = profile(st.lab, name, rounds, users, emit, stop)
                    emit({"type": "summary", "label": "with the apps", "summary": s1})
                    if off and not stop.is_set():
                        emit({"type": "phase", "text": "baseline without " + ", ".join(off)})
                        s2 = profile(st.lab, name, rounds, users, lambda e: emit(dict(e, baseline=True)), stop, off)
                        emit({"type": "summary", "label": "without " + ", ".join(off), "summary": s2, "baseline": True})
                    emit({"type": "done"})
                except (BrokenPipeError, ConnectionResetError):
                    stop.set()
                except Exception as e:
                    traceback.print_exc()
                    emit({"type": "error", "text": "%s: %s" % (type(e).__name__, e)})
            elif url.path == "/api/stop":
                ev = st.stops.get(q.get("run", ""))
                if ev:
                    ev.set()
                self._json({"ok": bool(ev)})
            elif url.path == "/api/fire":
                # one real call through the bus: a cart with a product, and the bus lines it wrote
                res = st.results.get(q.get("id"))
                app = (res or {}).get("host", {}).get("app")
                off = st.lab.bus_offset()
                c = Client(st.lab)
                steps = []
                for case in ("new cart", "add to cart", "read cart"):
                    status, ms, _ = c.case(case)
                    steps.append({"case": case, "status": status, "ms": round(ms, 1)})
                time.sleep(0.3)
                _, recs = st.lab.bus_since(off)
                st.records = (st.records + recs)[-3000:]
                self._json({"requests": steps, "bus": recs, "app": app, "mine": [r for r in recs if r.get("app") == app]})
            elif url.path == "/api/file":
                item = st.find(q.get("id", ""))
                if not item:
                    return self._json({"error": "unknown id"}, 404)
                from .source import load
                _, files, _ = _quiet(load, item["path"])
                data = files.get(q.get("path", ""))
                if data is None:
                    return self._json({"error": "no such file"}, 404)
                self._json({"path": q["path"], "text": data[:400000].decode("utf-8", "replace")})
            else:
                self._json({"error": "not found"}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        st = self.state
        if not self._local():
            return self._json({"error": "forbidden"}, 403)
        try:
            if url.path == "/api/upload":
                name = urllib.parse.unquote(self.headers.get("X-Filename") or "upload.zip")
                dest = unpack_upload(self._body(), name, st.work)
                self._json({"id": _sid(dest), "name": os.path.basename(dest)})
                return
            body = json.loads(self._body() or b"{}")
            if url.path == "/api/lean":
                res = st.results.get(body.get("id"))
                if not res or not res.get("lean"):
                    return self._json({"error": "no Lean document"}, 409)
                checked = lean.kernel_check(body.get("source") or res["lean"]["source"])
                self._json(checked if checked is not None else {"error": "no Lean kernel on this machine (elan / lean not found)"})
            elif url.path == "/api/app":
                ok = st.lab.set_active(body["name"], bool(body.get("active")))
                self._json({"ok": ok, "apps": st.lab.apps()})
            elif url.path == "/api/agent":
                from . import agents
                res = st.results.get(body.get("id"))
                item = st.find(body.get("id", ""))
                if not res or not item:
                    return self._json({"error": "analyze first"}, 409)
                self._json(agents.verify(body.get("kind"), body.get("item") or {}, item["path"], res))
            else:
                self._json({"error": "not found"}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            traceback.print_exc()
            self._json({"error": "%s: %s" % (type(e).__name__, e)}, 500)

    def _install(self, item, res, what, log):
        lab = self.state.lab
        work = os.path.join(self.state.work, "deploy", res["name"])
        plat = (res.get("platform") or {}).get("key")
        mg_settings_only = False
        if plat == "magento2":
            # a module whose code has a place in the shop: its bridge, built into a host like any plugin;
            # one with none (admin pages, templates, ...): the app of its settings
            from . import magento
            from .source import load
            mg_settings_only = not magento.read(_quiet(load, item["path"])[1])["carried"]
        if what == "port" or mg_settings_only:
            # the surfaces as an app of their own: settings (config.xml), nothing that runs
            from .source import load
            name, files, _ = _quiet(load, item["path"])
            if plat == "magento2":
                from . import magento
                app_name, app_files = magento.settings_app(files)
            else:
                app_name = re.sub(r"[^A-Za-z0-9]", "", res["name"]) + "Settings"
                app_files = {"manifest.xml": S.app_manifest(app_name, res["name"] + " settings", "Settings of %s, ported by TRANSCEND." % res["name"]).encode("utf-8")}
                xml = res["surfaces"].get("shopwareXml")
                if xml:
                    app_files["Resources/config/config.xml"] = xml.encode("utf-8")
            log("port: %s, %d file(s), checked against Shopware's schemas" % (app_name, len(app_files)))
            for r in sw.check_xsd(app_files) or []:
                for e in r["errors"]:
                    log("  xsd %s: %s" % (r["file"], e))
            return lab.install(item["path"], work, log, files=app_files, name=app_name)
        kind = "shopware-app" if res.get("origin") == "shopware-app" else None
        return lab.install(item["path"], work, log, kind=kind)


def serve(port=8740, work=None, open_browser=False):
    work = work or os.path.join(ROOT, "zx-out", "studio")
    Handler.state = State(work)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    print("  TRANSCEND Studio  http://127.0.0.1:%d/   (work folder %s; Ctrl+C ends it)" % (port, work))
    if open_browser:
        import webbrowser
        webbrowser.open("http://127.0.0.1:%d/" % port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
