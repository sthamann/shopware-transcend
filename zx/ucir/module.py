"""Whole extension compiler. Source files, procedures and platform bindings share one index."""

import base64
import json
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from .. import logic
from .package import encode, sha

AREAS = (
    "administration",
    "storefront",
    "assets",
    "translations",
    "storage",
    "configuration",
    "api",
    "mail",
    "workflow",
    "lifecycle",
    "logic",
    "dependencies",
    "tests",
    "metadata",
    "unknown",
)


def area(path):
    p = "/" + path.lower()
    ext = PurePosixPath(p).suffix
    if re.search(r"/(tests?|spec|fixtures)/", p):
        return "tests"
    if re.search(r"/(vendor|node_modules|third.party)/", p):
        return "dependencies"
    if (
        re.search(r"/(migration[s]?|setup|entity|entities|schema|model/resourceModel)/", p, re.IGNORECASE)
        or ext == ".sql"
        or p.endswith(("db_schema.xml", "entities.xml", "custom-fields.xml"))
    ):
        return "storage"
    if re.search(r"/(snippet|i18n|translations?|languages?)/", p) or ext in (".po", ".mo", ".pot"):
        return "translations"
    if re.search(r"/(admin|administration|adminhtml|backend|admin-ui)/", p) or p.endswith(
        ("admin-ui.xml", "system.xml")
    ):
        return "administration"
    if ext in (
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".avif",
        ".woff",
        ".woff2",
        ".svg",
        ".mp4",
        ".ttf",
        ".ico",
        ".pdf",
    ):
        return "assets"
    if re.search(r"/(mail|email[s]?|mailtemplates?)/", p):
        return "mail"
    if re.search(r"/(api|routes?|controller|rest|graphql|storeapi|mcp)/", p) or p.endswith(
        ("webapi.xml", "routes.xml", "mcp.xml")
    ):
        return "api"
    if re.search(r"/(flow|jobs?|queue|scheduledtask|messagehandler|command|cron)/", p) or p.endswith(
        ("flow.xml", "crontab.xml")
    ):
        return "workflow"
    if p.endswith(("/registration.php", "/uninstall.php", "/install.php", "/activate.php")):
        return "lifecycle"
    if re.search(r"/(scripts|observers?|subscriber|plugin|service)/", p) or ext in (
        ".php",
        ".go",
        ".rb",
        ".rs",
        ".java",
        ".class",
        ".py",
        ".wasm",
        ".cs",
        ".kt",
    ):
        return "logic"
    if re.search(r"/(storefront|templates?|views?|frontend|cms|theme)/", p) or ext in (
        ".js",
        ".jsx",
        ".tsx",
        ".ts",
        ".vue",
        ".twig",
        ".phtml",
        ".html",
        ".css",
        ".scss",
        ".less",
    ):
        return "storefront"
    if p.endswith(
        ("composer.json", "package.json", "manifest.xml", "module.xml", ".lock", "license", "readme")
    ) or ext in (".md", ".txt"):
        return "metadata"
    if ext in (".xml", ".toml", ".yaml", ".yml", ".ini", ".json"):
        return "configuration"
    return "unknown"


def php_procedures(files):
    inputs = {
        k: base64.b64encode(v).decode()
        for k, v in sorted(files.items())
        if k.lower().endswith(".php") and area(k) not in ("dependencies", "tests")
    }
    if not inputs:
        return {"procedures": [], "bindings": [], "errors": []}
    if not logic.analyzer_ready():
        raise ValueError("install zx/analyzer before translating PHP")
    result = subprocess.check_output(
        [
            logic.php_binary(),
            "-d",
            "memory_limit=1G",
            "-d",
            "display_errors=stderr",
            str(Path(logic.ANALYZER) / "module.php"),
        ],
        input=json.dumps(inputs).encode(),
        timeout=180,
    )
    return json.loads(result)


def procedures(files):
    facts = php_procedures(files)
    sources = {
        k: base64.b64encode(v).decode()
        for k, v in sorted(files.items())
        if k.lower().endswith((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".vue"))
        and area(k) not in ("dependencies", "tests")
    }
    if sources:
        analyzer = Path(logic.ANALYZER)
        if not (analyzer / "node_modules/typescript/lib/typescript.js").is_file() or not shutil.which("node"):
            facts["skipped"] = [{"file": p, "reason": "UI parser unavailable"} for p in sources]
        else:
            data = subprocess.check_output(
                ["node", str(analyzer / "ui.cjs")], input=json.dumps(sources).encode(), timeout=180
            )
            ui = json.loads(data)
            for k in ("procedures", "bindings", "errors"):
                facts[k].extend(ui[k])
            facts.setdefault("trees", {}).update(ui["trees"])
    return facts


def imports(item):
    if isinstance(item, list):
        if len(item) == 3 and item[0] == "import":
            yield item[1]
        for x in item:
            yield from imports(x)
    elif isinstance(item, dict):
        for x in item.values():
            yield from imports(x)


def structure(path, data):
    if len(data) > 2 << 20 or area(path) in ("tests", "dependencies"):
        return {}
    ext = PurePosixPath(path).suffix.lower()
    if ext == ".xml":
        try:
            xml = ET.fromstring(data)
        except (ValueError, ET.ParseError, LookupError):
            return {"parse": "unresolved"}

        def local(tag):
            return tag.rsplit("}", 1)[-1]

        def element(n):
            return {
                "tag": n.tag,
                "attributes": n.attrib,
                "text": n.text,
                "tail": n.tail,
                "children": [element(c) for c in n],
            }

        return {
            "tree": element(xml),
            "document": local(xml.tag),
            "elements": dict(Counter(local(n.tag) for n in xml.iter()).most_common(128)),
        }
    if ext in (".ts", ".js", ".tsx", ".jsx", ".vue", ".twig", ".html", ".css", ".scss", ".less", ".phtml"):
        code = data.decode("utf8", "replace")
        refs = re.findall(
            r"""(?:\bfrom\s+|\b(?:require|import|url)\s*\(?\s*|\b(?:sw_extends|extends|sw_include|include)\s+|(?:href|src)=)['"]([^'"\s]{1,250})['"]""",
            code,
        )
        symbols = re.findall(
            r"\b(?:export\s+(?:const|function|class)|block|class|function)\s+([a-zA-Z_$][\w$]{0,95})", code
        )
        return {
            "references": list(dict.fromkeys(x for x in refs if ":" not in x and "?" not in x))[:256],
            "symbols": list(dict.fromkeys(symbols))[:256],
        }
    return {}


def compile_module(files, descriptor, platform_graph=None, artifacts=None):
    nodes = {}
    ids = {}
    for i, (name, content) in enumerate(sorted(files.items())):
        k = ids[name] = f"F{i}"
        nodes[k] = {
            "path": name,
            "sha256": sha(content),
            "bytes": len(content),
            "area": area(name),
            **structure(name, content),
        }
    import posixpath

    edges = []
    for key, n in nodes.items():
        for ref in n.get("references", []):
            base = posixpath.normpath(posixpath.join(posixpath.dirname(n["path"]), ref))
            target = next(
                (
                    ids[base + suffix]
                    for suffix in ("", ".js", ".ts", ".vue", "/index.js", "/index.ts")
                    if base + suffix in ids
                ),
                None,
            )
            if target:
                edges.append({"from": key, "to": target, "kind": "uses"})
    facts = procedures(files)
    for path, tree in facts.get("trees", {}).items():
        if artifacts is not None:
            ref = f"syntax/{ids[path]}.json.gz"
            artifacts[ref] = base64.b64decode(tree, validate=True)
            nodes[ids[path]]["syntax"] = ref
    procs = {}
    for i, p in enumerate(facts["procedures"]):
        k = f"P{i}"
        p["file"] = ids[p["file"]]
        p["imports"] = sorted(set(imports(p.get("body", []))))
        p["mode"] = "host" if "body" not in p else ("linked" if p["imports"] else "local")
        procs[k] = p
        edges.append({"from": p["file"], "to": k, "kind": "declares"})
    for h in facts["bindings"]:
        h["file"] = ids[h["file"]]
        h["candidates"] = [k for k, p in procs.items() if p["symbol"].split("::")[-1] == h["handler"]]
    return {
        "schema": "transcend.module/1",
        "id": descriptor["id"],
        "platform": descriptor["platform"],
        "version": descriptor.get("version"),
        "files": nodes,
        "edges": edges,
        "procedures": procs,
        "registrations": facts["bindings"],
        "parseErrors": facts["errors"],
        "skipped": facts.get("skipped", []),
        "languages": dict(Counter(p.get("language", "php") for p in procs.values())),
        "bindings": descriptor.get("hooks", []),
        "areas": dict(Counter(n["area"] for n in nodes.values())),
        "modes": dict(Counter(p["mode"] for p in procs.values())),
        "capabilities": [
            {k: n[k] for k in ("kind", "id", "tier", "deps", "effects", "files") if k in n}
            for n in (platform_graph or {}).get("nodes", [])
        ],
        "sourceDigest": sha(encode({p: sha(data) for p, data in files.items()})),
    }
