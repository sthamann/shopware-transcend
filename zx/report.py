"""Numbers and reports for one recompilation."""
from __future__ import annotations

import html
from collections import Counter

from .cloud import VERDICTS, summarise
from .ir import TIERS

# Effects that claim something only one extension can own, and how hard the clash is.
CLAIMS = (
    ("route:define:", "hard", "route"),
    ("dal:define:", "hard", "entity"),
    ("admin:module:", "hard", "administration module"),
    ("customfield:set:", "hard", "custom field set"),
    ("checkout:payment:", "hard", "payment method"),
    ("service:decorate:", "order", "decorated service"),
    ("twig:block:", "order", "template block"),
    ("admin:override:", "order", "administration component"),
    ("storefront:override:", "order", "storefront plugin"),
)


def stats(g):
    tiers = Counter(n.tier for n in g.nodes.values())
    modes = dict((m, {"files": 0, "bytes": 0}) for m in ("lifted", "described", "carried"))
    runtime = opaque = 0
    for path, entry in g.files.items():
        size = len(g.blobs.get(entry.get("blob"), b""))
        mode = entry.get("mode", "carried")
        modes.setdefault(mode, {"files": 0, "bytes": 0})
        modes[mode]["files"] += 1
        modes[mode]["bytes"] += size
        owner = g.nodes.get(entry.get("node")) if entry.get("node") else None
        tier = owner.tier if owner else "declarative"
        if tier != "inert":
            runtime += size
            if tier == "opaque":
                opaque += size
    return {
        "nodes": len(g.nodes), "files": len(g.files),
        "tiers": dict((t, tiers.get(t, 0)) for t in TIERS),
        "modes": modes,
        "understood": round(1 - (float(opaque) / runtime if runtime else 0), 4),
        "kinds": dict(Counter(n.kind for n in g.nodes.values()).most_common()),
        "diagnostics": dict(Counter(d["level"] for d in g.diagnostics)),
    }


def conflicts(a, b):
    """Claims two graphs both make. -> [{severity, what, name, a, b}]"""
    def claims(g):
        out = {}
        for n in g.nodes.values():
            for e in n.effects:
                for prefix, severity, what in CLAIMS:
                    if e.startswith(prefix):
                        out.setdefault(e, (severity, what, e[len(prefix):], n.id))
        return out
    ca, cb = claims(a), claims(b)
    return [{"severity": ca[e][0], "what": ca[e][1], "name": ca[e][2], "a": ca[e][3], "b": cb[e][3]}
            for e in sorted(set(ca) & set(cb))]


def text(g, proof=None, plan=None):
    s = stats(g)
    lines = ["%s %s  (%s)" % (g.meta.get("name"), g.meta.get("version") or "-", g.meta.get("origin")),
             "  capabilities  %d in %d files" % (s["nodes"], s["files"]),
             "  tiers         " + "  ".join("%s %d" % (t, c) for t, c in s["tiers"].items() if c),
             "  fidelity      " + "  ".join("%s %d" % (m, v["files"]) for m, v in s["modes"].items()),
             "  understood    %.1f%% of runtime bytes" % (s["understood"] * 100)]
    if proof:
        lines.append("  round trip    %s (%d files, digest %s)" % (
            "byte-identical" if proof["identical"] else "DIFFERENT", proof["files"], proof["outputDigest"][:12]))
        lines.append("  model         %d lifted files, %s" % (
            proof["lifted"], "all regenerate from the model" if proof["modelComplete"]
            else "NOT regenerating: " + ", ".join(proof["modelFailed"])))
    if plan:
        c = summarise(plan)["counts"]
        lines.append("  cloud         " + "  ".join("%s %d" % (v, c[v]) for v in VERDICTS))
    for d in g.diagnostics:
        lines.append("  %-7s %s  %s" % (d["level"], d["code"], d["message"]))
    return "\n".join(lines)


_CSS = """
:root{--bg:#fff;--fg:#17191c;--mute:#667085;--line:#e4e7ec;--card:#f8f9fb;
--declarative:#2e7d5b;--sandbox:#2b6cb0;--remote:#8a5cd0;--native:#c2410c;--inert:#98a2b3;--opaque:#b42318;
--auto:#2e7d5b;--partial:#6b8e23;--manual:#b7791f;--blocked:#b42318;--dropped:#98a2b3;
--lifted:#2e7d5b;--described:#2b6cb0;--carried:#98a2b3}
@media(prefers-color-scheme:dark){:root{--bg:#111315;--fg:#eceef1;--mute:#98a2b3;--line:#2a2e34;--card:#1a1d21}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{max-width:1080px;margin:0 auto;padding:32px 24px 64px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:17px;margin:36px 0 12px}
.sub{color:var(--mute)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin-top:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.card b{display:block;font-size:22px}.card>span{color:var(--mute);font-size:13px}
.bar{display:flex;height:14px;border-radius:7px;overflow:hidden;background:var(--line);margin:6px 0 8px}
.bar i{display:block}.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:13px;color:var(--mute)}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px}
table{width:100%;border-collapse:collapse;font-size:13.5px}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mute);font-weight:600}td.k{white-space:nowrap}code{font:12.5px ui-monospace,Menlo,monospace}
.tag{display:inline-block;padding:1px 8px;border-radius:9px;color:#fff;font-size:12px;white-space:nowrap}
.ok{color:var(--auto)}.bad{color:var(--blocked)}.wrap{overflow-x:auto}
"""


def _bar(parts):
    total = float(sum(v for _, v in parts)) or 1.0
    bar = "".join('<i style="width:%.2f%%;background:var(--%s)" title="%s %d"></i>' % (v / total * 100, k, k, v)
                  for k, v in parts if v)
    legend = "".join('<span><i style="background:var(--%s)"></i>%s %d</span>' % (k, k, v) for k, v in parts if v)
    return '<div class="bar">%s</div><div class="legend">%s</div>' % (bar, legend)


def html_report(g, proof=None, plan=None, contract=None, obligations=None, veyndo=None, shopware=None,
                endpoints=None):
    """shopware: {"version", "xsd": check_xsd result or None, "findings": diagnostics of the target app}.
    endpoints: (registration path, [endpoint]) of the generated backend."""
    e, s = html.escape, stats(g)
    out = ['<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           "<title>ZX recompile report: %s</title><style>%s</style></head><body><main>" % (e(g.meta.get("name", "")), _CSS),
           "<h1>%s <span class=sub>%s</span></h1>" % (e(g.meta.get("name", "")), e(g.meta.get("version") or "")),
           '<div class="sub">%s &middot; source digest <code>%s</code></div>'
           % (e(g.meta.get("origin", "")), e(g.meta.get("sourceDigest", "")[:16]))]
    cards = [("%d" % s["nodes"], "capabilities in %d files" % s["files"]),
             ("%.1f%%" % (s["understood"] * 100), "of runtime bytes understood")]
    if proof:
        cards.append(('<span class="%s">%s</span>' % (("ok", "identical") if proof["identical"] else ("bad", "different")),
                      "round trip, byte for byte, %d files" % proof["files"]))
        cards.append(('<span class="%s">%d / %d</span>' % ("ok" if proof["modelComplete"] else "bad",
                                                           proof["lifted"] - len(proof["modelFailed"]), proof["lifted"]),
                      "lifted files regenerate from the model"))
    if plan:
        c = summarise(plan)
        cards.append(("%d / %d" % (c["counts"]["auto"] + c["counts"]["partial"] + c["counts"]["remote"], c["runtime"]),
                      "runtime capabilities placed cloud-safe"))
    if shopware:
        bad = [x for x in shopware["xsd"] or [] if x["errors"]]
        errors = [d for d in shopware["findings"] if d["level"] == "error"]
        if shopware["xsd"] is None:
            cards.append(('<span class="%s">%d</span>' % ("ok" if not errors else "bad", len(errors)),
                          "Shopware rule errors; schemas not checked (no xmllint)"))
        else:
            ok = not bad and not errors
            cards.append(('<span class="%s">%s</span>' % (("ok", "valid") if ok else ("bad", "invalid")),
                          "for Shopware: %d files against its schemas, %d rule errors"
                          % (len(shopware["xsd"]), len(errors))))
    out.append('<div class="grid">%s</div>' % "".join(
        '<div class="card"><b>%s</b><span>%s</span></div>' % (b, e(t)) for b, t in cards))

    out.append("<h2>Where the capabilities run</h2>" + _bar([(t, s["tiers"][t]) for t in TIERS]))
    out.append("<h2>How much of each file is understood</h2>"
               + _bar([(m, s["modes"][m]["files"]) for m in ("lifted", "described", "carried")]))

    if plan:
        c = summarise(plan)["counts"]
        out.append("<h2>Placement as a cloud app</h2>" + _bar([(v, c[v]) for v in VERDICTS]))
        out.append('<div class="wrap"><table><tr><th>Verdict</th><th>Capability</th><th>Kind</th><th>What happens</th></tr>')
        order = dict((v, i) for i, v in enumerate(("blocked", "manual", "remote", "partial", "auto", "dropped")))
        for p in sorted(plan, key=lambda p: order[p["verdict"]]):
            out.append('<tr><td><span class="tag" style="background:var(--%s)">%s</span></td>'
                       "<td><code>%s</code></td><td class=k>%s</td><td>%s</td></tr>"
                       % (p["verdict"], p["verdict"], e(p["node"].split(":", 1)[-1].split("\\")[-1]),
                          e(p["kind"]), e(p["why"])))
        out.append("</table></div>")
    if contract and contract.get("webhooks"):
        out.append('<h2>What the app backend has to implement</h2><div class="wrap"><table>'
                   "<tr><th>Event</th><th>Endpoint</th><th>Original handler</th></tr>")
        for w in contract["webhooks"]:
            handlers = ", ".join("%s::%s" % ((h.get("class") or "").split("\\")[-1], h.get("method")) for h in w["handlers"])
            out.append("<tr><td><code>%s</code></td><td><code>%s</code></td><td>%s</td></tr>"
                       % (e(w["event"]), e(w["url"]), e(handlers)))
        out.append("</table></div>")

    if shopware:
        out.append("<h2>Checked against Shopware</h2>"
                   '<p class="sub">The app as Shopware would receive it, against %s: its XML schemas, and the '
                   "rules its installer applies (events offered to webhooks, privileges, configuration "
                   "components, translations, template blocks).</p>" % e(shopware["version"]))
        out.append('<div class="wrap"><table><tr><th>Result</th><th>File or rule</th><th>Detail</th></tr>')
        if shopware["xsd"] is None:
            out.append('<tr><td><span class="tag" style="background:var(--manual)">not checked</span></td>'
                       "<td>XML schemas</td><td>xmllint was not found on this machine.</td></tr>")
        for x in shopware["xsd"] or []:
            colour, word = ("blocked", "invalid") if x["errors"] else ("auto", "valid")
            out.append('<tr><td><span class="tag" style="background:var(--%s)">%s</span></td><td><code>%s</code></td>'
                       "<td>%s</td></tr>" % (colour, word, e(x["file"]),
                                             "<br>".join(e(line) for line in x["errors"][:5])
                                             or "valid against Shopware's %s schema" % e(x["schema"])))
        for d in shopware["findings"]:
            colour = {"error": "blocked", "warning": "manual"}.get(d["level"], "dropped")
            out.append('<tr><td><span class="tag" style="background:var(--%s)">%s</span></td>'
                       "<td class=k><code>%s</code></td><td>%s</td></tr>"
                       % (colour, e(d["level"]), e(d["code"]), e(d["message"])))
        out.append("</table></div>")

    if endpoints and endpoints[1]:
        out.append("<h2>Generated app backend</h2>"
                   '<p class="sub">One function per URL the app declares, behind a server that speaks the app '
                   "protocol: registration at <code>%s</code>, signature checks, signed answers.</p>"
                   % e(endpoints[0] or "-"))
        out.append('<div class="wrap"><table><tr><th>Type</th><th>Path</th><th>Function in handlers.py</th></tr>')
        for ep in endpoints[1]:
            out.append("<tr><td class=k>%s</td><td><code>%s</code></td><td><code>%s</code></td></tr>"
                       % (e(ep["type"]), e(ep["path"]), e(ep["fn"])))
        out.append("</table></div>")

    if obligations:
        out.append('<h2>Proof obligations in the Lean document</h2><div class="wrap"><table>'
                   "<tr><th>State</th><th>Theorem</th><th>Says</th></tr>")
        for o in obligations:
            out.append('<tr><td><span class="tag" style="background:var(--%s)">%s</span></td>'
                       "<td class=k><code>%s</code></td><td>%s</td></tr>"
                       % ("auto" if o["proved"] else "manual", "proved" if o["proved"] else "open",
                          e(o["name"]), e(o["text"])))
        out.append("</table></div>")

    if veyndo:
        manifest, steps, errors = veyndo
        counts = {}
        for st in steps:
            counts[st["verdict"]] = counts.get(st["verdict"], 0) + 1
        out.append("<h2>As a Veyndo app</h2>" + _bar([(v, counts.get(v, 0)) for v in VERDICTS]))
        out.append('<p class="sub">Package <code>%s</code> %s, runtime %s: %d entities, %d actions, %d surfaces, '
                   "%d settings, %d events. Rule check: %s.</p>"
                   % (e(manifest["id"]), e(manifest["version"]), e(manifest["runtime"]), len(manifest["entities"]),
                      len(manifest["actions"]), len(manifest.get("surfaces") or []),
                      len(manifest.get("settings") or []), len(manifest.get("events") or []),
                      "passed" if not errors else "%d violation(s)" % len(errors)))
        out.append('<div class="wrap"><table><tr><th>Verdict</th><th>Capability</th><th>Becomes</th><th>What happens</th></tr>')
        for st in steps:
            out.append('<tr><td><span class="tag" style="background:var(--%s)">%s</span></td><td class=k><code>%s</code></td>'
                       "<td><code>%s</code></td><td>%s</td></tr>"
                       % (st["verdict"], st["verdict"], e(st["node"].split(":", 1)[-1].split("\\")[-1]),
                          e(st["into"]), e(st["why"])))
        out.append("</table></div>")

    if g.diagnostics:
        out.append('<h2>Findings</h2><div class="wrap"><table><tr><th>Level</th><th>Code</th><th>Message</th></tr>')
        for d in g.diagnostics:
            out.append("<tr><td>%s</td><td class=k><code>%s</code></td><td>%s</td></tr>"
                       % (e(d["level"]), e(d["code"]), e(d["message"])))
        out.append("</table></div>")

    out.append('<h2>Capabilities</h2><div class="wrap"><table><tr><th>Tier</th><th>Kind</th><th>Name</th><th>Effects</th></tr>')
    rank = dict((t, i) for i, t in enumerate(("opaque", "native", "remote", "sandbox", "declarative", "inert")))
    for n in sorted(g.nodes.values(), key=lambda n: (rank.get(n.tier, 9), n.kind)):
        out.append('<tr><td><span class="tag" style="background:var(--%s)">%s</span></td><td class=k>%s</td>'
                   "<td><code>%s</code></td><td><code>%s</code></td></tr>"
                   % (n.tier, n.tier, e(n.kind), e(n.id.split(":", 1)[-1].split("\\")[-1]),
                      e(", ".join(n.effects[:8]) + (" ..." if len(n.effects) > 8 else ""))))
    out.append("</table></div>")

    surface = g.surface()
    if surface:
        out.append('<h2>Platform surface the extension depends on</h2><div class="wrap"><table>'
                   "<tr><th>Kind</th><th>Count</th><th>Symbols</th></tr>")
        for kind, names in surface.items():
            shown = ", ".join(names[:12]) + (" ... (+%d)" % (len(names) - 12) if len(names) > 12 else "")
            out.append("<tr><td class=k>%s</td><td>%d</td><td><code>%s</code></td></tr>" % (e(kind), len(names), e(shown)))
        out.append("</table></div>")
    out.append("</main></body></html>")
    return "\n".join(out).encode("utf-8")
