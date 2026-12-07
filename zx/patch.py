"""Edit operations on a graph.

The return path from a Lean document is a list of small operations. The same
list is stored in a plugin bundle (``meta.appPatch``) so that work done on the
projected app survives the next projection.

  {"op": "set",     "ref": id, "path": "label.default", "value": "text"}
  {"op": "unset",   "ref": id, "path": "label.de-DE"}
  {"op": "tier",    "ref": id, "tier": "sandbox"}
  {"op": "verdict", "ref": id, "verdict": "auto"}
  {"op": "remove",  "ref": id}
  {"op": "add",     "ref": id, "kind": "app.webhook", "tier": "remote", "props": [[path, value], ...]}
  {"op": "source",  "ref": id, "value": "{% block ... %}"}      replaces the text of the capability's file

A "set" may carry "json": true (the value is JSON, e.g. a whole list) or false (the value is text, whatever
was there before). Without it the value keeps the JSON type of what it replaces.
"""
from __future__ import annotations

import json

from . import liftxml, schemas
from .ir import TIERS

SEP = "."


def _esc(key):
    return str(key).replace("%", "%25").replace(".", "%2E")


def _unesc(key):
    return key.replace("%2E", ".").replace("%25", "%")


def _scalar(v):
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def flatten(value, prefix=""):
    """Nested configuration -> [(dotted path, text)]. Order is the document order."""
    out = []
    if isinstance(value, dict) and value:
        for k, v in value.items():
            out += flatten(v, prefix + SEP + _esc(k) if prefix else _esc(k))
    elif isinstance(value, list) and value:
        for i, v in enumerate(value):
            out += flatten(v, prefix + SEP + str(i) if prefix else str(i))
    else:
        out.append((prefix, _scalar(value)))
    return out


def _typed(text, old):
    """Keep the JSON type a value had before the edit; new values are text."""
    if old is None or isinstance(old, (bool, int, float, dict, list)):
        try:
            return json.loads(text)
        except ValueError:
            return text
    return text


def set_path(config, path, text, as_json=None):
    parts = path.split(SEP)
    cur = config
    for i, part in enumerate(parts[:-1]):
        nxt = parts[i + 1]
        if isinstance(cur, list):
            idx = int(part)
            while len(cur) <= idx:
                cur.append([] if nxt.isdigit() else {})
            cur = cur[idx]
        else:
            key = _unesc(part)
            if not isinstance(cur.get(key), (dict, list)):
                cur[key] = [] if nxt.isdigit() else {}
            cur = cur[key]
    last = parts[-1]
    if isinstance(cur, list):
        idx = int(last)
        while len(cur) <= idx:
            cur.append("")
        cur[idx] = _value(text, cur[idx] if cur[idx] != "" else "", as_json)
    else:
        key = _unesc(last)
        cur[key] = _value(text, cur.get(key, ""), as_json)


def _value(text, old, as_json):
    if as_json is None:
        return _typed(text, old)
    return json.loads(text) if as_json else text


def _join(prefix, key):
    return prefix + SEP + key if prefix else key


def config_ops(ref, old, new, prefix=""):
    """Operations that turn the configuration `old` into `new`.

    Changed leaves become single "set" operations. A list that grew or shrank, or a value that
    changed its shape, is replaced as a whole: list positions would not survive otherwise."""
    def put(path, value):
        if isinstance(value, str):
            return {"op": "set", "ref": ref, "path": path, "value": value, "json": False}
        return {"op": "set", "ref": ref, "path": path, "value": json.dumps(value, ensure_ascii=False), "json": True}

    ops = []
    if isinstance(old, dict) and isinstance(new, dict) and (prefix or new):
        for k, v in new.items():
            if k not in old:
                ops.append(put(_join(prefix, _esc(k)), v))
            elif old[k] != v:
                ops += config_ops(ref, old[k], v, _join(prefix, _esc(k)))
        ops += [{"op": "unset", "ref": ref, "path": _join(prefix, _esc(k))} for k in old if k not in new]
    elif isinstance(old, list) and isinstance(new, list) and len(old) == len(new) and prefix:
        for i, v in enumerate(new):
            if old[i] != v:
                ops += config_ops(ref, old[i], v, _join(prefix, str(i)))
    elif old != new and prefix:
        ops.append(put(prefix, new))
    return ops


def unset_path(config, path):
    parts = path.split(SEP)
    cur = config
    try:
        for part in parts[:-1]:
            cur = cur[int(part)] if isinstance(cur, list) else cur[_unesc(part)]
        if isinstance(cur, list):
            del cur[int(parts[-1])]
        else:
            del cur[_unesc(parts[-1])]
    except (KeyError, IndexError, ValueError, TypeError):
        pass


def unflatten(props):
    config = {}
    for path, text in props:
        if path:
            set_path(config, path, text)
    return config


# Declarative files a new capability can be written into: (schema, path below the resource folder).
_HOMES = ((schemas.MANIFEST, None), (schemas.ENTITIES, "entities.xml"), (schemas.FLOW, "flow.xml"),
          (schemas.CMS, "cms.xml"), (schemas.CONFIG, "config/config.xml"))
_ROOT_ATTRS = {
    schemas.MANIFEST.name: ({"xsi:noNamespaceSchemaLocation": schemas.MANIFEST_XSD}, {"xsi": schemas.XSI}),
    schemas.ENTITIES.name: ({"xsi:noNamespaceSchemaLocation": schemas.ENTITIES_XSD}, {"xsi": schemas.XSI}),
}


def creatable(kind):
    return kind == "app.script" or any(kind in s.by_kind for s, _ in _HOMES)


def _add(g, op, log):
    from .decompile import _describe_app_node
    ref, kind = op["ref"], op["kind"]
    props = [tuple(p) for p in op.get("props", [])]
    if g.meta.get("origin") != "shopware-app":
        log.append(("skipped", ref, "a plugin graph cannot take new app capabilities; add it to zxTarget"))
        return
    if ref in g.nodes:
        log.append(("skipped", ref, "a capability with this ref already exists"))
        return
    name = ref.split(":", 1)[1] if ref.startswith(kind + ":") else ref
    res = "Resources/"
    if kind == "app.script":
        cfg = dict(props)
        rel, source = cfg.get("file"), cfg.get("source")
        if not rel or source is None:
            log.append(("skipped", ref, "an app script needs the props 'file' and 'source'"))
            return
        hook = rel.split("/")[0] if "/" in rel else "(root)"
        node = g.add(kind, op.get("tier") or "sandbox", name, {"hook": hook, "file": rel}, id=ref)
        if hook != "include":
            node.effect("script:hook:" + hook)
        path = res + "scripts/" + rel
        g.files[path] = {"blob": g.put_blob(source.encode("utf-8")), "mode": "described", "node": node.id}
        node.files.append(path)
        log.append(("added", ref, path))
        return
    for schema, below in _HOMES:
        if kind not in schema.by_kind:
            continue
        path = "manifest.xml" if below is None else res + below
        if path not in g.files:
            attrs, ns = _ROOT_ATTRS.get(schema.name, ({}, {}))
            g.files[path] = liftxml.empty_entry(schema, dict(attrs), dict(ns))
        elif g.files[path].get("mode") != "lifted":
            log.append(("skipped", ref, "%s is carried as bytes and cannot take new entries" % path))
            return
        entry = schema.by_kind[kind][2]
        node = g.add(kind, op.get("tier") or entry.tier, name, unflatten(props), id=ref)
        node.files.append(path)
        _describe_app_node(node)
        log.append(("added", ref, path))
        return
    log.append(("skipped", ref, "capabilities of kind %s cannot be created from a document" % kind))


def apply_ops(g, ops, log=None):
    """Apply operations to a graph in place. -> log of (what, ref, detail)."""
    log = [] if log is None else log
    for op in ops:
        what, ref = op.get("op"), op.get("ref")
        if what == "add":
            _add(g, op, log)
            continue
        node = g.nodes.get(ref)
        if node is None:
            log.append(("skipped", ref, "no such capability"))
        elif what == "remove":
            del g.nodes[ref]
            for path in [p for p, e in g.files.items() if e.get("node") == ref and e.get("mode") != "lifted"]:
                del g.files[path]
            log.append(("removed", ref, ", ".join(node.files) or "-"))
        elif what == "tier":
            if op.get("tier") in TIERS:
                node.tier = op["tier"]
                log.append(("tier", ref, op["tier"]))
        elif what == "verdict":
            g.meta.setdefault("placement", {})[ref] = op["verdict"]
            log.append(("verdict", ref, op["verdict"]))
        elif what == "source":
            paths = [p for p in node.files if g.files.get(p, {}).get("mode") == "described"]
            if len(paths) != 1 or not isinstance(op.get("value"), str):
                log.append(("skipped", ref, "the capability has no single source file to replace"))
            else:
                g.files[paths[0]]["blob"] = g.put_blob(op["value"].encode("utf-8"))
                log.append(("source", ref, paths[0]))
        elif what == "set":
            set_path(node.config, op["path"], op["value"], op.get("json"))
            log.append(("set", ref, "%s = %s" % (op["path"], op["value"])))
        elif what == "unset":
            unset_path(node.config, op["path"])
            log.append(("unset", ref, op["path"]))
        else:
            log.append(("skipped", ref, "unknown operation %r" % what))
    return log
