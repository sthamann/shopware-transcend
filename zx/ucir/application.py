"""Assemble source-derived callables into an immutable, tenant-scoped application."""

import gzip
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

from . import link, linkage, package
from .module import imports

SCHEMA = "transcend.application/1"
HERE = Path(__file__).parent
MISSING = object()


def compact(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True).encode()


def literal(node):
    if not node:
        return MISSING
    c = node.get("children", {})
    kind = node["type"]
    if kind in ("Scalar_String", "Scalar_Int", "Scalar_Float"):
        return c["value"]
    if kind == "Expr_ConstFetch":
        key = linkage.name(c.get("name")).lower()
        if key in ("true", "false", "null"):
            return json.loads(key)
    if kind == "Expr_Array":
        seq = []
        pairs = {}
        for item in c.get("items", []):
            if not item:
                return MISSING
            info = item["children"]
            value = literal(info.get("value"))
            if value is MISSING or info.get("unpack") or info.get("byRef"):
                return MISSING
            if "key" not in info:
                seq.append(value)
            elif isinstance(key := literal(info["key"]), str):
                pairs[key] = value
            else:
                return MISSING
        if pairs and seq:
            return MISSING
        return pairs or seq
    return MISSING


def xml_services(files):
    """Only plain value arguments and named service declarations. Never evaluate expressions."""
    result = {}
    for path, raw in sorted(files.items()):
        if not path.endswith("services.xml") or len(raw) > 2 << 20 or b"<!DOCTYPE" in raw.upper():
            continue
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            continue
        params = {p.get("key"): p.text for p in root.iter() if p.tag.split("}")[-1] == "parameter"}
        for n in root.iter():
            if n.tag.split("}")[-1] != "service" or not n.get("id"):
                continue
            args = []
            for a in n:
                if a.tag.split("}")[-1] != "argument":
                    continue
                value = MISSING
                if a.get("type") == "service" and a.get("id"):
                    value = {"inject": a.get("id")}
                elif len(a) == 0 and a.text and not a.get("type"):
                    v = a.text.strip()
                    if v.startswith("%") and v.endswith("%"):
                        v = params.get(v[1:-1])
                    if v and not v.startswith(("%", "@")):
                        value = int(v) if re.fullmatch(r"-?\d{1,15}", v) else v
                args.append(value)
            result[n.get("class", n.get("id"))] = args
    return result


def classes(module, artifacts, files):
    """Project static defaults and simple constructor assignments. Retain other bodies as callable entries."""
    services = xml_services(files)
    methods = {(p["file"], tuple(p["range"])): k for k, p in module["procedures"].items() if "range" in p}
    owners = {p["symbol"].rpartition("::")[0] for p in module["procedures"].values() if "::" in p["symbol"]}
    initial, defaults, edges = {}, {}, {}
    for fid, info in module["files"].items():
        if not info.get("syntax") or not info["path"].lower().endswith(".php"):
            continue
        tree = json.loads(gzip.decompress(artifacts[info["syntax"]]))
        for node in linkage.walk(tree):
            kind = node["type"]
            c = node.get("children", {})
            if kind in ("Stmt_ClassMethod", "Stmt_Function"):
                key = methods.get((fid, tuple(node["range"])))
                if not key:
                    continue
                for arg in c.get("params", []):
                    data = arg["children"]
                    value = literal(data.get("default"))
                    if value is not MISSING:
                        defaults.setdefault(key, {})[linkage.name(data["var"])] = value
            if kind != "Stmt_Class":
                continue
            body = c.get("stmts", [])
            entries = [
                (methods[(fid, tuple(fn["range"]))], fn["children"])
                for fn in body
                if fn["type"] == "Stmt_ClassMethod" and (fid, tuple(fn["range"])) in methods
            ]
            if not entries:
                continue
            owner = module["procedures"][entries[0][0]]["symbol"].rpartition("::")[0]
            values = initial.setdefault(owner, {})
            for prop in body:
                if prop["type"] != "Stmt_Property" or prop["children"].get("flags", 0) & 8:
                    continue
                for field in prop["children"].get("props", []):
                    d = field["children"]
                    value = literal(d.get("default"))
                    if value is not MISSING:
                        values[linkage.name(d["name"])] = value
            for k, ctor in entries:
                if linkage.name(ctor["name"]).lower() != "__construct":
                    continue
                deps = services.get(owner, [])
                bound = {}
                for i, arg in enumerate(ctor.get("params", [])):
                    d = arg["children"]
                    name = linkage.name(d.get("var"))
                    val = deps[i] if i < len(deps) else literal(d.get("default"))
                    if val is MISSING:
                        hint = linkage.typed(d.get("type"))
                        if hint in owners or "\\" in hint:
                            val = {"inject": hint}
                    if val is not MISSING:
                        bound[name] = val
                lines = module["procedures"][k].get("body", [])
                writes = {}
                for line in lines:
                    expr = line[1] if line[0] == "eval" else []
                    if not (
                        len(expr) == 4
                        and expr[:2] == ["write", "this"]
                        and len(expr[2]) == 1
                        and expr[2][0][0] == "literal"
                        and expr[3][0] == "local"
                    ):
                        break
                    writes[expr[2][0][1]] = expr[3][1]
                else:
                    for field, param in writes.items():
                        if param not in bound:
                            continue
                        value = bound[param]
                        if (
                            isinstance(value, dict)
                            and set(value) == {"inject"}
                            and isinstance(value["inject"], str)
                        ):
                            target = value["inject"]
                            if target in owners:
                                edges[(owner, field)] = target
                            value = {
                                "port": "config" if target.endswith("\\SystemConfigService") else "service",
                                "id": target,
                            }
                        values[field] = value
    return {k: v for k, v in initial.items() if v}, defaults, edges


def component(base, key):
    _, files, artifacts = package.unpack((base / "extension.ucir").read_bytes(), key)
    module = json.loads((base / "linked.module.json").read_bytes())
    owner = module["id"]
    initial, defaults, edges = classes(module, artifacts, files)
    procs = module["procedures"].copy()
    ui = json.loads((base / "interface.module.json").read_bytes())
    procs.update(ui["procedures"])
    if (base / "inferred.module.json").exists():
        for label, p in json.loads((base / "inferred.module.json").read_bytes())["procedures"].items():
            procs["observed:" + label] = {**p, "symbol": "observed:" + label}
    symbols = defaultdict(list)
    for k, p in procs.items():
        symbols[p["symbol"]].append(k)
    scopes = {}
    methods = {}
    exported = {}
    links = []

    # Component receivers are scoped by the source object, including Vue methods and computed fields.
    members = defaultdict(list)
    for k, p in procs.items():
        if p.get("language") != "javascript" or not p.get("body"):
            continue
        spec = p.get("receiver")
        if not spec:
            continue
        slot = p["file"] + "/" + spec["key"]
        scopes[k] = slot
        members[(slot, p["symbol"].split("::")[-1])].append(k)
        if p["symbol"] == "data" and not p["params"] and len(p["body"]) == 1:
            stmt = p["body"][0]
            if stmt[0] == "return" and stmt[1][0] == "object":
                for field, value in stmt[1][1]:
                    if value[0] == "literal":
                        initial.setdefault(slot, {})[field] = value[1]

    def local_call(entry, label, params, computed):
        src = scopes.get(entry)
        matches = members.get((src, label), [])
        if len(matches) == 1:
            key = matches[0]
            method = procs[key]
            if (method["receiver"]["kind"] == "computed") == computed and len(method["params"]) == len(params):
                links.append({"from": entry, "field": label, "to": key})
                return ["call", key, True, rewrite(params, src, entry)]
        return None

    def rewrite(x, scope, entry):
        if not isinstance(x, list):
            return x
        if entry in scopes and procs[entry].get("language") == "javascript" and len(x) == 3:
            if (
                x[0] == "import"
                and isinstance(x[1], str)
                and x[1].startswith("js:method:")
                and x[2][:1] == [["local", "this"]]
            ):
                call = local_call(entry, x[1][10:], x[2][1:], False)
                if call:
                    return call
            if x[:2] == ["index", ["local", "this"]] and x[2][0] == "literal" and isinstance(x[2][1], str):
                call = local_call(entry, x[2][1], [], True)
                if call:
                    return call
        if len(x) == 3 and x[0] == "import" and x[1].startswith("method:") and x[2]:
            obj = x[2][0]
            if (
                len(obj) == 3
                and obj[:2] == ["index", ["local", "this"]]
                and obj[2][0] == "literal"
                and isinstance(obj[2][1], str)
            ):
                cls = edges.get((scope, obj[2][1]))
                candidates = symbols.get(str(cls) + "::" + x[1][7:], [])
                if cls and len(candidates) == 1:
                    target = candidates[0]
                    q = procs[target]
                    if q.get("public") and q.get("body") and len(x[2]) - 1 <= len(q["params"]):
                        links.append({"from": entry, "field": obj[2][1], "to": target})
                        return ["import", "service:" + target, [rewrite(v, scope, entry) for v in x[2][1:]]]
        return [rewrite(v, scope, entry) for v in x]

    for k, p in procs.items():
        if "body" not in p:
            continue
        scope = p["symbol"].rpartition("::")[0]
        if scope and k not in scopes:
            scopes[k] = scope if p.get("language") != "javascript" else p["file"] + "/" + scope
        methods[k] = {n: p[n] for n in ("language", "public", "params", "signature") if n in p}
        methods[k]["body"] = rewrite(p["body"], scope, k)
        if p.get("public") and p["body"]:
            exported[k] = {"name": p["symbol"], "params": p["params"], "scope": scopes.get(k)}
    listeners = []
    gaps = []

    def subscribe(topic, symbol, source, paths=None, priority=0, is_filter=False):
        if not isinstance(topic, str) or not topic:
            return
        ids = symbols.get(symbol, [])
        entry = ids[0] if len(ids) == 1 else None
        if entry not in exported:
            gaps.append({"event": topic, "handler": symbol, "reason": "native or ambiguous"})
            return
        params = procs[entry]["params"]
        if paths is None:
            paths = [""] if len(params) == 1 else ["/" + name for name in params]
        paths = paths[: len(params)]
        if any(name not in defaults.get(entry, {}) for name in params[len(paths) :]):
            gaps.append({"event": topic, "handler": symbol, "reason": "missing arguments"})
            return
        listeners.append(
            {
                "event": topic,
                "owner": owner,
                "entry": entry,
                "inputs": paths,
                "priority": priority if isinstance(priority, int) else 0,
                "filter": is_filter,
                "source": source,
            }
        )

    if "shopware/graph.json" in artifacts:
        for node in json.loads(artifacts["shopware/graph.json"]).get("nodes", []):
            detail = node.get("config") or {}
            for event in detail.get("events") or []:
                if isinstance(event, dict) and event.get("method") and detail.get("class"):
                    subscribe(
                        event.get("event"),
                        detail["class"] + "::" + event["method"],
                        "shopware",
                        [""],
                        event.get("priority"),
                    )
    for hook in module.get("bindings", []):
        if hook["kind"] == "observer" and hook.get("class"):
            topic = {
                "sales_order_place_after": "checkout.order.placed",
                "sales_model_service_quote_submit_before": "checkout.order.before",
            }.get(hook["name"], "magento." + hook["name"])
            subscribe(topic, hook["class"] + "::execute", "magento2", ["@observer"])
        if hook["kind"] == "total" and hook.get("class"):
            subscribe(
                "cart.totals", hook["class"] + "::collect", "magento2", ["/quote", "/shippingAssignment", "/total"]
            )
    for reg in module["registrations"]:
        if reg["kind"] not in ("add_action", "add_filter") or not reg["event"]:
            continue
        ids = reg["candidates"]
        label = procs[ids[0]]["symbol"] if len(ids) == 1 else reg["handler"]
        topic, paths = {
            "woocommerce_cart_calculate_fees": ("cart.fees", ["/cart"]),
            "woocommerce_checkout_order_processed": ("checkout.order.placed", ["/order/id", "/posted", "/order"]),
            "woocommerce_check_cart_items": ("cart.validate", []),
        }.get(reg["event"], ("wordpress." + reg["event"], None))
        subscribe(topic, label, "woocommerce", paths, is_filter=reg["kind"] == "add_filter")
    for event in json.loads((base / "interface.json").read_bytes())["events"]:
        subscribe("ui." + owner + "." + event["entry"], procs[event["entry"]]["symbol"], "interface", [])
    return (
        {
            "source": module["sourceDigest"],
            "module": {"schema": module["schema"], "procedures": methods},
            "initial": initial,
            "defaults": defaults,
            "scopes": scopes,
        },
        {"exports": exported, "links": links, "gaps": gaps, "platform": module["platform"]},
        listeners,
    )


def assemble(root, rows, key, tenant, routes):
    if not isinstance(tenant, str) or not re.fullmatch(r"[\w.-]{1,96}", tenant):
        raise ValueError("invalid application tenant")
    packages, catalog, events = {}, {}, defaultdict(list)
    for row in rows:
        owner = row["id"]
        packages[owner], catalog[owner], listeners = component(root / "extensions" / owner, key)
        for listener in listeners:
            events[listener.pop("event")].append(listener)
    if not isinstance(routes, list) or len(routes) > 2048:
        raise ValueError("invalid route set")
    available = {}
    for route in routes:
        if not isinstance(route, dict) or not route:
            raise ValueError("invalid listener")
        service = "import" in route
        keys = {"import", "provider"} if service else {"event", "filter", "priority"}
        if set(route) - (keys | {"owner", "name", "inputs"}):
            raise ValueError("invalid route keys")
        owner, name = route.get("owner"), route.get("name")
        target = route.get("provider") if service else owner
        topic = route.get("import" if service else "event")
        if not all(isinstance(s, str) and s for s in [owner, target, name, topic]) or owner not in packages:
            raise ValueError("invalid route endpoint")
        ids = [k for k, p in catalog.get(target, {}).get("exports", {}).items() if p["name"] == name]
        if len(ids) != 1:
            raise ValueError("route requires a unique public executable method and event")
        entry = ids[0]
        inputs = route.get("inputs", [])
        if (
            not isinstance(inputs, list)
            or len(inputs) != len(catalog[target]["exports"][entry]["params"])
            or any(
                not isinstance(x, str)
                or len(x) > 512
                or (x and not x.startswith("/"))
                or re.search("~(?![01])", x)
                for x in inputs
            )
            or type(route.get("priority", 0)) is not int
            or not isinstance(route.get("filter", False), bool)
        ):
            raise ValueError("map each argument to a JSON pointer")
        if service:
            if owner not in available:
                available[owner] = set(imports(packages[owner]["module"]["procedures"]))
            if topic.startswith("service:") or topic not in available[owner] or target == owner:
                raise ValueError("expected an unresolved import and a different provider")
            providers = packages[owner].setdefault("providers", {})
            if topic in providers:
                raise ValueError("ambiguous service route")
            providers[topic] = {"owner": target, "entry": entry, "inputs": inputs}
            continue
        events[topic].append(
            {
                "owner": owner,
                "entry": entry,
                "inputs": inputs,
                "filter": route.get("filter", False),
                "priority": route.get("priority", 0),
                "source": "explicit",
            }
        )
    for items in events.values():
        items.sort(key=lambda i: (-i["priority"], i["owner"]))
    image = compact({"schema": SCHEMA, "tenant": tenant, "packages": packages, "events": events})
    if len(image) > 64 << 20:
        raise ValueError("application exceeds 64 MiB")
    summary = {
        "schema": SCHEMA,
        "tenant": tenant,
        "pin": package.sha(image),
        "events": len(events),
        "listeners": sum(map(len, events.values())),
        "exports": sum(len(c["exports"]) for c in catalog.values()),
        "services": sum(len(c["links"]) for c in catalog.values()),
        "unresolved": sum(len(c["gaps"]) for c in catalog.values()),
    }
    if providers_count := sum(len(p.get("providers", {})) for p in packages.values()):
        summary["providers"] = providers_count
    registry = {**summary, "routes": routes, "bindings": events, "packages": catalog}
    return {
        "application.json": image,
        "catalog.json": compact(registry),
        "ZxApplication.zip": plugin(root, image, registry),
    }, summary


def dispatch(path, frame):
    raw = compact(frame)
    if len(raw) > 512 * 1024 - 1:
        raise ValueError("application frame limit")
    response = subprocess.run(
        [link.binary(), "dispatch", path], input=raw + b"\n", capture_output=True, timeout=12, check=True
    )
    return json.loads(response.stdout)


def command(a):
    path = a.release / "application.json"
    if not a.sha256 or package.sha(path.read_bytes()) != a.sha256:
        raise ValueError("application pin mismatch")
    reply = dispatch(path, json.loads(a.transaction.read_bytes()))
    print(package.encode(reply).decode(), end="")
    return 0 if reply["status"] == "committed" else 2


def plugin(root, image, registry):
    from .. import source

    # Reuse Shopware's native tax calculation, stable line IDs, form and order conversion checks.
    plan = root / "rust/plan.json"
    rules = json.loads(plan.read_bytes())["rules"] if plan.exists() else []
    old = package.archive(
        link.adapter({"rules": [r for r in rules if r["emit"]["op"] == "date"]})["ZxPortable.zip"]
    )
    out = {}
    for path, body in old.items():
        name = path.removeprefix("ZxPortable/").replace("ZxPortable.php", "ZxApplication.php")
        if name in ("src/Client.php", "src/Resources/plan.json"):
            continue
        if name.endswith((".php", ".xml")) or name == "composer.json":
            body = (
                body.replace(b"Portable", b"Application")
                .replace(b"zx/portable", b"zx/application")
                .replace(b"zx-portable", b"zx-application")
            )
        if name == "src/Processor.php":
            body = body.replace(
                b"        foreach ($toCalculate->getLineItems()->filterType",
                b"        if (!$this->client->enabled()) return;\n        foreach ($toCalculate->getLineItems()->filterType",
                1,
            )
            body = body.replace(
                b"        $request = $this->requests",
                b"        if (!$this->client->enabled()) return;\n        $request = $this->requests",
                1,
            )
        if name == "src/Resources/config/services.xml":
            body = body.replace(
                b'<service id="Zx\\Application\\Client"/>',
                b'<service id="Zx\\Application\\Dispatcher" public="true"/>\n    <service id="Zx\\Application\\Client"><argument type="service" id="Zx\\Application\\Dispatcher"/></service>',
            )
        out[name] = body
    for name in ("Dispatcher.php", "Client.php"):
        out["src/" + name] = (HERE / "shop" / name).read_bytes()
    out["src/Resources/application.json"] = image
    # A provider needs an event grant in the shop, even when it is reached only by another owner.
    providers = sorted({r["provider"] for r in registry["routes"] if "provider" in r})
    out["src/Resources/manifest.json"] = compact(
        {
            "tenant": registry["tenant"],
            "pin": registry["pin"],
            "adapterFiles": {name: package.sha(data) for name, data in out.items()
                             if name != "src/Resources/application.json"},
            "optionalDates": [
                [r["owner"], r["emit"]["key"]] for r in rules
                if r["emit"]["op"] == "date" and r["emit"].get("required") is False
            ],
            **({"providers": providers} if providers else {}),
            "topics": {key: sorted({x["owner"] for x in group}) for key, group in registry["bindings"].items()},
        }
    )
    return source.zip_bytes(out, "ZxApplication")
