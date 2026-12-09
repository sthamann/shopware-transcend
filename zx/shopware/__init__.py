"""What ZX knows about Shopware, one folder per Shopware version.

``versions/<name>/xsd/`` holds Shopware's own schema files (MIT, see
xsd/LICENSE) and ``versions/<name>/symbols.json`` the names that exist in
that version: entities, webhook events with the privileges they need, script
hooks, storefront templates and their blocks. Both are written by
tools/shopware_symbols.py from a Shopware checkout, so adding a version is
one command.

One version is current at a time: use("6.6"), $ZX_SHOPWARE, or the newest
release this folder holds.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
VERSIONS = os.path.join(HERE, "versions")
# package path (relative to the resource folder where noted) -> schema
SCHEMA_OF = {
    "manifest.xml": "manifest",
    "manifest.local.xml": "manifest",
    "Resources/config/custom-fields.xml": "custom-fields",
    "Resources/entities.xml": "entities",
    "Resources/config/admin-ui.xml": "admin-ui",
    "Resources/flow.xml": "flow",
    "Resources/cms.xml": "cms",
    "Resources/mcp.xml": "mcp",
    "Resources/config/config.xml": "config",
}
_CACHE = {}
_STATE = {"current": None}


def _key(name):
    """Releases in numeric order, anything else (trunk) after them."""
    parts = name.split(".")
    return (0, [int(x) for x in parts]) if all(x.isdigit() for x in parts) else (1, [], name)


def available():
    """Version names, oldest release first, development versions last."""
    names = [d for d in os.listdir(VERSIONS) if os.path.exists(os.path.join(VERSIONS, d, "symbols.json"))]
    return sorted(names, key=_key)


def resolve(name):
    """'6.6' -> the newest 6.6 release held here. ValueError for a version that is not held."""
    names = available()
    if name in names:
        return name
    hits = [n for n in names if n.startswith(str(name).lstrip("v").rstrip(".") + ".")]
    if not hits:
        raise ValueError("No Shopware version '%s' here. Available: %s. Add one with "
                         "tools/shopware_symbols.py." % (name, ", ".join(names)))
    return hits[-1]


def default():
    forced = os.environ.get("ZX_SHOPWARE")
    if forced:
        return resolve(forced)
    releases = [n for n in available() if _key(n)[0] == 0]
    return (releases or available())[-1]


def use(name=None):
    """Make a version current. None returns to the default. -> the version's name"""
    _STATE["current"] = resolve(name) if name else None
    return current()


def current():
    return _STATE["current"] or default()


def symbols():
    name = current()
    if name not in _CACHE:
        with open(os.path.join(VERSIONS, name, "symbols.json"), encoding="utf-8") as fh:
            _CACHE[name] = json.load(fh)
    return _CACHE[name]


def version():
    """How findings name the version: shopware/shopware@v6.7.17.0, or @<commit> for a development version."""
    src = symbols()["source"]
    return "%s@%s" % (src["repository"], src.get("tag") or src["commit"][:10])


def xsd(name):
    """Path of a schema file, or None when this version has no such file format."""
    path = os.path.join(VERSIONS, current(), "xsd", name + ".xsd")
    return path if os.path.exists(path) else None


def xmllint():
    """Path of the xmllint binary, or None. $ZX_XMLLINT overrides the search."""
    forced = os.environ.get("ZX_XMLLINT")
    if forced is not None:
        return forced if forced and os.path.exists(forced) else None
    return shutil.which("xmllint")


def schema_for(path, resources="Resources/"):
    if path in SCHEMA_OF:
        return SCHEMA_OF[path]
    if resources != "Resources/" and path.startswith(resources):
        return SCHEMA_OF.get("Resources/" + path[len(resources):]) if path.endswith("config/config.xml") else None
    return None


def check_xsd(files, resources="Resources/"):
    """Validate a package's declarative files against Shopware's schemas.

    -> None when xmllint is not installed, else a list with one entry per
    checked file: {"file", "schema", "errors": [...]}.
    """
    binary = xmllint()
    if binary is None:
        return None
    out = []
    for path in sorted(files):
        name = schema_for(path, resources)
        if not name or xsd(name) is None:        # a file format this version does not have: see unread()
            continue
        with tempfile.NamedTemporaryFile(suffix=".xml", delete=False) as fh:
            fh.write(files[path])
            tmp = fh.name
        try:
            run = subprocess.run([binary, "--noout", "--nonet", "--schema", xsd(name), tmp],
                                 capture_output=True, text=True, timeout=60)
        finally:
            os.unlink(tmp)
        errors = []
        if run.returncode != 0:
            for line in run.stderr.splitlines():
                line = line.replace(tmp, path).strip()
                if line and not line.endswith("fails to validate"):
                    errors.append(line)
            errors = errors or ["xmllint exit code %d" % run.returncode]
        out.append({"file": path, "schema": name, "errors": errors})
    return out


def unread(files, resources="Resources/"):
    """Declarative files the current version has no schema for; that Shopware does not read them."""
    return [p for p in sorted(files) if schema_for(p, resources) and xsd(schema_for(p, resources)) is None]


def granted(permissions):
    """The privileges a <permissions> section grants, as Shopware computes
    them: create, update and delete include read; <crud> is all four."""
    out = []

    def add(priv):
        if priv not in out:
            out.append(priv)

    cfg = permissions or {}
    for op in ("read", "create", "update", "delete"):
        for entity in _aslist(cfg.get(op)):
            add("%s:%s" % (entity, op))
            add("%s:read" % entity)
    for entity in _aslist(cfg.get("crud")):
        for op in ("read", "create", "update", "delete"):
            add("%s:%s" % (entity, op))
    for priv in _aslist(cfg.get("permission")):
        add(priv)
    return out


_ORDER_STATE = re.compile(r"state_(enter|leave)\.(order|order_delivery|order_transaction)\.state\.[a-z0-9_]+$")


def hookable(event):
    """-> the privileges a webhook on `event` needs, or None if Shopware
    does not offer the event to webhooks."""
    sym = symbols()
    if event in sym["events"]:
        return list(sym["events"][event])
    for suffix in (".written", ".deleted"):
        if event.endswith(suffix) and event[:-len(suffix)] in sym["hookableEntities"]:
            return [event[:-len(suffix)] + ":read"]
    if event.startswith(("state_enter.", "state_leave.")):
        # Shopware sends these for the state machines of an order, with the order: `order:read`. A state
        # machine of another extension (order_return) has no such event, and Shopware refuses the webhook.
        return ["order:read"] if _ORDER_STATE.match(event) else None
    if event.startswith(tuple(sym["eventPrefixes"])):
        return []
    return None


def blocks_of(template):
    """Blocks a template offers, its own and inherited. None for an unknown template."""
    sym = symbols()
    if template not in sym["templates"]:
        return None
    out, seen = set(), set()
    while template in sym["templates"] and template not in seen:
        seen.add(template)
        out.update(sym["templates"][template])
        template = sym["templateExtends"].get(template)
    return out


def script_hook(name):
    sym = symbols()
    return name in sym["scriptHooks"] or name.startswith(tuple(sym["scriptHookPrefixes"])) \
        or name in ("include", "rule-conditions")


def _aslist(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]
