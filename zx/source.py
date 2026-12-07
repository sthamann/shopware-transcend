"""Reading and writing extension packages (directories and ZIP archives)
and .zx bundles. Output archives are deterministic: same content, same bytes.
"""
from __future__ import annotations

import io
import json
import os
import zipfile

from .ir import Graph

_SKIP_DIRS = (".git", ".svn", ".hg", "__MACOSX")
_SKIP_FILES = (".DS_Store", "Thumbs.db")
_MARKERS = ("manifest.xml", "composer.json")


def load(path):
    """-> (name, {relative posix path: bytes}, archive root). Reads only; never executes."""
    path = path.rstrip("/")
    if os.path.isdir(path):
        files = {}
        for base, dirs, names in os.walk(path):
            dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
            for name in sorted(names):
                full = os.path.join(base, name)
                if name in _SKIP_FILES or os.path.islink(full):
                    continue
                rel = os.path.relpath(full, path).replace(os.sep, "/")
                with open(full, "rb") as fh:
                    files[rel] = fh.read()
        return os.path.basename(os.path.abspath(path)), files, ""
    with open(path, "rb") as fh:
        files = read_zip(fh.read())
    name = os.path.splitext(os.path.basename(path))[0]
    root = ""
    tops = set(p.split("/", 1)[0] for p in files)
    if len(tops) == 1 and not any(m in files for m in _MARKERS) and all("/" in p for p in files):
        root = tops.pop()
        files = dict((p[len(root) + 1:], d) for p, d in files.items())
        name = root
    return name, files, root


def read_zip(data):
    files = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            parts = name.split("/")
            if name.endswith("/") or name.startswith("/") or ".." in parts:
                continue
            if any(p in _SKIP_DIRS for p in parts) or parts[-1] in _SKIP_FILES:
                continue
            files[name] = z.read(info)
    return files


def zip_bytes(files, root=""):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(files):
            info = zipfile.ZipInfo((root + "/" if root else "") + path, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, files[path])
    return buf.getvalue()


def write(path, files, root=""):
    """Write a package as a ZIP (path ends in .zip) or as a directory."""
    if path.endswith(".zip"):
        with open(path, "wb") as fh:
            fh.write(zip_bytes(files, root))
        return
    for rel, data in files.items():
        full = os.path.join(path, *rel.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as fh:
            fh.write(data)


# -- .zx bundles: the graph document plus its blobs -------------------------
DOC = "app.zx.json"


def bundle_bytes(graph):
    files = {DOC: json.dumps(graph.to_json(), indent=1, ensure_ascii=False).encode("utf-8")}
    for h, data in graph.blobs.items():
        files["blobs/" + h] = data
    return zip_bytes(files)


def load_bundle(path):
    with open(path, "rb") as fh:
        files = read_zip(fh.read())
    doc = json.loads(files[DOC].decode("utf-8"))
    blobs = dict((p[len("blobs/"):], d) for p, d in files.items() if p.startswith("blobs/"))
    return Graph.from_json(doc, blobs)
