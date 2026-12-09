"""Lean bridge: a ZX graph as a LeanUI SpecGraph and as Lean 4 source.

One document, two spellings:

  <name>.leanui.json   a LeanUI SpecGraph ({title, nodes, edges}) for the Studio
  <name>.lean          the Lean 4 module those nodes stand for

Every capability is a Lean definition of type ``ZxCap``. ``zxSource`` lists the
capabilities of the extension, ``zxTarget`` those of the app it is projected
to. The theorems state what a finished migration has to satisfy. A theorem
proved by ``decide`` holds for this document; one closed with ``sorry`` is an
open obligation: the statement is false until the document is changed.

``read`` parses either spelling back, so the document can be edited in the
Studio, in a text editor or by an agent and then applied to the bundle
(see apply.py).
"""
from __future__ import annotations

import glob
import hashlib
import os
import re
import shutil
import subprocess
import tempfile

from .cloud import LIFECYCLE_EVENT, entity_renames, own_events, project
from .compile import compile_graph
from .ir import TIERS, tree_digest
from . import shopware as sw
from . import studio
from .patch import flatten

VERDICTS = ("auto", "partial", "remote", "manual", "blocked", "dropped")
# Constructor names carry a prefix: `opaque` and `partial` are Lean keywords.
TIER_CTOR = dict((t, "t" + t.capitalize()) for t in TIERS)
VERDICT_CTOR = dict((v, "v" + v.capitalize()) for v in VERDICTS)
_TIER_OF = dict((c, t) for t, c in TIER_CTOR.items())
_VERDICT_OF = dict((c, v) for v, c in VERDICT_CTOR.items())

RESERVED = frozenset("""abbrev at attribute axiom by calc class def deriving do else end example extends
export false for from fun have if import in inductive infix infixl infixr instance let macro match mutual
namespace notation open opaque partial postfix prefix private protected section set_option show structure
syntax then theorem true universe unsafe using variable where with Type Prop Sort""".split())
_ENTITY_EVENT = re.compile(r"^([a-z0-9_]+)\.(written|deleted)$")
SUMMARY = 10          # props shown for a capability that is described, not lifted
# `decide` evaluates the statement by unfolding the list functions. Lean's default recursion limit
# stops that at a few hundred capabilities, so every proof raises it (checked against Lean 4.37).
DECIDE = "set_option maxRecDepth 1000000 in decide"


# -- Lean text ---------------------------------------------------------------
def ident(text, fallback="item"):
    s = re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9_]+", "_", text or "")).strip("_") or fallback
    if s[0].isdigit():
        s = "_" + s
    return s + "_" if s in RESERVED else s


def lstr(text):
    out = []
    for ch in text:
        o = ord(ch)
        if ch in '\\"':
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif o < 32 or o == 127:
            out.append("\\x%02x" % o)
        else:
            out.append(ch)
    return '"%s"' % "".join(out)


def _nats(values):
    return "[%s]" % ", ".join(str(v) for v in values)


def _cap_body(c):
    lines = ["{ key := %d," % c["key"], "  ref := %s," % lstr(c["ref"]), "  kind := %s," % lstr(c["kind"]),
             "  tier := ZxTier.%s," % TIER_CTOR[c["tier"]], "  verdict := ZxVerdict.%s," % VERDICT_CTOR[c["verdict"]]]
    if c["props"]:
        lines.append("  props := [")
        last = len(c["props"]) - 1
        for i, (k, v) in enumerate(c["props"]):
            lines.append("    (%s, %s)%s" % (lstr(k), lstr(v), "," if i < last else ""))
        lines.append("  ],")
    else:
        lines.append("  props := [],")
    lines += ["  events := %s," % _nats(c["events"]), "  needs := %s," % _nats(c["needs"]),
              "  grants := %s }" % _nats(c["grants"])]
    return "\n".join(lines)


# -- the model ---------------------------------------------------------------
class _Table(object):
    def __init__(self):
        self.ids = {}

    def __call__(self, name):
        return self.ids.setdefault(name, len(self.ids) + 1)

    def rows(self):
        return sorted((i, name) for name, i in self.ids.items())


SOURCE_KINDS = ("app.script", "storefront.template")
SOURCE_LIMIT = 16384


def source_text(g, n):
    """Text of a small sandboxed source file (app script, Twig template), or None. Editable as a prop."""
    if n.kind not in SOURCE_KINDS or len(n.files) != 1:
        return None
    entry = g.files.get(n.files[0]) or {}
    data = g.blobs.get(entry.get("blob"))
    if entry.get("mode") != "described" or data is None or len(data) > SOURCE_LIMIT:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def editable(g, n):
    """Is the node's configuration what its files are generated from?"""
    return any(g.files.get(p, {}).get("mode") == "lifted" for p in n.files)


def _caps(g, verdicts, prefix, events, privs, renamed, used):
    plugin = g.meta.get("origin") != "shopware-app"
    out = []
    for key, n in enumerate(g.nodes.values(), 1):
        ev = [e.split(":", 2)[2] for e in n.effects if e.startswith("event:subscribe:")]
        if n.kind == "php.plugin-class":
            ev += [LIFECYCLE_EVENT[m] for m in n.config.get("lifecycle") or [] if m in LIFECYCLE_EVENT]
        needs, grants = [], []
        if n.kind == "app.webhook":
            # What Shopware demands before it delivers the event.
            needs += sw.hookable(n.config.get("event") or "") or []
        elif n.kind == "app.mcp-tool":
            value = (n.config.get("required-privileges") or {}).get("privilege")
            needs += [p for p in (value if isinstance(value, list) else [value] if value else []) if isinstance(p, str)]
        elif plugin and (n.kind.startswith("php.") or n.kind == "native.vendor"):
            for e in n.effects:
                p = e.split(":", 2)
                if p[0] == "dal" and len(p) == 3 and p[2] != "scheduled_task":
                    entity = renamed.get(p[2], p[2])
                    needs += [entity + ":" + op for op in
                              {"read": ["read"], "write": ["create", "update"], "delete": ["delete"]}.get(p[1], [])]
        if n.kind == "app.permissions":
            # As Shopware computes them: create, update and delete include read, <crud> is all four.
            grants += [p for p in sw.granted(n.config) if isinstance(p, str)]
        can_edit = editable(g, n)
        props = flatten(n.config) if n.config else []
        if not can_edit and len(props) > SUMMARY:
            props = props[:SUMMARY] + [("(more)", "%d further values in the bundle" % (len(props) - SUMMARY))]
        text = source_text(g, n)
        if text is not None:
            props = props + [("source", text)]
        name = ident("%s_%s_%s" % (prefix, n.kind.split(".", 1)[-1], re.split(r"[\\/:]", n.id.rstrip("\\/"))[-1]))
        base, i = name, 1
        while name in used:
            i += 1
            name = "%s_%d" % (base, i)
        used.add(name)
        out.append({
            "def": name, "key": key, "ref": n.id, "kind": n.kind, "tier": n.tier,
            "verdict": verdicts.get(n.id, "auto"), "props": props, "editable": can_edit,
            "events": [events(e) for e in dict.fromkeys(ev)],
            "needs": [privs(p) for p in dict.fromkeys(needs)],
            "grants": [privs(p) for p in dict.fromkeys(grants)],
            "doc": "%s, %s%s" % (n.kind, n.tier, "" if can_edit else
                                 ". The prop \"source\" is the file's text and can be edited; the others are derived from it"
                                 if text is not None else ". Derived from code: props are read-only"),
        })
    return out


def model(g, plan=None, app=None, host_events=()):
    """Everything the document says, as plain data. `check` evaluates the same statements.
    `host_events`: the events the plugin's own handlers receive in a PHP host (zx host), none without one."""
    if plan is None or app is None:
        app, plan, _ = project(g)
    events, privs, used = _Table(), _Table(), set()
    renamed, _ = entity_renames(g)
    verdicts = dict((p["node"], p["verdict"]) for p in plan)
    source = _caps(g, verdicts, "cap", events, privs, renamed, used)
    target = source if app is g else _caps(app, {}, "app", events, privs, {}, used)
    internal = [events(e) for e in sorted(own_events(g))]
    hosted = [events(e) for e in sorted(set(host_events))]
    return {
        "title": ident(g.meta.get("name") or "Extension", "Extension"),
        "name": g.meta.get("name") or "", "origin": g.meta.get("origin") or "",
        "source": source, "target": target, "same": app is g, "internal": internal, "host": hosted,
        "hooked": [e for c in target for e in c["events"]],
        "granted": [p for c in target for p in c["grants"]],
        "events": events.rows(), "privileges": privs.rows(),
        "offered": [i for i, name in events.rows() if sw.hookable(name) is not None],
        "shopware": sw.version(),
        "sourceDigest": g.meta.get("sourceDigest") or "",
        "outputDigest": tree_digest(compile_graph(g)),
    }


def check(m):
    """The theorems, evaluated in Python. -> {theorem name: holds}"""
    keep, granted = set(m["hooked"]) | set(m["internal"]) | set(m.get("host") or ()), set(m["granted"])
    deferred = ("manual", "blocked", "dropped")

    def ascending(caps):
        keys = [c["key"] for c in caps]
        return all(a < b for a, b in zip([0] + keys, keys))

    return {
        "hooked_is_what_the_target_declares": True,
        "granted_is_what_the_target_declares": True,
        "keys_identify_capabilities": ascending(m["source"]) and ascending(m["target"]),
        "target_is_cloud_safe": all(c["tier"] not in ("native", "opaque") for c in m["target"]),
        "no_event_is_lost": all(c["verdict"] in deferred or set(c["events"]) <= keep for c in m["source"]),
        "data_access_is_granted": all(set(c["needs"]) <= granted for c in m["source"] + m["target"]),
        "webhooks_exist_in_shopware": set(m["hooked"]) <= set(m["offered"]),
        "everything_is_understood": all(c["tier"] != "opaque" for c in m["source"]),
        "migration_is_complete": all(c["verdict"] not in ("manual", "blocked") for c in m["source"]),
    }


THEOREMS = (
    ("hooked_is_what_the_target_declares", "zxSame (zxEvents zxTarget) zxHooked = true",
     "zxHooked lists exactly the events the target capabilities declare."),
    ("granted_is_what_the_target_declares", "zxSame (zxGrants zxTarget) zxGranted = true",
     "zxGranted lists exactly the privileges the target capabilities grant."),
    ("keys_identify_capabilities", "(zxAbove 0 zxSource && zxAbove 0 zxTarget) = true",
     "Keys rise strictly, so no two capabilities of a list share one."),
    ("target_is_cloud_safe", "zxAll zxCloudSafe zxTarget = true",
     "Nothing in the target runs native or unknown code inside the shop."),
    ("no_event_is_lost", "zxAll (zxKeepsEvents (zxHooked ++ zxInternalEvents ++ zxHostEvents)) zxSource = true",
     "Every event a source capability subscribes to is a webhook of the target, an internal event or an event "
     "its handler receives in the PHP host, unless the capability is deferred (manual, blocked, dropped)."),
    ("data_access_is_granted",
     "(zxAll (zxMayAccess zxGranted) zxSource && zxAll (zxMayAccess zxGranted) zxTarget) = true",
     "Every privilege a capability needs is granted by the target."),
    ("webhooks_exist_in_shopware", "zxSubset zxHooked zxOffered = true",
     "Every webhook of the target listens to an event that the Shopware version in zxShopware offers."),
    ("everything_is_understood", "zxAll zxUnderstood zxSource = true",
     "No source capability is opaque."),
    ("migration_is_complete", "zxAll zxSettled zxSource = true",
     "No source capability is left manual or blocked."),
)

_TYPES = (
    ("ZxTier", "inductive", "\n".join("| " + TIER_CTOR[t] for t in TIERS), "DecidableEq, Repr",
     "Where a capability runs."),
    ("ZxVerdict", "inductive", "\n".join("| " + VERDICT_CTOR[v] for v in VERDICTS), "DecidableEq, Repr",
     "What the projection to an app decided for a capability."),
    ("ZxCap", "structure", "key : Nat\nref : String\nkind : String\ntier : ZxTier\nverdict : ZxVerdict\n"
     "props : List (String × String)\nevents : List Nat\nneeds : List Nat\ngrants : List Nat", "",
     "One capability. events, needs and grants index zxEventNames and zxPrivilegeNames."),
)

_RULES = (
    ("zxAll", "(p : ZxCap → Bool) (cs : List ZxCap)", "Bool",
     "match cs with\n| [] => true\n| c :: rest => p c && zxAll p rest"),
    ("zxHas", "(x : Nat) (xs : List Nat)", "Bool",
     "match xs with\n| [] => false\n| y :: rest => Nat.beq x y || zxHas x rest"),
    ("zxSubset", "(xs ys : List Nat)", "Bool",
     "match xs with\n| [] => true\n| x :: rest => zxHas x ys && zxSubset rest ys"),
    ("zxSame", "(xs ys : List Nat)", "Bool",
     "match xs, ys with\n| [], [] => true\n| x :: xr, y :: yr => Nat.beq x y && zxSame xr yr\n| _, _ => false"),
    ("zxEvents", "(cs : List ZxCap)", "List Nat",
     "match cs with\n| [] => []\n| c :: rest => c.events ++ zxEvents rest"),
    ("zxGrants", "(cs : List ZxCap)", "List Nat",
     "match cs with\n| [] => []\n| c :: rest => c.grants ++ zxGrants rest"),
    ("zxAbove", "(prev : Nat) (cs : List ZxCap)", "Bool",
     "match cs with\n| [] => true\n| c :: rest => Nat.blt prev c.key && zxAbove c.key rest"),
    ("zxCloudSafe", "(c : ZxCap)", "Bool",
     "match c.tier with\n| ZxTier.tNative => false\n| ZxTier.tOpaque => false\n| _ => true"),
    ("zxUnderstood", "(c : ZxCap)", "Bool", "match c.tier with\n| ZxTier.tOpaque => false\n| _ => true"),
    ("zxSettled", "(c : ZxCap)", "Bool",
     "match c.verdict with\n| ZxVerdict.vManual => false\n| ZxVerdict.vBlocked => false\n| _ => true"),
    ("zxDeferred", "(c : ZxCap)", "Bool",
     "match c.verdict with\n| ZxVerdict.vManual => true\n| ZxVerdict.vBlocked => true\n"
     "| ZxVerdict.vDropped => true\n| _ => false"),
    ("zxKeepsEvents", "(kept : List Nat) (c : ZxCap)", "Bool", "zxDeferred c || zxSubset c.events kept"),
    ("zxMayAccess", "(granted : List Nat) (c : ZxCap)", "Bool", "zxSubset c.needs granted"),
)


def _names(rows):
    if not rows:
        return "[]"
    return "[\n%s\n]" % ",\n".join("  (%d, %s)" % (i, lstr(name)) for i, name in rows)


def _wrap(names, width=4):
    if not names:
        return "[]"
    rows = [", ".join(names[i:i + width]) for i in range(0, len(names), width)]
    return "[\n%s\n]" % ",\n".join("  " + r for r in rows)


# -- SpecGraph ---------------------------------------------------------------
def _nid(name):
    return "zx_" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:12]


def specgraph(g, plan=None, app=None, host_events=()):
    """-> (LeanUI SpecGraph, model). model["view"] binds the Shopware view nodes to configuration."""
    if plan is None or app is None:
        app, plan, _ = project(g)
    m = model(g, plan, app, host_events)
    holds = check(m)
    nodes, edges, col = [], [], {}       # col: section -> its nodes, in order

    def place(section, name, node):
        node.update({"id": _nid(section + "/" + name), "name": name, "x": 0, "y": 0})
        col.setdefault(section, []).append(node)
        nodes.append(node)
        return node["id"]

    def edge(a, port_a, b, port_b):
        edges.append({"id": "e%d" % (len(edges) + 1), "fromNode": a, "fromPort": port_a,
                      "toNode": b, "toPort": port_b})

    def define(section, name, params, ret, body, doc=""):
        return place(section, name, {"category": "lean", "kind": "lean_def", "declKind": "def", "params": params,
                                     "returnType": ret, "body": body, "docComment": doc})

    types = {}
    for name, decl, body, deriving, doc in _TYPES:
        types[name] = place("types", name, {"category": "lean", "kind": "lean_type", "declKind": decl,
                                            "typeParams": "", "body": body, "derivingList": deriving,
                                            "docComment": doc})
    edge(types["ZxTier"], "type", types["ZxCap"], "deps")
    edge(types["ZxVerdict"], "type", types["ZxCap"], "deps")
    for name, params, ret, body in _RULES:
        define("rules", name, params, ret, body)

    define("tables", "zxEventNames", "", "List (Nat × String)", _names(m["events"]), "Event behind each event number.")
    define("tables", "zxPrivilegeNames", "", "List (Nat × String)", _names(m["privileges"]),
           "Privilege behind each privilege number.")
    define("tables", "zxSourceDigest", "", "String", lstr(m["sourceDigest"]), "Digest of the package that was read.")
    define("tables", "zxOutputDigest", "", "String", lstr(m["outputDigest"]),
           "Digest of the package this document compiles to.")
    define("tables", "zxShopware", "", "String", lstr(m["shopware"]),
           "The Shopware version whose events, entities and hooks this document was checked against.")
    tables = {}
    for name, values, doc in (("zxHooked", m["hooked"], "Events the target receives as webhooks."),
                              ("zxInternalEvents", m["internal"], "Events the extension dispatches itself."),
                              ("zxHostEvents", m.get("host") or [],
                               "Events the plugin's own handlers receive in the PHP host (zx host), through a bus hook "
                               "in the request or as a webhook. Empty in a document without a host."),
                              ("zxGranted", m["granted"], "Privileges the target grants."),
                              ("zxOffered", m["offered"],
                               "Events of zxEventNames that the Shopware version in zxShopware offers to webhooks.")):
        tables[name] = define("tables", name, "", "List Nat", _nats(values), doc)

    lists = {}
    for section, list_name, caps in (("source", "zxSource", m["source"]), ("target", "zxTarget", m["target"])):
        if list_name == "zxTarget" and m["same"]:
            lists[list_name] = define("target", list_name, "", "List ZxCap", "zxSource",
                                      "The extension is an app already: source and target are the same.")
            edge(lists["zxSource"], "fn", lists[list_name], "deps")
            continue
        ids = [define(section, c["def"], "", "ZxCap", _cap_body(c), c["doc"]) for c in caps]
        lists[list_name] = define(section, list_name, "", "List ZxCap", _wrap([c["def"] for c in caps]),
                                  "The extension as it was read." if list_name == "zxSource"
                                  else "The app the extension is projected to.")
        edge(types["ZxCap"], "type", lists[list_name], "deps")
        for i in ids:
            edge(i, "fn", lists[list_name], "deps")

    def theorem(name, statement, text, proved, tactic=DECIDE):
        tid = place("proofs", name, {
            "category": "lean", "kind": "lean_theorem", "declKind": "theorem", "params": "",
            "statement": statement, "proofMode": "tactic", "tactics": tactic if proved else "sorry",
            "description": text if proved else "OPEN. " + text})
        for dep in ("zxSource", "zxTarget"):
            if dep in statement:
                edge(lists[dep], "fn", tid, "deps")
        for dep, did in tables.items():
            if dep in statement:
                edge(did, "fn", tid, "deps")

    for name, statement, text in THEOREMS:
        theorem(name, statement, text, holds[name])
    if m["sourceDigest"] and m["sourceDigest"] == m["outputDigest"]:
        theorem("round_trip_is_lossless", "zxSourceDigest = zxOutputDigest",
                "The document compiles back to the package it was read from. The digests are recorded by "
                "the recompiler; Lean checks that they agree.", True, "rfl")

    # The Shopware view: forms, tables and cards of the target app, its entities, a plugin's services.
    view, entities, logic = studio.build(app, lambda n: editable(app, n), None if m["same"] else g)
    m["view"] = view.bind
    m["shown"] = sorted(view.shown)
    for section, members in (("domain", entities), ("logic", logic)):
        for node in members:
            col.setdefault(section, []).append(node)
            nodes.append(node)
    edges += view.edges

    # Layout: the Shopware view first, then one column block per section; long sections wrap into columns.
    labels = {"types": "Types", "rules": "Rules", "tables": "Tables", "source": "Source: " + m["name"],
              "target": "Target app", "proofs": "Proof obligations", "domain": "Entities",
              "logic": "Plugin services (PHP), view only"}
    colors = {"proofs": "#16a34a", "source": "#c2410c", "target": "#2563eb", "domain": "#0ea5e9", "logic": "#8b5cf6"}
    x0 = 0
    if view.view_nodes:
        for node in view.view_nodes:
            node["x"], node["y"] = node["x"] + 40, node["y"] + 110
            nodes.append(node)
        nodes.append({"id": _nid("group/view"), "category": "organization", "kind": "group",
                      "name": "Shopware view: " + m["name"], "x": 0, "y": 40, "width": view.width + 80,
                      "height": max(n["y"] for n in view.view_nodes) + 200, "color": "#189eff"})
        x0 = view.width + 240
    for section, members in col.items():
        step_y = 240 if section in ("domain", "logic") else 120
        rows = max(12, int((len(members) * 1.5) ** 0.5) + 1)
        for i, node in enumerate(members):
            node["x"], node["y"] = x0 + 40 + (i // rows) * 260, 110 + (i % rows) * step_y
        width = 80 + ((len(members) - 1) // rows + 1) * 260
        nodes.append({"id": _nid("group/" + section), "category": "organization", "kind": "group",
                      "name": labels[section], "x": x0, "y": 40, "width": width,
                      "height": 110 + min(rows, len(members)) * step_y, "color": colors.get(section, "#64748b")})
        x0 += width + 160
    return {"title": m["title"], "nodes": nodes, "edges": edges}, m


def obligations(doc):
    """-> [{name, statement, proved, text}] for the theorems of a document."""
    return [{"name": n["name"], "statement": n["statement"], "proved": n["tactics"].strip() != "sorry",
             "text": (n.get("description") or "").replace("OPEN. ", "", 1)}
            for n in doc["nodes"] if n.get("kind") == "lean_theorem"]


def lean_source(doc):
    """The Lean 4 module of a SpecGraph: the same text LeanUI emits for these node kinds."""
    title = ident(doc.get("title") or "Extension", "Extension")
    out = ["/-!", "  # %s" % title, "  A Shopware extension as a ZX capability graph.",
           "  Generated by `zx lean`. Edit it and run `zx apply` to build the package.", "-/", "",
           "namespace %s" % title, ""]

    def doc_comment(text):
        text = (text or "").strip().replace("-/", "- /")
        return ["/-- %s -/" % text] if text else []

    for n in doc["nodes"]:
        if n.get("kind") != "lean_type":
            continue
        out += doc_comment(n.get("docComment"))
        if n["declKind"] == "abbrev":
            out.append("abbrev %s := %s" % (n["name"], n["body"].strip()))
        else:
            out.append("%s %s where" % (n["declKind"], n["name"]))
            out += ["  " + line.strip() for line in n["body"].split("\n") if line.strip()]
            if n.get("derivingList", "").strip():
                out.append("  deriving " + n["derivingList"].strip())
        out.append("")
    for n in doc["nodes"]:
        if n.get("kind") != "lean_def":
            continue
        out += doc_comment(n.get("docComment"))
        params = " " + n["params"].strip() if n.get("params", "").strip() else ""
        out.append("def %s%s : %s :=" % (n["name"], params, n["returnType"].strip()))
        out += ["  " + line for line in n["body"].split("\n")]
        out.append("")
    for n in doc["nodes"]:
        if n.get("kind") != "lean_theorem":
            continue
        out += doc_comment(n.get("description"))
        out.append("theorem %s :\n    %s := by" % (n["name"], n["statement"].strip()))
        out += ["  " + line.strip() for line in n["tactics"].split("\n") if line.strip()]
        out.append("")
    out += ["end %s" % title, ""]
    return "\n".join(out)


# -- reading a document back -------------------------------------------------
_TOKEN = re.compile(r"""\s+|--[^\n]*|/-.*?-/|(?P<str>"(?:[^"\\]|\\.)*")|(?P<num>\d+)|(?P<op>:=|[{}\[\](),])|
                        (?P<id>\.?[A-Za-z_][A-Za-z0-9_.'!?]*)|(?P<bad>.)""", re.S | re.X)
_ESCAPE = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'"}


class LeanSyntax(ValueError):
    pass


def _unquote(lit):
    out, i, s = [], 0, lit[1:-1]
    while i < len(s):
        if s[i] != "\\":
            out.append(s[i])
            i += 1
            continue
        c = s[i + 1]
        if c == "x":
            out.append(chr(int(s[i + 2:i + 4], 16)))
            i += 4
        elif c == "u":
            end = s.index("}", i)
            out.append(chr(int(s[i + 3:end], 16)))
            i = end + 1
        else:
            out.append(_ESCAPE.get(c, c))
            i += 2
    return "".join(out)


def parse_term(text):
    """A Lean term made of strings, numbers, names, lists, tuples and structure instances."""
    toks = [(m.lastgroup, m.group(m.lastgroup)) for m in _TOKEN.finditer(text) if m.lastgroup]
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else ("end", "")

    def take(value=None):
        kind, tok = peek()
        if kind == "end" or kind == "bad" or (value is not None and tok != value):
            raise LeanSyntax("expected %s, found %r" % (value or "a term", tok or "end of text"))
        pos[0] += 1
        return kind, tok

    def seq(close):
        items = []
        while peek()[1] != close:
            items.append(term())
            if peek()[1] == ",":
                take()
        take(close)
        return items

    def term():
        kind, tok = take()
        if kind == "str":
            return _unquote(tok)
        if kind == "num":
            return int(tok)
        if kind == "id":
            return ("name", tok)
        if tok == "[":
            return seq("]")
        if tok == "(":
            return tuple(seq(")"))
        if tok == "{":
            fields = {}
            while peek()[1] != "}":
                _, name = take()
                take(":=")
                fields[name] = term()
                if peek()[1] == ",":
                    take()
            take("}")
            return fields
        raise LeanSyntax("unexpected %r" % tok)

    value = term()
    if peek()[0] != "end":
        raise LeanSyntax("unexpected %r after the term" % peek()[1])
    return value


_DEF = re.compile(r"^def\s+([A-Za-z_][A-Za-z0-9_']*)\s*:\s*(ZxCap|List ZxCap)\s*:=[ \t]*(.*)$")


def _decls(document):
    """-> [(name, type, body)] for the capability and list definitions of either spelling."""
    if isinstance(document, dict):
        return [(n.get("name", ""), (n.get("returnType") or "").strip(), n.get("body") or "")
                for n in document.get("nodes", []) if n.get("kind") == "lean_def"
                and (n.get("returnType") or "").strip() in ("ZxCap", "List ZxCap")]
    out, cur = [], None
    for line in document.split("\n"):
        m = _DEF.match(line)
        if m:
            cur = [m.group(1), m.group(2), [m.group(3)]]
            out.append(cur)
        elif cur is not None and (not line.strip() or line[0] in " \t"):
            cur[2].append(line)
        else:
            cur = None
    return [(name, typ, "\n".join(body)) for name, typ, body in out]


def _ctor(value, table, what, name):
    ctor = value[1].split(".")[-1] if isinstance(value, tuple) and value and value[0] == "name" else None
    if ctor not in table:
        raise LeanSyntax("%s: %r is not a %s" % (name, value, what))
    return table[ctor]


def read(document):
    """-> {"caps": {def name: cap}, "source": [def names], "target": [def names]}"""
    caps, lists = {}, {}
    for name, typ, body in _decls(document):
        try:
            value = parse_term(body)
        except LeanSyntax as e:
            raise LeanSyntax("%s: %s" % (name, e))
        if typ == "List ZxCap":
            lists[name] = value
            continue
        if not isinstance(value, dict) or not isinstance(value.get("ref"), str):
            raise LeanSyntax("%s: a capability is a structure instance with a ref" % name)
        props = []
        for pair in value.get("props") or []:
            if not (isinstance(pair, tuple) and len(pair) == 2 and all(isinstance(x, str) for x in pair)):
                raise LeanSyntax("%s: props are pairs of strings" % name)
            props.append(pair)
        caps[name] = {"def": name, "ref": value["ref"], "kind": value.get("kind") or "",
                      "tier": _ctor(value.get("tier"), _TIER_OF, "tier", name),
                      "verdict": _ctor(value.get("verdict"), _VERDICT_OF, "verdict", name), "props": props}

    def members(list_name):
        value = lists.get(list_name, [])
        if isinstance(value, tuple) and value and value[0] == "name":      # zxTarget := zxSource
            return members(value[1])
        return [v[1] for v in value if isinstance(v, tuple) and v and v[0] == "name" and v[1] in caps]

    if "zxSource" not in lists:
        raise LeanSyntax("the document has no zxSource list")
    return {"caps": caps, "source": members("zxSource"), "target": members("zxTarget"),
            "same": isinstance(lists.get("zxTarget"), tuple)}


# -- the Lean kernel ---------------------------------------------------------
def kernel():
    """Path of a Lean 4 binary, or None. Looked up in $ZX_LEAN, PATH, ~/.elan/bin and ./.lean/."""
    found = [os.environ.get("ZX_LEAN"), shutil.which("lean"), os.path.expanduser("~/.elan/bin/lean")]
    found += sorted(glob.glob(os.path.join(os.getcwd(), ".lean", "*", "bin", "lean")))
    # elan's shim answers only when a default toolchain is set; an installed toolchain works without one
    found += sorted(glob.glob(os.path.expanduser("~/.elan/toolchains/*/bin/lean")), reverse=True)
    for path in found:
        if path and os.path.isfile(path) and os.access(path, os.X_OK) and _answers(path):
            return path
    return None


_ANSWERS = {}


def _answers(path):
    """Does this binary run? A shim without a toolchain exits with an error and checks nothing."""
    if path not in _ANSWERS:
        try:
            run = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=60)
            _ANSWERS[path] = run.returncode == 0 and "Lean" in run.stdout
        except (OSError, subprocess.TimeoutExpired):
            _ANSWERS[path] = False
    return _ANSWERS[path]


def kernel_check(text, binary=None, timeout=900):
    """Let Lean check a module. -> {"ok", "version", "open", "errors", "output"}; None when there is no Lean.

    ok: Lean accepted every definition and every proof. open: theorems left as `sorry`."""
    binary = binary or kernel()
    if not binary:
        return None
    folder = tempfile.mkdtemp(prefix="zx-lean-")
    path = os.path.join(folder, "Document.lean")
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        version = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=60).stdout.strip()
        run = subprocess.run([binary, path], capture_output=True, text=True, timeout=timeout)
        output = (run.stdout + run.stderr).replace(path, "Document.lean")
        errors = [line for line in output.split("\n") if ": error" in line]
        return {"ok": run.returncode == 0 and not errors, "version": version,
                "open": output.count("declaration uses `sorry`") + output.count("declaration uses 'sorry'"),
                "errors": errors, "output": output}
    except subprocess.TimeoutExpired:
        return {"ok": False, "version": "", "open": 0, "errors": ["Lean did not finish in %d s" % timeout], "output": ""}
    finally:
        shutil.rmtree(folder, ignore_errors=True)
