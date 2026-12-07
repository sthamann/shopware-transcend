"""Return path: an edited Lean document back into the bundle.

    bundle + edited document  ->  updated bundle  ->  Shopware package

The document is compared with what the bundle exports today. Each difference
becomes one edit operation (see patch.py). Edits to ``zxSource`` change the
extension itself. Edits to ``zxTarget`` of a plugin change the projected app;
they are stored in the bundle, so the next projection keeps them.

What can be edited:

  props      of capabilities whose files are generated from the model (lifted)
  tier       of any capability
  verdict    of a source capability (the migration decision)
  deleting   a capability, by removing its definition or its list entry
  adding     a capability of a declarative kind, or an app script

Props of capabilities derived from code are read-only: the code is the source
of truth there, and a changed value is reported, not applied.
"""
from __future__ import annotations

from . import lean, studio
from .cloud import project
from .compile import compile_graph
from .decompile import decompile
from .patch import apply_ops, creatable


def _by_ref(doc, names):
    return dict((doc["caps"][n]["ref"], doc["caps"][n]) for n in names)


def diff(old, new, can_edit, side, log):
    """Operations that turn the capabilities `old` into `new` (both {ref: cap})."""
    ops = []
    for ref, cap in old.items():
        if ref not in new:
            ops.append({"op": "remove", "ref": ref})
    for ref, cap in new.items():
        before = old.get(ref)
        if before is None:
            if creatable(cap["kind"]):
                ops.append({"op": "add", "ref": ref, "kind": cap["kind"], "tier": cap["tier"],
                            "props": [list(p) for p in cap["props"]]})
            else:
                log.append(("skipped", ref, "capabilities of kind %s cannot be created from a document"
                            % (cap["kind"] or "?")))
            continue
        if cap["kind"] != before["kind"]:
            log.append(("skipped", ref, "the kind of a capability cannot be changed (%s -> %s)"
                        % (before["kind"], cap["kind"])))
        if cap["tier"] != before["tier"]:
            ops.append({"op": "tier", "ref": ref, "tier": cap["tier"]})
        if cap["verdict"] != before["verdict"]:
            if side == "source":
                ops.append({"op": "verdict", "ref": ref, "verdict": cap["verdict"]})
            else:
                log.append(("skipped", ref, "target capabilities have no verdict to change"))
        a, b = dict(before["props"]), dict(cap["props"])
        if a == b:
            continue
        if ref not in can_edit:
            if "source" in a and "source" in b and a["source"] != b["source"]:
                ops.append({"op": "source", "ref": ref, "value": b["source"]})
            if any(a.get(k) != b.get(k) for k in set(a) | set(b) if k != "source"):
                log.append(("skipped", ref, "props are derived from code and read-only"))
            continue
        for path, value in cap["props"]:
            if a.get(path) != value:
                ops.append({"op": "set", "ref": ref, "path": path, "value": value})
        # Remove from the back, so list positions stay valid while deleting.
        for path, _ in reversed(before["props"]):
            if path not in b:
                ops.append({"op": "unset", "ref": ref, "path": path})
    return ops


def _refresh(g):
    """Read the package again after a source file changed, so config, effects and tiers follow the new text.

    Decisions stored in the bundle stay: placements, work on the target, the digest of the original package,
    and tiers that were set by hand."""
    fresh = decompile(compile_graph(g), g.meta.get("name") or "", g.meta.get("archiveRoot") or "")
    for key in ("placement", "appPatch", "sourceDigest"):
        if key in g.meta:
            fresh.meta[key] = g.meta[key]
    touched = g.meta.pop("_touched", set())
    for nid, node in fresh.nodes.items():
        if nid in g.nodes and nid not in touched:
            node.tier = g.nodes[nid].tier
    g.meta, g.nodes, g.files, g.blobs, g.diagnostics = fresh.meta, fresh.nodes, fresh.files, fresh.blobs, \
        fresh.diagnostics


def apply(g, document):
    """Apply an edited document to the graph `g` in place.

    -> {"log": [(what, ref, detail)], "ops": {"source": [...], "target": [...]}, "app": projected graph,
        "plan": ..., "contract": ..., "document": re-exported SpecGraph, "model": ...}
    """
    base_app, base_plan, _ = project(g)
    base_doc, base = lean.specgraph(g, base_plan, base_app)
    old, new = lean.read(base_doc), lean.read(document)
    log = []
    # What the Studio changed in the Shopware view. The view shows the target; for an app that is the source.
    view_ops = studio.changes(base_doc, document, base["view"], base_app, log) if isinstance(document, dict) else []

    editable_source = set(c["ref"] for c in base["source"] if c["editable"])
    source_ops = diff(_by_ref(old, old["source"]), _by_ref(new, new["source"]), editable_source, "source", log)
    if base["same"]:
        source_ops += view_ops
    apply_ops(g, source_ops, log)
    if any(op["op"] == "source" for op in source_ops):
        g.meta["_touched"] = set(op["ref"] for op in source_ops if op["op"] == "source")
        _refresh(g)

    target_ops = []
    if not base["same"]:
        if not new["same"]:
            editable_target = set(c["ref"] for c in base["target"] if c["editable"])
            target_ops = diff(_by_ref(old, old["target"]), _by_ref(new, new["target"]), editable_target, "target", log)
        target_ops += view_ops
        if target_ops:
            g.meta["appPatch"] = list(g.meta.get("appPatch") or []) + target_ops
            log += [("target", op["ref"], " ".join(str(op[k]) for k in ("op", "path", "value", "tier") if k in op)[:200])
                    for op in target_ops]

    app, plan, contract = project(g)
    for entry in contract.get("patchLog") or []:
        if entry[0] == "skipped":
            log.append(tuple(entry))
    doc, m = lean.specgraph(g, plan, app)
    return {"log": log, "ops": {"source": source_ops, "target": target_ops}, "app": app, "plan": plan,
            "contract": contract, "document": doc, "model": m}
