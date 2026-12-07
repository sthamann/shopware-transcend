"""Static checks on a graph. Findings are appended to graph.diagnostics."""
from __future__ import annotations

import re

from .xmlcodec import aslist

RISKS = {
    "code:eval": "evaluates code at runtime",
    "process:exec": "starts operating-system processes",
    "code:unserialize": "unserialises data (object injection risk)",
    "di:dynamic": "fetches services by name at runtime, so its dependencies cannot be listed completely",
    "http:globals": "reads PHP superglobals instead of the request object",
    "sql:raw": "runs SQL directly, bypassing the data abstraction layer",
}
_ENTITY_EVENT = re.compile(r"^([a-z0-9_]+)\.(written|deleted)$")


def validate(g):
    perms = g.first("app.permissions")
    readable = set(aslist(perms.config.get("read"))) if perms else set()
    setup = g.first("app.setup")

    for n in g.by_kind("app.webhook"):
        m = _ENTITY_EVENT.match(n.config.get("event", ""))
        if m and m.group(1) != "app" and m.group(1) not in readable:   # app.* are lifecycle events
            g.diag("error", "WEBHOOK_PERMISSION",
                   "Webhook '%s' listens to %s but the app has no read permission for '%s'."
                   % (n.config.get("name"), n.config.get("event"), m.group(1)), node=n.id)

    if g.meta.get("origin") == "shopware-app":
        remote = [n for n in g.nodes.values() if n.tier == "remote" and n.kind != "app.setup"]
        if remote and not (setup and setup.config.get("registrationUrl")):
            g.diag("warning", "REMOTE_WITHOUT_SETUP",
                   "%d capabilities call a backend, but the manifest has no <setup> registration."
                   % len(remote))
    if setup and setup.config.get("secret"):
        g.diag("warning", "SECRET_IN_MANIFEST",
               "The manifest contains an app secret. Shopware allows that for development only.",
               node=setup.id)

    for n in g.by_kind("app.custom-entity"):
        name = n.config.get("name", "")
        if not name.startswith(("custom_entity_", "ce_")):
            g.diag("error", "ENTITY_PREFIX",
                   "Custom entity '%s' must start with custom_entity_ or ce_." % name, node=n.id)

    scripts = set(n.config.get("file") for n in g.by_kind("app.script"))
    for n in g.by_kind("app.rule-condition"):
        script = n.config.get("script")
        if script and "rule-conditions/" + script not in scripts:
            g.diag("warning", "MISSING_SCRIPT",
                   "Rule condition '%s' refers to script '%s', which is not in the package."
                   % (n.config.get("identifier"), script), node=n.id)

    seen = {}
    for n in g.nodes.values():
        routes = n.config.get("routes")
        for r in routes if isinstance(routes, list) else []:
            for method in (r.get("methods") or ["ANY"]):
                key = (r.get("path"), method)
                if key in seen and seen[key] != n.id:
                    g.diag("error", "DUPLICATE_ROUTE", "The route %s %s is defined twice (%s and %s)."
                           % (method, r.get("path"), seen[key], n.id), node=n.id)
                seen[key] = n.id

    for prefix, label in (("dal:define:", "entity"),):
        seen = {}
        for n in g.nodes.values():
            for e in n.effects:
                if e.startswith(prefix):
                    if e in seen and seen[e] != n.id:
                        g.diag("error", "DUPLICATE_" + label.upper(),
                               "The %s '%s' is defined twice (%s and %s)."
                               % (label, e[len(prefix):], seen[e], n.id), node=n.id)
                    seen[e] = n.id

    for n in g.nodes.values():
        for e in n.effects:
            if e in RISKS:
                g.diag("warning", "RISK_" + e.replace(":", "_").upper(),
                       "%s %s." % (n.config.get("class") or n.id, RISKS[e]), node=n.id)
        for ev in n.config.get("events", []) if isinstance(n.config.get("events"), list) else []:
            if isinstance(ev, dict) and ev.get("via") in ("dynamic", "symbolic"):
                g.diag("info", "EVENT_UNRESOLVED",
                       "%s subscribes to an event whose name could not be read statically (%s)."
                       % (n.config.get("class") or n.id, ev.get("event")), node=n.id)

    for path, entry in g.files.items():
        if entry.get("blob") and entry["blob"] not in g.blobs:
            g.diag("error", "MISSING_BLOB", "The bytes of %s are not in the bundle." % path, file=path)
