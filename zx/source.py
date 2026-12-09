"""Reading and writing extension packages (directories and ZIP archives)
and .zx bundles. Output archives are deterministic: same content, same bytes.
"""
from __future__ import annotations

import io
import json
import re
import os
import zipfile

from .ir import Graph

_SKIP_DIRS = (".git", ".svn", ".hg", "__MACOSX")
_SKIP_FILES = (".DS_Store", "Thumbs.db")
_MARKERS = ("manifest.xml", "composer.json")


_BUILD_DIRS = ("node_modules", "var", "dist", "target", "coverage", ".cache", ".idea", ".vscode")
_OUTSIDE_LIMIT = 500          # files: a folder beside the code that is bigger is the repository's, not the plugin's
_TOP_FILE_LIMIT = 256 * 1024  # bytes: a lock file or a bundle beside composer.json is not the plugin


def _ignored(path):
    """Top-level names the plugin's own .gitignore leaves out of the repository."""
    names = set()
    try:
        with open(os.path.join(path, ".gitignore"), encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith(("#", "!")) and "*" not in line:
                    part = line.strip("/")
                    if "/" not in part:
                        names.add(part)
    except OSError:
        pass
    return names


def _bigger_than(folder, limit):
    count = 0
    for _base, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        count += len(names)
        if count > limit:
            return True
    return False


def package_roots(path, notes=None):
    """The top-level names of a plugin's working copy that are the plugin: composer.json, the paths
    its autoload names (src/ with Resources/ in it, files, classmaps), bundled vendor/, small files,
    and folders beside them that belong to it (legacy code, its tests). A repository mounted as a
    plugin also holds what is not: dependencies and build output (node_modules, var, target), what
    its .gitignore leaves out, and folders of more than 500 files beside the code (docs, videos,
    other projects). Those are not read, and are named in notes. None when the folder is not a
    Shopware plugin (all of it is read)."""
    try:
        with open(os.path.join(path, "composer.json"), "rb") as fh:
            composer = json.loads(fh.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(composer, dict) or composer.get("type") != "shopware-platform-plugin":
        return None
    code = {"vendor"}
    autoload = composer.get("autoload") or {}
    for kind in ("psr-4", "psr-0"):
        for dirs in (autoload.get(kind) or {}).values():
            for d in dirs if isinstance(dirs, list) else [dirs]:
                if isinstance(d, str):
                    code.add(d.strip("./").split("/")[0] or ".")
    for key in ("files", "classmap"):
        for f in autoload.get(key) or []:
            if isinstance(f, str):
                code.add(f.strip("./").split("/")[0])
    if "." in code:
        return None
    ignored = _ignored(path)
    roots = set()
    for name in sorted(os.listdir(path)):
        full = os.path.join(path, name)
        if name in _SKIP_DIRS or name in _SKIP_FILES:
            continue
        if name in code:
            roots.add(name)
            continue
        if os.path.isfile(full):
            if name == "composer.json" or (name not in ignored and os.path.getsize(full) <= _TOP_FILE_LIMIT):
                roots.add(name)
            elif notes is not None:
                notes.append("%s: not read, a file of %d KB beside the plugin" % (name, os.path.getsize(full) // 1024))
            continue
        why = ("dependencies or build output" if name in _BUILD_DIRS else
               "a tool's folder" if name.startswith(".") else
               "left out by the plugin's .gitignore" if name in ignored else
               "more than %d files beside the code" % _OUTSIDE_LIMIT if _bigger_than(full, _OUTSIDE_LIMIT) else None)
        if why is None:
            roots.add(name)
        elif notes is not None:
            notes.append("%s/: not read, %s" % (name, why))
    return roots


def _is_wordpress_plugin_dir(path):
    """A WordPress plugin as wordpress.org ships it: a PHP file at the top with a `Plugin Name:` header."""
    try:
        names = os.listdir(path)
    except OSError:
        return False
    for name in names:
        if name.endswith(".php") and os.path.isfile(os.path.join(path, name)):
            with open(os.path.join(path, name), "rb") as fh:
                if re.search(rb"^[ \t/*#@]*Plugin Name\s*:", fh.read(8192), re.M):
                    return True
    return False


def _is_plugin_dir(path):
    if _is_wordpress_plugin_dir(path):
        return True
    try:
        with open(os.path.join(path, "composer.json"), "rb") as fh:
            composer = json.loads(fh.read().decode("utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(composer, dict) and composer.get("type") == "shopware-platform-plugin"


def load(path):
    """-> (name, {relative posix path: bytes}, archive root). Reads only; never executes."""
    path = path.rstrip("/")
    if os.path.isdir(path) and not os.path.isfile(os.path.join(path, "composer.json")) and not _is_wordpress_plugin_dir(path):
        # a repository that keeps the plugin one folder down (Vendor/PluginName/composer.json)
        inner = [d for d in sorted(os.listdir(path)) if d not in _SKIP_DIRS and _is_plugin_dir(os.path.join(path, d))]
        if len(inner) == 1:
            if os.environ.get("ZX_QUIET") is None:
                import sys
                print("zx: %s keeps its plugin in %s/; read as the plugin" % (os.path.basename(os.path.abspath(path)), inner[0]), file=sys.stderr)
            return load(os.path.join(path, inner[0]))
    if os.path.isdir(path):
        files = {}
        notes = []
        roots = package_roots(path, notes)
        if notes and os.environ.get("ZX_QUIET") is None:
            import sys
            print("zx: %s is a repository with a plugin in it; read as the plugin:\n  %s" % (os.path.basename(os.path.abspath(path)), "\n  ".join(notes)), file=sys.stderr)
        for base, dirs, names in os.walk(path):
            dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS and (roots is None or base != path or d in roots))
            for name in sorted(names):
                full = os.path.join(base, name)
                if name in _SKIP_FILES or os.path.islink(full):
                    continue
                rel = os.path.relpath(full, path).replace(os.sep, "/")
                if roots is not None and base == path and name not in roots:
                    continue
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


def prune(path, files, within=None):
    """Remove what an earlier run wrote into a generated directory and this run did not. -> removed paths.

    A regenerated app that keeps a script the generator no longer writes still installs that script.
    `within`: only below these top-level folders (the rest, like a host's var/ and vendor/, is not ours)."""
    removed = []
    for base, dirs, names in os.walk(path, topdown=False):
        for name in names:
            rel = os.path.relpath(os.path.join(base, name), path).replace(os.sep, "/")
            if rel not in files and (within is None or rel.split("/")[0] in within):
                os.remove(os.path.join(base, name))
                removed.append(rel)
        if base != path and not os.listdir(base):
            os.rmdir(base)
    return sorted(removed)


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
