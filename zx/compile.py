"""Compiler: ZX graph -> package of the kind it came from.

Lifted files are regenerated from the nodes. If the regenerated document is
the one produced at decompile time (nothing in the model changed), the
original bytes are emitted instead, so comments and formatting survive an
unmodified round trip. Any change to a node switches that file to the
regenerated form.
"""
from __future__ import annotations

import json

from . import liftxml
from .ir import sha
from .schemas import EMITTERS
from .xmlcodec import canon_tree


class CompileError(Exception):
    pass


def json_bytes(obj):
    return (json.dumps(obj, indent=4, ensure_ascii=False) + "\n").encode("utf-8")


def regenerate(g, path, entry):
    """Bytes of a lifted file, built from the model alone. None if its node is gone."""
    if entry.get("emitter") == "json":
        node = g.nodes.get(entry.get("node"))
        return json_bytes(node.config) if node else None
    schema = EMITTERS.get(entry.get("emitter"))
    if schema is None:
        raise CompileError("no emitter '%s' for %s" % (entry.get("emitter"), path))
    return liftxml.emit(g, path, entry, schema)


def compile_graph(g):
    """-> {path: bytes}"""
    out = {}
    for path, entry in g.files.items():
        blob = g.blobs.get(entry.get("blob")) if entry.get("blob") else None
        if entry.get("mode") == "lifted":
            data = regenerate(g, path, entry)
            if data is None:
                continue
            if blob is not None and sha(data) == entry.get("regen"):
                data = blob
            out[path] = data
        elif blob is None:
            raise CompileError("the bytes of %s are missing from the bundle" % path)
        else:
            node = g.nodes.get(entry.get("node"))
            if node is not None or entry.get("node") is None:
                out[path] = blob
    return out


def equivalent(path, a, b):
    """Same document, ignoring formatting?"""
    if a == b:
        return True
    try:
        if path.endswith(".json"):
            return json.loads(a.decode("utf-8")) == json.loads(b.decode("utf-8"))
        return canon_tree(a) == canon_tree(b)
    except Exception:
        return False
