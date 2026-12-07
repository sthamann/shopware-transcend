"""Round-trip proof for one package.

Two independent statements are checked:

  identical       compile(decompile(P)) == P, byte for byte, file for file
  model complete  every lifted file, regenerated from the nodes alone,
                  is the same document as the original

The first shows nothing is lost. The second shows the model, not the carried
bytes, is what holds the information.
"""
from __future__ import annotations

from .compile import compile_graph, equivalent, regenerate
from .decompile import decompile
from .ir import Graph, tree_digest
from .source import bundle_bytes, read_zip
import json


def roundtrip(files, name="", archive_root=""):
    g = decompile(files, name, archive_root)
    # Go through the serialised bundle, so the proof covers what is stored.
    stored = read_zip(bundle_bytes(g))
    doc = json.loads(stored["app.zx.json"].decode("utf-8"))
    blobs = dict((p[len("blobs/"):], d) for p, d in stored.items() if p.startswith("blobs/"))
    g2 = Graph.from_json(doc, blobs)
    out = compile_graph(g2)

    missing = sorted(set(files) - set(out))
    extra = sorted(set(out) - set(files))
    changed = sorted(p for p in files if p in out and out[p] != files[p])
    lifted, failed = 0, []
    for path, entry in g2.files.items():
        if entry.get("mode") != "lifted":
            continue
        lifted += 1
        regen = regenerate(g2, path, entry)
        if regen is None or not equivalent(path, regen, files[path]):
            failed.append(path)
    result = {
        "identical": not (missing or extra or changed),
        "files": len(files),
        "missing": missing, "extra": extra, "changed": changed,
        "sourceDigest": tree_digest(files), "outputDigest": tree_digest(out),
        "lifted": lifted, "modelComplete": not failed, "modelFailed": failed,
    }
    return result, g
