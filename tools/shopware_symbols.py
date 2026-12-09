#!/usr/bin/env python3
"""Read a Shopware checkout and write what ZX needs to know about that version.

    python3 tools/shopware_symbols.py /path/to/shopware [name]

Copies the XSD files of the app system and writes symbols.json: entities,
webhook events with the privileges they need, script hooks, flow "aware"
names, constants that name events, the entities Shopware's services read, storefront templates with their blocks. Nothing of the checkout is
executed; PHP and Twig are read as text.

The result goes to zx/shopware/versions/<name>/. Without a name, the
checkout's release tag is used (v6.7.17.0 -> 6.7.17.0), else "trunk".

A sparse clone is enough. The checkout needs every PHP file under src/ (entities
and events also live in Storefront and Administration), the schema files, and
the storefront templates:

    git clone --depth 1 --filter=blob:none --sparse --branch v6.7.17.0 https://github.com/shopware/shopware.git
    git sparse-checkout set --no-cone '/src/Core/' '/src/Storefront/Resources/views/' '/src/**/*.php' '/LICENSE'
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys

XSD = {
    "manifest": ("src/Core/Framework/App/Manifest/Schema/manifest-3.0.xsd",
                 "src/Core/Framework/App/Manifest/Schema/manifest-2.0.xsd"),
    "custom-fields": "src/Core/System/CustomField/Schema/custom-fields-1.0.xsd",
    "entities": "src/Core/System/CustomEntity/Xml/entity-1.0.xsd",
    "admin-ui": "src/Core/System/CustomEntity/Xml/Config/AdminUi/admin-ui-1.0.xsd",
    "flow": "src/Core/Framework/App/Flow/Schema/flow-1.0.xsd",
    "cms": "src/Core/Framework/App/Cms/Schema/cms-1.0.xsd",
    "mcp": "src/Core/Framework/App/Mcp/Schema/mcp-1.0.xsd",
    "config": "src/Core/System/SystemConfig/Schema/config.xsd",
}

_NS = re.compile(r"^namespace\s+([\w\\]+)\s*;", re.M)
_USE = re.compile(r"^use\s+([\w\\]+)(?:\s+as\s+(\w+))?\s*;", re.M)
_CLASS = re.compile(r"^(?:abstract\s+|final\s+|readonly\s+)*(?:class|interface)\s+(\w+)(?:\s+extends\s+([\w\\]+))?", re.M)
_CONST = re.compile(r"const\s+(?:string\s+)?(\w+)\s*=\s*'([^']*)'")
_ENTITY_ATTR = re.compile(r"#\[(?:\w+\\)*Entity(?:Attribute)?\(\s*(?:name:\s*)?'([a-z0-9_]+)'")
_GET_NAME = re.compile(r"function\s+getEntityName\(\)[^{]*\{\s*return\s+'([a-z0-9_]+)'")
_DATA = re.compile(r"new\s+Entity(?:Collection)?Type\(\s*(\w+)::class")
_BLOCK = re.compile(r"\{%-?\s*block\s+([A-Za-z0-9_]+)")
_EXTENDS = re.compile(r"\{%-?\s*(?:sw_extends|extends)\s+(?:\{\s*template:\s*)?['\"]([^'\"]+)['\"]")


class Php(object):
    def __init__(self, path, text):
        self.path, self.text = path, text
        m = _NS.search(text)
        self.ns = m.group(1) if m else ""
        self.uses = {}
        for fq, alias in _USE.findall(text):
            self.uses[alias or fq.split("\\")[-1]] = fq
        m = _CLASS.search(text)
        self.name = m.group(1) if m else ""
        self.parent = self.resolve(m.group(2)) if m and m.group(2) else ""
        self.consts = dict(_CONST.findall(text))

    @property
    def fqcn(self):
        return (self.ns + "\\" if self.ns else "") + self.name

    def resolve(self, name):
        name = name.lstrip("\\")
        head = name.split("\\")[0]
        if head in self.uses:
            return self.uses[head] + name[len(head):]
        return (self.ns + "\\" if self.ns and "\\" not in name else "") + name


def read_php(root):
    index = {}
    for base, dirs, names in os.walk(os.path.join(root, "src")):
        dirs[:] = sorted(d for d in dirs if d not in ("node_modules", "Resources", "Test"))
        for name in sorted(names):
            if name.endswith(".php"):
                path = os.path.join(base, name)
                with open(path, encoding="utf-8", errors="replace") as fh:
                    php = Php(os.path.relpath(path, root), fh.read())
                if php.name:
                    index.setdefault(php.fqcn, php)
    return index


def const_of(index, fqcn, name, seen=()):
    """Value of a string constant, following `extends`."""
    php = index.get(fqcn)
    if php is None or fqcn in seen:
        return None
    if name in php.consts:
        return php.consts[name]
    return const_of(index, php.parent, name, seen + (fqcn,)) if php.parent else None


def entity_name(php):
    for rx in (_ENTITY_ATTR, _GET_NAME):
        m = rx.search(php.text)
        if m:
            return m.group(1)
    name = php.consts.get("ENTITY_NAME")
    return name if name and re.match(r"^[a-z0-9_]+$", name) else None


_DERIVED = re.compile(r"const\s+(?:string\s+)?ENTITY_NAME\s*=\s*([\w\\]+)::ENTITY_NAME\s*\.\s*'([a-z0-9_]+)'")


def entities(index):
    out, derived = {}, []
    for fqcn, php in index.items():
        if php.name.endswith("Definition") or _ENTITY_ATTR.search(php.text):
            name = entity_name(php)
            if name:
                out[fqcn] = name
            elif _DERIVED.search(php.text):
                derived.append(php)
    for php in derived:          # ENTITY_NAME = ProductFeatureSetDefinition::ENTITY_NAME . '_translation'
        owner, suffix = _DERIVED.search(php.text).groups()
        base = out.get(php.resolve(owner))
        if base:
            out[php.fqcn] = base + suffix
    return out


_ASSOC = re.compile(r"new\s+(\w*AssociationField)\(\s*'(\w+)'")


def associations(index, by_class):
    """entity -> {property: entity it leads to}. What a criteria path like lineItems.product.cover walks along."""
    out = {}
    for fqcn, name in by_class.items():
        php, found = index[fqcn], {}
        for m in _ASSOC.finditer(php.text):
            depth, end = 1, m.end()
            while depth and end < len(php.text):          # the arguments of this constructor call
                depth += {"(": 1, ")": -1}.get(php.text[end], 0)
                end += 1
            for ref in re.findall(r"([\w\\]+)::class", php.text[m.end():end]):
                target = name if ref in ("self", "static") else by_class.get(php.resolve(ref))
                if target:
                    found[m.group(2)] = target
                    break
        if found:
            out[name] = dict(sorted(found.items()))
    return dict(sorted(out.items()))


def hookable_from_di(root, by_class):
    found = set()
    for base, dirs, names in os.walk(os.path.join(root, "src")):
        if os.path.basename(base) != "DependencyInjection":
            continue
        for name in names:
            if not name.endswith(".php"):
                continue
            with open(os.path.join(base, name), encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            uses = dict((a or fq.split("\\")[-1], fq) for fq, a in _USE.findall(text))
            for statement in text.split(";"):
                if "'shopware.entity.hookable'" not in statement:
                    continue
                m = re.search(r"->set\(\s*([\w\\]+)::class", statement)
                if m and uses.get(m.group(1), m.group(1)) in by_class:
                    found.add(by_class[uses.get(m.group(1), m.group(1))])
    return found


def hookable_from_collector(index, by_class):
    """Before the DI tag there was a list: HookableEventCollector::HOOKABLE_ENTITIES."""
    php = index.get("Shopware\\Core\\Framework\\Webhook\\Hookable\\HookableEventCollector")
    body = re.search(r"HOOKABLE_ENTITIES\s*=\s*\[(.*?)\];", php.text, re.S) if php else None
    found = set()
    for cls in re.findall(r"(\w+)::ENTITY_NAME", body.group(1) if body else ""):
        name = by_class.get(php.resolve(cls)) or const_of(index, php.resolve(cls), "ENTITY_NAME")
        if name:
            found.add(name)
    return found


def event_data(index, fqcn, by_class, seen=()):
    """Entities in an event's payload -> the read privileges a webhook needs."""
    php = index.get(fqcn)
    if php is None or fqcn in seen:
        return []
    m = re.search(r"function\s+getAvailableData\(\)(.*?)\n    \}", php.text, re.S)
    if not m:
        return event_data(index, php.parent, by_class, seen + (fqcn,)) if php.parent else []
    out = []
    for statement in m.group(1).split("->add("):
        if "HIDDEN_FROM_WEBHOOK" in statement:
            continue
        for cls in _DATA.findall(statement):
            name = by_class.get(php.resolve(cls))
            if name and name + ":read" not in out:
                out.append(name + ":read")
    return out


def business_events(index, by_class):
    reg = index.get("Shopware\\Core\\Framework\\Event\\BusinessEventRegistry")
    events, dynamic = {}, []
    if reg is None:
        return events, dynamic
    body = re.search(r"\$classes\s*=\s*\[(.*?)\];", reg.text, re.S)
    for cls in re.findall(r"([\w\\]+)::class", body.group(1) if body else ""):
        fqcn = reg.resolve(cls)
        name = const_of(index, fqcn, "EVENT_NAME") or const_of(index, fqcn, "NAME")
        if name:
            events[name] = event_data(index, fqcn, by_class)
        else:
            dynamic.append(fqcn)
    return events, dynamic


def fixed_events(index):
    hookable = index.get("Shopware\\Core\\Framework\\Webhook\\Hookable")
    out = {}
    if hookable is None:
        return out
    names = re.search(r"HOOKABLE_EVENTS\s*=\s*\[(.*?)\];", hookable.text, re.S)
    privs = re.search(r"HOOKABLE_EVENTS_PRIVILEGES\s*=\s*\[(.*?)\];", hookable.text, re.S)
    need = dict((cls, re.findall(r"'([^']+)'", value))
                for cls, value in re.findall(r"(\w+)::class\s*=>\s*\[([^\]]*)\]", privs.group(1) if privs else ""))
    for cls, const in re.findall(r"(\w+)::class\s*=>\s*\w+::(\w+)", names.group(1) if names else ""):
        value = const_of(index, hookable.resolve(cls), const)
        if value:
            out[value] = need.get(cls, [])
    return out


def templates(root):
    """-> ({template: [blocks]}, {template: the template it extends})"""
    out, parents, views = {}, {}, os.path.join(root, "src", "Storefront", "Resources", "views")
    for base, dirs, names in os.walk(views):
        dirs.sort()
        for name in sorted(names):
            if name.endswith(".twig"):
                path = os.path.join(base, name)
                with open(path, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
                key = "@Storefront/" + os.path.relpath(path, views).replace(os.sep, "/")
                out[key] = sorted(set(_BLOCK.findall(text)))
                m = _EXTENDS.search(text)
                if m:
                    parents[key] = m.group(1)
    return out, parents


_ROUTE = re.compile(r"#\[Route\((.*?)\)\]", re.S)


def routes(index):
    """The names of Shopware's own routes: all a template can build a URL for, since an app cannot add any."""
    out = set()
    for php in index.values():
        for m in _ROUTE.finditer(php.text):
            name = re.search(r"\bname:\s*(?:'([^']+)'|([A-Za-z_\\]+)::([A-Za-z_0-9]+))", m.group(1))
            if name and name.group(1):
                out.add(name.group(1))
            elif name:                              # name: ProductPageSeoUrlRoute::ROUTE_NAME
                owner = php.fqcn if name.group(2) in ("self", "static") else php.resolve(name.group(2))
                value = const_of(index, owner, name.group(3))
                if isinstance(value, str):
                    out.add(value)
    return sorted(out)


def route_paths(index):
    """Name -> path of the storefront's routes: what a service outside the shop needs to build a URL of the shop."""
    out = {}
    for php in index.values():
        for m in _ROUTE.finditer(php.text):
            name = re.search(r"\bname:\s*'(frontend\.[^']+)'", m.group(1))
            path = re.search(r"\bpath:\s*'([^']*)'", m.group(1)) or re.match(r"\s*'([^']*)'", m.group(1))
            if name and path:
                out[name.group(1)] = path.group(1)
    return dict(sorted(out.items()))


def event_constants(index):
    """String constants that name events or extension points (`FlowExecutorExtension::NAME`,
    `CheckoutOrderPlacedEvent::EVENT_NAME`, `ProductEvents::PRODUCT_WRITTEN_EVENT`), and the entity
    names of definitions: a plugin subscribes by them, often joined with a suffix
    (`Definition::ENTITY_NAME . '.written'`)."""
    out = {}
    for fqcn, php in index.items():
        for name, value in php.consts.items():
            if not isinstance(value, str) or not re.match(r"^[A-Za-z0-9_.\-]+$", value):
                continue
            if name in ("NAME", "EVENT_NAME", "ENTITY_NAME") or name.endswith("_EVENT") or fqcn.endswith("Events"):
                out[fqcn + "::" + name] = value
    return dict(sorted(out.items()))


_SERVICE = re.compile(r"<service\b([^>]*?)(/>|>(.*?)</service>)", re.S)
_ARG_SERVICE = re.compile(r"<argument\b[^>]*\btype=\"service\"[^>]*\bid=\"([^\"]+)\"")
_CRITERIA_CALL = re.compile(r"(?:addAssociations?|getAssociation|Filter|FieldSorting|Aggregation|addFields|addGroupField)\s*\(")
_CRITERIA_PATH = re.compile(r"""['"]([A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z][A-Za-z0-9]*)*)['"]""")


def _di_services(root):
    """{service id: (class, [ids of the services it is built with])} from Shopware's container
    configuration: the XML files of older versions and the PHP files (`$services->set(X::class)
    ->args([service('a.repository'), service(Y::class)])`) of newer ones."""
    services = {}
    for base, dirs, names in os.walk(os.path.join(root, "src")):
        dirs[:] = [d for d in dirs if d not in ("node_modules", "Test", "test")]
        if "DependencyInjection" not in base and "/config/services" not in base:
            continue
        for name in names:
            with open(os.path.join(base, name), encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            if name.endswith(".xml"):
                for m in _SERVICE.finditer(text):
                    attrs = dict(re.findall(r'(\w[\w-]*)="([^"]*)"', m.group(1)))
                    if attrs.get("id"):
                        services[attrs["id"]] = (attrs.get("class") or attrs["id"], _ARG_SERVICE.findall(m.group(3) or ""))
            elif name.endswith(".php"):
                uses = dict((m.group(2) or m.group(1).split("\\")[-1], m.group(1))
                            for m in re.finditer(r"^use\s+([\w\\]+)(?:\s+as\s+(\w+))?;", text, re.M))

                def ref(tok):
                    tok = tok.strip()
                    if tok.endswith("::class"):
                        n = tok[:-len("::class")].lstrip("\\")
                        return uses.get(n, n)
                    return tok.strip("'\"")

                chunks = re.split(r"->set\(", text)[1:]
                for chunk in chunks:
                    head = re.match(r"\s*([\w\\]+::class|'[^']+'|\"[^\"]+\")\s*(?:,\s*([\w\\]+::class|'[^']+'))?", chunk)
                    if not head:
                        continue
                    sid = ref(head.group(1))
                    cls = ref(head.group(2)) if head.group(2) else sid
                    body = chunk.split("$services->")[0]
                    args = [ref(a) for a in re.findall(r"service\(\s*([\w\\]+::class|'[^']+'|\"[^\"]+\")\s*\)", body)]
                    services[sid] = (cls, args)
    return services


def service_reads(root, index, assoc):
    """Entities each of Shopware's services reads: the repositories it is built with and those of the
    services it is built with (three steps deep), and the association paths its criteria name, walked
    from those entities. A plugin that uses one of them (ProductReviewLoader) needs, as an app, the
    right to read these: the host runs Shopware's class with the app's rights."""
    services = _di_services(root)

    def repos(args):
        out = set()
        for a in args:
            if a.endswith(".repository"):
                e = a[:-len(".repository")]
                out.add(e[len("sales_channel."):] if e.startswith("sales_channel.") else e)
        return out

    memo = {}

    def reads(sid, depth):
        if (sid, depth) in memo:
            return memo[(sid, depth)]
        memo[(sid, depth)] = set()
        cls, args = services.get(sid, (sid, []))
        ents = repos(args)
        if depth:
            for a in args:
                if a in services and not a.endswith(".repository"):
                    ents |= reads(a, depth - 1)
        php = index.get(cls)
        if php is not None and ents:
            for call in _CRITERIA_CALL.finditer(php.text):
                for literal in _CRITERIA_PATH.findall(php.text[call.end():call.end() + 400].split(";")[0]):
                    for start in list(ents):
                        at = start
                        for step in literal.split("."):
                            at = assoc.get(at, {}).get(step)
                            if at is None:
                                break
                            ents.add(at)
        memo[(sid, depth)] = ents
        return ents

    out = {}
    for sid in services:
        if "\\" not in sid:
            continue
        found = reads(sid, 3)
        if found:
            out[sid] = sorted(found)
    return dict(sorted(out.items()))


def write(path, doc):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("{\n")
        keys = list(doc)
        for i, key in enumerate(keys):
            value = doc[key]
            if key in ("templates", "events", "routePaths", "associations", "eventConstants", "serviceReads"):   # one entry per line keeps version diffs readable
                rows = ["  %s: %s" % (json.dumps(k), json.dumps(value[k])) for k in value]
                text = "{\n" + ",\n".join(rows) + "\n }"
            else:
                text = json.dumps(value)
            fh.write(" %s: %s%s\n" % (json.dumps(key), text, "," if i < len(keys) - 1 else ""))
        fh.write("}\n")


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    root = argv[1].rstrip("/")

    def git(*args):
        try:
            return subprocess.run(("git", "-C", root) + args, capture_output=True, text=True).stdout.strip()
        except OSError:
            return ""

    tag = git("describe", "--tags", "--exact-match")
    version = argv[2] if len(argv) > 2 else (tag.lstrip("v") if re.match(r"^v\d+(\.\d+)+$", tag) else "trunk")
    dest = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "zx", "shopware", "versions", version)
    if os.path.isdir(os.path.join(dest, "xsd")):
        shutil.rmtree(os.path.join(dest, "xsd"))
    os.makedirs(os.path.join(dest, "xsd"))
    schemas = {}
    for name, candidates in sorted(XSD.items()):
        for rel in (candidates,) if isinstance(candidates, str) else candidates:
            if os.path.exists(os.path.join(root, rel)):     # older versions lack the newer file formats
                shutil.copyfile(os.path.join(root, rel), os.path.join(dest, "xsd", name + ".xsd"))
                schemas[name] = os.path.basename(rel)
                break
    shutil.copyfile(os.path.join(root, "LICENSE"), os.path.join(dest, "xsd", "LICENSE"))

    index = read_php(root)
    by_class = entities(index)
    events, dynamic = business_events(index, by_class)
    events.update(fixed_events(index))
    hooks = set()
    for php in index.values():
        if "HOOK_NAME" in php.consts:
            hooks.add(php.consts["HOOK_NAME"])
    aware = set()
    for fqcn, php in index.items():
        if php.name.endswith("Aware") and re.search(r"^interface\s", php.text, re.M) and (
                "\\Framework\\Event\\" in fqcn or "\\Flow\\Dispatching\\Aware\\" in fqcn):
            aware.add(php.name[0].lower() + php.name[1:])
    config = index.get("Shopware\\Core\\Framework\\App\\Validation\\ConfigValidator")
    components = re.search(r"ALLOWED_APP_CONFIGURATION_COMPONENTS\s*=\s*\[(.*?)\];", config.text, re.S) if config else None
    requirements = []
    for fqcn, php in index.items():
        if "\\App\\Validation\\Requirements\\" in fqcn:
            m = re.search(r"function\s+name\(\)[^{]*\{\s*return\s+'([^']+)'", php.text)
            if m:
                requirements.append(m.group(1))
    loader = index.get("Shopware\\Core\\Framework\\App\\Template\\TemplateLoader")
    view_dirs = re.search(r"ALLOWED_TEMPLATE_DIRS\s*=\s*\[(.*?)\];", loader.text, re.S) if loader else None

    doc = {
        "source": {"repository": "shopware/shopware", "commit": git("rev-parse", "HEAD"),
                   "date": git("log", "-1", "--format=%cI"), "tag": tag, "version": version},
        "schemas": schemas,
        "entities": sorted(set(by_class.values())),
        "associations": associations(index, by_class),
        "hookableEntities": sorted(hookable_from_di(root, by_class) | hookable_from_collector(index, by_class)),
        "events": dict((k, events[k]) for k in sorted(events)),
        "eventPrefixes": ["state_enter.", "state_leave."],
        "dynamicEventClasses": sorted(dynamic),
        "scriptHooks": sorted(h for h in hooks if "{" not in h),
        "scriptHookPrefixes": sorted(h.split("{")[0] for h in hooks if "{" in h),
        "flowAware": sorted(aware),
        "configComponents": re.findall(r"'([^']+)'", components.group(1)) if components else [],
        "requirements": sorted(requirements),
        "appViewDirs": re.findall(r"'([^']+)'", view_dirs.group(1)) if view_dirs else [],
        # labels in theme.json are deprecated where Shopware converts them into administration snippets
        "themeSnippets": os.path.exists(os.path.join(root, "src/Storefront/Theme/Snippet/ThemeSnippetFileWriter.php")),
        "eventConstants": event_constants(index),
        "serviceReads": service_reads(root, index, associations(index, by_class)),
        "routes": routes(index),
        "routePaths": route_paths(index),
        "templateExtends": templates(root)[1],
        "templates": templates(root)[0],
    }
    write(os.path.join(dest, "symbols.json"), doc)
    print("%s: schemas %d, entities %d, hookable %d, events %d (+%d dynamic), script hooks %d, aware %d, "
          "templates %d, blocks %d"
          % (version, len(schemas), len(doc["entities"]), len(doc["hookableEntities"]), len(doc["events"]), len(dynamic),
             len(doc["scriptHooks"]), len(doc["flowAware"]), len(doc["templates"]),
             sum(len(b) for b in doc["templates"].values())))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
