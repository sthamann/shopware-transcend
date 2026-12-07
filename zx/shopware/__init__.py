"""What ZX knows about one Shopware version.

``xsd/`` holds Shopware's own schema files (MIT, see xsd/LICENSE) and
``symbols.json`` the names that exist in that version: entities, webhook
events with the privileges they need, script hooks, storefront templates and
their blocks. Both are written by tools/shopware_symbols.py from a Shopware
checkout, so moving to another Shopware version is one command.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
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


def symbols():
    if "symbols" not in _CACHE:
        with open(os.path.join(HERE, "symbols.json"), encoding="utf-8") as fh:
            _CACHE["symbols"] = json.load(fh)
    return _CACHE["symbols"]


def version():
    src = symbols()["source"]
    return "%s@%s" % (src["repository"], src["commit"][:10])


def xsd(name):
    return os.path.join(HERE, "xsd", name + ".xsd")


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
        if not name:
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


def hookable(event):
    """-> the privileges a webhook on `event` needs, or None if Shopware
    does not offer the event to webhooks."""
    sym = symbols()
    if event in sym["events"]:
        return list(sym["events"][event])
    for suffix in (".written", ".deleted"):
        if event.endswith(suffix) and event[:-len(suffix)] in sym["hookableEntities"]:
            return [event[:-len(suffix)] + ":read"]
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
