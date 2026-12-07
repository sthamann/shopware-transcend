"""The ZX intermediate representation.

A Graph holds three things:

  nodes  - typed capabilities (what the extension does)
  files  - one entry per file of the source package (where the bytes are)
  blobs  - content-addressed original bytes

Every source file has exactly one entry in ``files``; that is what makes the
decompiler total. The entry's ``mode`` says how much of it is understood:

  lifted     regenerated from node configuration (the model is complete)
  described  bytes carried, behaviour extracted into config and effects
  carried    bytes carried as they are
"""
from __future__ import annotations

import hashlib
import json

ZX_VERSION = "1.0"

# Where a capability runs. Placement is per node, not per extension.
TIERS = ("declarative", "sandbox", "remote", "native", "inert", "opaque")
CLOUD_SAFE = ("declarative", "sandbox", "remote", "inert")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def tree_digest(files):
    """Digest of a package: independent of archive order and timestamps."""
    h = hashlib.sha256()
    for path in sorted(files):
        h.update(path.encode("utf-8") + b"\0" + sha(files[path]).encode("ascii") + b"\n")
    return h.hexdigest()


class Node(object):
    __slots__ = ("id", "kind", "tier", "config", "effects", "deps", "files", "notes")

    def __init__(self, id, kind, tier, config=None):
        self.id = id
        self.kind = kind
        self.tier = tier
        self.config = config if config is not None else {}
        self.effects = []   # what it does:      "dal:read:product", "event:subscribe:order.written"
        self.deps = []      # what it leans on:  "service:...", "class:..."
        self.files = []     # paths it owns
        self.notes = []

    def effect(self, *effects):
        for e in effects:
            if e and e not in self.effects:
                self.effects.append(e)

    def dep(self, *deps):
        for d in deps:
            if d and d not in self.deps:
                self.deps.append(d)

    def to_json(self):
        d = {"id": self.id, "kind": self.kind, "tier": self.tier, "config": self.config}
        for key in ("effects", "deps", "files", "notes"):
            if getattr(self, key):
                d[key] = getattr(self, key)
        return d

    @classmethod
    def from_json(cls, d):
        n = cls(d["id"], d["kind"], d["tier"], d.get("config") or {})
        n.effects = list(d.get("effects", []))
        n.deps = list(d.get("deps", []))
        n.files = list(d.get("files", []))
        n.notes = list(d.get("notes", []))
        return n


class Graph(object):
    def __init__(self, name="", origin="unknown"):
        self.meta = {"zx": ZX_VERSION, "name": name, "version": "", "origin": origin,
                     "sourceDigest": "", "archiveRoot": ""}
        self.nodes = {}
        self.files = {}
        self.diagnostics = []
        self.blobs = {}

    # -- construction ------------------------------------------------------
    def add(self, kind, tier, name, config=None, id=None):
        base = id or "%s:%s" % (kind, name)
        nid, i = base, 1
        while nid in self.nodes:
            i += 1
            nid = "%s#%d" % (base, i)
        node = Node(nid, kind, tier, config)
        self.nodes[nid] = node
        return node

    def put_blob(self, data):
        h = sha(data)
        self.blobs[h] = data
        return h

    def diag(self, level, code, message, **ctx):
        d = {"level": level, "code": code, "message": message}
        d.update(ctx)
        self.diagnostics.append(d)

    # -- queries -----------------------------------------------------------
    def by_kind(self, *kinds):
        return [n for n in self.nodes.values() if n.kind in kinds]

    def first(self, kind):
        for n in self.nodes.values():
            if n.kind == kind:
                return n
        return None

    def edges(self):
        """Derived view: node -> external symbol, for tools that want a graph."""
        out = []
        for n in self.nodes.values():
            for e in n.effects:
                parts = e.split(":", 2)
                if len(parts) == 3:
                    out.append({"from": n.id, "rel": parts[0] + ":" + parts[1], "to": symbol_of(e)})
            for d in n.deps:
                out.append({"from": n.id, "rel": "uses", "to": d})
        return out

    def surface(self):
        """Every platform symbol the extension touches, grouped by kind."""
        groups = {}
        for n in self.nodes.values():
            for s in [symbol_of(e) for e in n.effects] + n.deps:
                if not s:
                    continue
                kind, _, name = s.partition(":")
                groups.setdefault(kind, set()).add(name)
        return dict((k, sorted(v)) for k, v in sorted(groups.items()))

    # -- serialisation -----------------------------------------------------
    def to_json(self):
        return {
            "zx": ZX_VERSION,
            "meta": self.meta,
            "nodes": [n.to_json() for n in self.nodes.values()],
            "files": self.files,
            "edges": self.edges(),
            "diagnostics": self.diagnostics,
        }

    @classmethod
    def from_json(cls, doc, blobs=None):
        g = cls()
        g.meta.update(doc.get("meta", {}))
        for d in doc.get("nodes", []):
            n = Node.from_json(d)
            g.nodes[n.id] = n
        g.files = doc.get("files", {})
        g.diagnostics = list(doc.get("diagnostics", []))
        g.blobs = dict(blobs or {})
        return g


_SYMBOL_KIND = {
    "dal": "entity", "event": "event", "service": "service", "twig": "template",
    "route": "route", "net": "host", "sql": "table", "admin": "admin", "cms": "cms",
    "script": "script-hook", "storefront": "storefront-plugin",
}


def symbol_of(effect):
    """'dal:read:product' -> 'entity:product'. Effects without an object give ''."""
    parts = effect.split(":", 2)
    if len(parts) < 3:
        return ""
    kind = _SYMBOL_KIND.get(parts[0])
    return "%s:%s" % (kind, parts[2]) if kind else ""
