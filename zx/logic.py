"""The logic graph (L2): what each entry point of a plugin reads, writes and calls.

The capability graph (L1, zx/decompile.py) says what a plugin *is*: a cart processor, a subscriber to
`checkout.order.placed`, a controller. This module says what each of those does when it runs, method by
method, read from a real PHP syntax tree (zx/analyzer/analyze.php, nikic/php-parser):

  reads    configuration keys, entities and the fields their criteria name, parts of the cart, of the
           customer's context, of the event, SQL tables
  writes   the cart (line items added or removed, errors), entities, configuration, SQL tables, the
           data a collector hands to its processor
  emits    events and messages; outgoing HTTP
  calls    the plugin's own methods it reaches, and Shopware's services it uses (a calculator)

Facts are followed through the plugin's own methods and services: what a handler reaches through
`$this->erp->send()` counts for the handler.

From the entry points and their facts the module derives the *bus*: the synchronous places in the shop
where the plugin has to be called during a request, with what each call needs in advance (prefetch) and
what it may change. A hook ZX can serve is registered (`hooks`); a synchronous place it cannot serve yet
is listed with the reason (`unserved`).

The analyzer needs PHP 8.1 and its Composer packages (zx/analyzer/vendor). Without them `build`
raises AnalyzerMissing; nothing is guessed.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile

from . import shopware as sw

ANALYZER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "analyzer")
LOGIC_VERSION = "logic/1"


class AnalyzerMissing(RuntimeError):
    pass


def php_binary():
    return os.environ.get("ZX_PHP") or shutil.which("php")


def analyzer_ready():
    return bool(php_binary()) and os.path.isfile(os.path.join(ANALYZER, "vendor", "autoload.php"))


def install_analyzer():
    """Install the analyzer's Composer packages next to it, if Composer is there. -> bool"""
    if analyzer_ready():
        return True
    composer = shutil.which("composer")
    if not composer or not php_binary():
        return False
    run = subprocess.run([composer, "install", "--no-interaction", "--quiet", "--no-dev"], cwd=ANALYZER,
                         capture_output=True, text=True, timeout=600)
    return run.returncode == 0 and analyzer_ready()


def analyze(files):
    """{path: bytes} of a package -> the analyzer's facts (classes, methods, calls)."""
    if not analyzer_ready() and not install_analyzer():
        raise AnalyzerMissing("The PHP analyzer needs PHP 8.1+ and `composer install` in %s." % ANALYZER)
    folder = tempfile.mkdtemp(prefix="zx-logic-")
    try:
        for path, data in files.items():
            if path.endswith(".php"):
                full = os.path.join(folder, path)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as fh:
                    fh.write(data)
        # notices go to stderr: stdout is the JSON alone, whatever a newer PHP finds to say about the analyzer
        run = subprocess.run([php_binary(), "-d", "memory_limit=1G", "-d", "display_errors=stderr", os.path.join(ANALYZER, "analyze.php"), folder],
                             capture_output=True, text=True, timeout=900)
        if run.returncode != 0:
            raise RuntimeError("analyzer failed: " + (run.stderr or run.stdout)[-2000:])
        return json.loads(run.stdout)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# --- types -----------------------------------------------------------------------------------------

def short(name):
    return (name or "").rsplit("\\", 1)[-1]


# What Shopware's methods return, where a plugin goes on calling: (class, method) -> class.
# Short names; a method found on any class of that short name counts.
RETURNS = {
    ("Cart", "getLineItems"): "LineItemCollection", ("Cart", "getPrice"): "CartPrice",
    ("Cart", "getErrors"): "ErrorCollection", ("Cart", "getDeliveries"): "DeliveryCollection",
    ("Cart", "get"): "LineItem", ("Cart", "getData"): "CartDataCollection",
    ("LineItemCollection", "filterGoods"): "LineItemCollection", ("LineItemCollection", "filterType"): "LineItemCollection",
    ("LineItemCollection", "filter"): "LineItemCollection", ("LineItemCollection", "filterFlatByType"): "array",
    ("LineItemCollection", "getFlat"): "array", ("LineItemCollection", "getPrices"): "PriceCollection",
    ("LineItemCollection", "get"): "LineItem", ("LineItemCollection", "first"): "LineItem",
    ("LineItemCollection", "getElements"): "array", ("LineItemCollection", "getReferenceIds"): "array",
    ("LineItem", "getPrice"): "CalculatedPrice", ("LineItem", "getChildren"): "LineItemCollection",
    ("LineItem", "getPriceDefinition"): "PriceDefinitionInterface",
    ("PriceCollection", "sum"): "CalculatedPrice", ("CalculatedPrice", "getCalculatedTaxes"): "CalculatedTaxCollection",
    ("CartPrice", "getCalculatedTaxes"): "CalculatedTaxCollection",
    ("SalesChannelContext", "getContext"): "Context", ("SalesChannelContext", "getCustomer"): "CustomerEntity",
    ("SalesChannelContext", "getSalesChannel"): "SalesChannelEntity", ("SalesChannelContext", "getCurrency"): "CurrencyEntity",
    ("SalesChannelContext", "getCurrentCustomerGroup"): "CustomerGroupEntity",
    ("SalesChannelContext", "getShippingMethod"): "ShippingMethodEntity",
    ("SalesChannelContext", "getPaymentMethod"): "PaymentMethodEntity",
    ("SalesChannelContext", "getShippingLocation"): "ShippingLocation", ("SalesChannelContext", "getTaxRules"): "TaxRuleCollection",
    ("EntityRepository", "search"): "EntitySearchResult", ("EntityRepository", "searchIds"): "IdSearchResult",
    ("SalesChannelRepository", "search"): "EntitySearchResult", ("SalesChannelRepository", "searchIds"): "IdSearchResult",
    ("EntitySearchResult", "getEntities"): "EntityCollection", ("EntitySearchResult", "first"): "Entity",
    ("CartService", "getCart"): "Cart", ("CartService", "add"): "Cart", ("CartService", "recalculate"): "Cart",
}

# Getters of events that hand out something a handler goes on with.
EVENT_GETTERS = {
    "getSalesChannelContext": "SalesChannelContext", "getContext": "Context", "getCart": "Cart",
    "getPage": "Page", "getOrder": "OrderEntity", "getCustomer": "CustomerEntity", "getRequest": "Request",
    "getCriteria": "Criteria", "getResult": "EntitySearchResult", "getEntities": "array",
    "getLineItem": "LineItem", "getPagelet": "Pagelet", "getResponse": "Response",
}


def _origin_root(desc, depth=0):
    """The variable, property or parameter an expression starts from."""
    if depth > 30 or not isinstance(desc, dict):
        return None
    if desc.get("kind") in ("var", "property"):
        frm = desc.get("from")
        if frm and desc.get("kind") == "var" and frm.get("kind") in ("call", "var", "property", "element"):
            inner = _origin_root(frm, depth + 1)
            return inner or desc
        return desc
    if desc.get("kind") in ("call", "element", "field"):
        return _origin_root(desc.get("on") or desc.get("of"), depth + 1)
    return None


class Types(object):
    """Resolves the type of a described expression inside one class."""

    def __init__(self, classes):
        self.classes = classes

    def of(self, desc, depth=0):
        if depth > 30 or not isinstance(desc, dict):
            return None
        k = desc.get("kind")
        if k in ("var", "property"):
            return desc.get("type") or (self.of(desc.get("from"), depth + 1) if desc.get("from") else None)
        if k in ("new", "class"):
            return desc.get("type")
        if k == "call":
            on = self.of(desc.get("on"), depth + 1)
            meth = desc.get("method")
            if on is None:
                return None
            own = self.classes.get(on)
            if own and meth in own.get("methods", {}):
                return own["methods"][meth].get("returns")
            got = RETURNS.get((short(on), meth))
            if got:
                return got
            if short(on).endswith("Event") and meth in EVENT_GETTERS:
                return EVENT_GETTERS[meth]
            return None
        if k == "either":
            for d in desc.get("of") or []:
                t = self.of(d, depth + 1)
                if t:
                    return t
        return None


# --- facts -----------------------------------------------------------------------------------------

CONFIG_READ = {"get", "getString", "getInt", "getFloat", "getBool", "getDomain", "all"}
CONFIG_WRITE = {"set", "delete", "setMultiple", "deletePluginConfiguration", "saveConfig"}
REPO_READ = {"search", "searchIds", "aggregate"}
REPO_WRITE = {"create", "update", "upsert", "delete", "clone", "merge", "createVersion"}
CART_WRITE = {"add", "remove", "addErrors", "setErrors", "addLineItems", "setLineItems", "setPrice",
              "addExtension", "setData", "addState", "removeState", "setDeliveries", "markModified"}
SQL_READ = {"fetchAllAssociative", "fetchAssociative", "fetchOne", "fetchFirstColumn", "fetchAllKeyValue",
            "fetchAllAssociativeIndexed", "executeQuery", "fetchAllNumeric", "fetchNumeric"}
SQL_WRITE = {"executeStatement", "insert", "update", "delete", "executeUpdate", "exec"}
CRITERIA_FIELD_CLASSES = ("EqualsFilter", "EqualsAnyFilter", "ContainsFilter", "RangeFilter", "PrefixFilter",
                          "SuffixFilter", "FieldSorting", "CountAggregation", "TermsAggregation", "SumAggregation",
                          "MaxAggregation", "MinAggregation", "AvgAggregation", "EntityAggregation")
_SQL_TABLE = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE|TABLE)\s+`?([a-z_][a-z0-9_]*)`?", re.I)


def _value(desc):
    if isinstance(desc, dict) and desc.get("kind") == "value":
        return desc.get("value")
    if isinstance(desc, dict) and desc.get("kind") == "var" and isinstance(desc.get("from"), dict):
        return _value(desc["from"])
    return None


def _string(desc, consts):
    v = _value(desc)
    if isinstance(v, str):
        return v
    if isinstance(v, dict) and "const" in v:
        return consts.get(v["const"]) if isinstance(consts.get(v["const"]), str) else None
    return None


def _numbers(desc, out, depth=0):
    """Number literals in an expression: the plugin's thresholds and defaults."""
    if depth > 40:
        return
    if isinstance(desc, dict):
        if desc.get("kind") == "value" and isinstance(desc.get("value"), (int, float)) and not isinstance(desc.get("value"), bool):
            out.add(desc["value"])
        for v in desc.values():
            _numbers(v, out, depth + 1)
    elif isinstance(desc, list):
        for v in desc:
            _numbers(v, out, depth + 1)


def _criteria(desc, calls, news, consts):
    """Fields and associations a Criteria names: from `new X('field')` in its construction and in the
    calls made on the variable it lives in."""
    fields, assocs = set(), set()
    root = desc if isinstance(desc, dict) else {}
    name = root.get("name") if root.get("kind") == "var" else None

    def from_new(n):
        if n.get("kind") == "new" and short(n.get("type")) in CRITERIA_FIELD_CLASSES and n.get("args"):
            f = _string(n["args"][0], consts)
            if f:
                fields.add(f)
            if short(n.get("type")) == "EqualsAnyFilter" and len(n["args"]) > 0:
                pass
        for a in n.get("args") or []:
            if isinstance(a, dict) and a.get("kind") == "new":
                from_new(a)

    for call in calls:
        on = call.get("on") or {}
        if name and on.get("kind") == "var" and on.get("name") == name:
            if call.get("method") in ("addAssociation", "getAssociation") and call.get("args"):
                a = _string(call["args"][0], consts)
                if a:
                    assocs.add(a)
            if call.get("method") == "addAssociations" and call.get("args"):
                v = _value(call["args"][0])
                for item in (v or {}).get("array", []) if isinstance(v, dict) else []:
                    if isinstance(item, str):
                        assocs.add(item)
            for a in call.get("args") or []:
                if isinstance(a, dict):
                    from_new(a)
    return sorted(fields), sorted(assocs)


def _shop_entities():
    return set(sw.symbols().get("entities") or [])


class Reader(object):
    """Facts of one method, followed through the plugin's own code."""

    def __init__(self, analysis, services, consts):
        self.classes = analysis.get("classes") or {}
        self.types = Types(self.classes)
        self.services = services      # class -> service definition (L1), for repository bindings
        self.consts = consts

    def repository_entity(self, cls, prop):
        """The entity of a repository property: the service id at the position of the constructor
        parameter of that name, in the plugin's service definition."""
        info = self.classes.get(cls) or {}
        ctor = (info.get("methods") or {}).get("__construct") or {}
        params = list((ctor.get("params") or {}).keys())
        svc = self.services.get(cls) or {}
        args = svc.get("args") or []
        named = (svc.get("named") or {}).get(prop)
        if isinstance(named, str) and named.endswith(".repository"):
            ent = named[:-len(".repository")]
            return ent[len("sales_channel."):] if ent.startswith("sales_channel.") else ent
        if prop in params:
            i = params.index(prop)
            if i < len(args) and isinstance(args[i], str) and args[i].endswith(".repository"):
                ent = args[i][:-len(".repository")]
                return ent[len("sales_channel."):] if ent.startswith("sales_channel.") else ent
        for sid in svc.get("bind", {}).get(prop, []) if isinstance(svc.get("bind"), dict) else []:
            if sid.endswith(".repository"):
                return sid[:-len(".repository")]
        # a parameter named after its entity: $productRepository. Without an argument of its own the
        # container autowires it, and Shopware names an alias for each entity's repository so:
        # `EntityRepository $salesChannelDomainRepository` is sales_channel_domain.repository.
        m = re.match(r"^([a-z][A-Za-z0-9]*)Repository$", prop or "")
        if m:
            ent = re.sub(r"(?<!^)(?=[A-Z])", "_", m.group(1)).lower()
            explicit = prop in params and params.index(prop) < len(args) and args[params.index(prop)] is not None
            own = set(v for k, v in (self.consts or {}).items() if str(k).endswith("::ENTITY_NAME") and isinstance(v, str))
            if not explicit and (ent in _shop_entities() or ent in own):
                return ent
            return ent + "?"
        return None

    def facts(self, cls, method, seen=None, at=None):
        seen = set() if seen is None else seen
        key = "%s::%s" % (cls, method)
        out = {"reads": [], "writes": [], "emits": [], "net": [], "uses": [], "reaches": [], "unresolved": [], "numbers": set()}
        if key in seen:
            return out
        seen.add(key)
        info = (self.classes.get(cls) or {}).get("methods", {}).get(method)
        if info is None:
            return out
        file = (self.classes.get(cls) or {}).get("file")
        calls = info.get("calls") or []
        for call in calls:
            self._call(cls, call, calls, info, file, out, seen)
        for n in info.get("new") or []:
            _numbers(n.get("args"), out["numbers"])
        for internal in info.get("internal") or []:
            if internal != method and internal in (self.classes.get(cls) or {}).get("methods", {}):
                out["reaches"].append(cls + "::" + internal)
                self._merge(out, self.facts(cls, internal, seen))
        return out

    @staticmethod
    def _merge(into, other):
        for k in ("reads", "writes", "emits", "net", "uses", "reaches", "unresolved"):
            into[k] += other[k]
        into["numbers"] |= other["numbers"]

    def _call(self, cls, call, calls, info, file, out, seen):
        meth = call.get("method")
        on = call.get("on") or {}
        args = call.get("args") or []
        where = "%s:%s" % (file, call.get("line"))
        _numbers(args, out["numbers"])
        if on.get("kind") == "function":
            return
        if on.get("kind") == "class" and on.get("type") in ("parent", "self", "static") and meth:
            # parent::process(): what the parent's method does counts here (a port bridge's services hand on so)
            own = self.classes.get(cls) or {}
            target = own.get("extends") if on.get("type") == "parent" else cls
            target = target[0] if isinstance(target, list) and target else target
            if target and target in self.classes and "%s::%s" % (target, meth) not in seen:
                out["reaches"].append(target + "::" + str(meth))
                self._merge(out, self.facts(target, meth, seen))
            return
        t = self.types.of(on)
        s = short(t)
        if on.get("kind") == "this":
            return  # followed as an internal call
        if t and t in self.classes and t != cls and meth:
            # another class of the plugin: what it does there counts here
            out["reaches"].append(t + "::" + str(meth))
            self._merge(out, self.facts(t, meth, seen))
            return
        if s == "SystemConfigService":
            k = _string(args[0], self.consts) if args else None
            if meth in CONFIG_READ:
                out["reads"].append({"what": "config", "key": k, "scoped": len(args) > 1, "at": where})
            elif meth in CONFIG_WRITE:
                out["writes"].append({"what": "config", "key": k, "at": where})
            return
        if s in ("EntityRepository", "SalesChannelRepository", "EntityRepositoryInterface", "SalesChannelRepositoryInterface"):
            ent = self.repository_entity(cls, on.get("name")) if on.get("kind") == "property" else None
            if meth in REPO_READ:
                fields, assocs = _criteria(args[0] if args else None, calls, info.get("new") or [], self.consts)
                out["reads"].append({"what": "entity", "entity": ent, "op": meth, "fields": fields,
                                     "associations": assocs, "storefront": s.startswith("SalesChannel"), "at": where})
            elif meth in REPO_WRITE:
                out["writes"].append({"what": "entity", "entity": ent, "op": meth, "at": where})
            return
        if s == "Connection":
            sql = _string(args[0], self.consts) if args else None
            tables = sorted(set(m.group(1).lower() for m in _SQL_TABLE.finditer(sql or "")))
            if meth in ("insert", "update", "delete") and args:
                tbl = _string(args[0], self.consts)
                tables = [tbl] if tbl else tables
            entry = {"what": "sql", "tables": tables, "statement": (sql or "")[:200], "at": where}
            if meth in SQL_WRITE or (sql and re.match(r"\s*(INSERT|UPDATE|DELETE|REPLACE|CREATE|ALTER|DROP)", sql, re.I)):
                out["writes"].append(entry)
            else:
                out["reads"].append(entry)
            return
        root = _origin_root(on)
        root_type = short(self.types.of(root)) if root else ""
        if root_type == "Cart" or s in ("Cart", "LineItemCollection") and root_type in ("", "Cart"):
            cart = root.get("name") if root else None
            if meth in CART_WRITE and s in ("Cart", "LineItemCollection"):
                w = {"what": "cart", "cart": cart, "op": meth, "at": where}
                if meth == "add" and args:
                    w.update(self._line_item(args[0], calls))
                out["writes"].append(w)
            elif meth and meth.startswith(("get", "filter", "has", "count", "first", "sum")):
                out["reads"].append({"what": "cart", "cart": cart, "part": meth, "at": where})
            return
        if s == "CartDataCollection":
            k = _string(args[0], self.consts) if args else None
            if meth in ("set", "add"):
                out["writes"].append({"what": "cart-data", "key": k, "at": where})
            elif meth in ("get", "has", "fetch"):
                out["reads"].append({"what": "cart-data", "key": k, "at": where})
            return
        if s == "SalesChannelContext" and meth:
            out["reads"].append({"what": "context", "part": meth, "at": where})
            return
        if s in ("EventDispatcherInterface", "EventDispatcher") and meth == "dispatch":
            ev = self.types.of(args[0]) if args else None
            out["emits"].append({"what": "event", "event": ev, "at": where})
            return
        if s == "MessageBusInterface" and meth == "dispatch":
            out["emits"].append({"what": "message", "message": self.types.of(args[0]) if args else None, "at": where})
            return
        if s in ("HttpClientInterface", "Client", "ClientInterface") and meth in ("request", "send", "get", "post", "sendRequest"):
            url = _string(args[1], self.consts) if len(args) > 1 else None
            host = re.match(r"https?://([^/:]+)", url or "")
            out["net"].append({"what": "http", "host": host.group(1) if host else None, "at": where})
            return
        if s.endswith("Calculator") or s.endswith("Builder") or s in ("Criteria",):
            if s != "Criteria":
                out["uses"].append({"service": t, "method": meth, "at": where})
            return
        if s.endswith("Event") and meth and meth.startswith(("set", "add", "remove")):
            out["writes"].append({"what": "event", "event": t, "op": meth, "at": where})
            return
        if root_type in ("Page", "Pagelet", "Response", "Request") or s in ("Page", "Pagelet"):
            if meth and meth.startswith(("set", "add", "remove")):
                out["writes"].append({"what": root_type.lower() or s.lower(), "op": meth, "at": where})
            return
        if t is None and on.get("kind") in ("var", "property", "call") and meth:
            out["unresolved"].append({"call": meth, "on": on.get("name") or on.get("method"), "at": where})

    def _line_item(self, desc, calls):
        """What a line item added to the cart is: its type, its price definition."""
        info = {}
        n = desc.get("from") if desc.get("kind") == "var" else desc
        if isinstance(n, dict) and n.get("kind") == "new" and short(n.get("type")) == "LineItem":
            a = n.get("args") or []
            if len(a) > 1:
                v = _value(a[1])
                info["lineItemType"] = self.consts.get(v["const"]) if isinstance(v, dict) and "const" in v else v
        name = desc.get("name") if desc.get("kind") == "var" else None
        for call in calls:
            on = call.get("on") or {}
            if name and on.get("kind") == "var" and on.get("name") == name and call.get("method") == "setPriceDefinition" and call.get("args"):
                pd = call["args"][0]
                if pd.get("kind") == "new":
                    info["priceDefinition"] = short(pd.get("type"))
            if name and on.get("kind") == "var" and on.get("name") == name and call.get("method") == "setPrice":
                info["setsPrice"] = True
        return info


# Shopware's constants a plugin uses in place of literals.
KNOWN_CONSTS = {
    "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem::PRODUCT_LINE_ITEM_TYPE": "product",
    "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem::CREDIT_LINE_ITEM_TYPE": "credit",
    "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem::DISCOUNT_LINE_ITEM": "discount",
    "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem::CUSTOM_LINE_ITEM_TYPE": "custom",
    "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem::PROMOTION_LINE_ITEM_TYPE": "promotion",
    "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem::CONTAINER_LINE_ITEM": "container",
}


def _constants(analysis):
    out = dict(KNOWN_CONSTS)
    for cls, info in (analysis.get("classes") or {}).items():
        for name, value in (info.get("constants") or {}).items():
            if isinstance(value, (str, int, float)):
                out[cls + "::" + name] = value
    return out


def _services(graph):
    """class -> {"args": [service id or None, ...], "tags": [{name, priority}], "id"} from L1."""
    out = {}
    for n in graph.nodes.values() if isinstance(graph.nodes, dict) else graph.nodes:
        cls = n.config.get("class")
        svc = n.config.get("service") or {}
        di = n.config.get("di") or {}
        if not cls or not (svc or di):
            continue
        args, named = [], {}
        for a in (svc.get("argument") if isinstance(svc.get("argument"), list) else [svc.get("argument")] if svc.get("argument") else []):
            ref = a.get("@id") if isinstance(a, dict) and a.get("@type") == "service" else None
            if isinstance(a, dict) and isinstance(a.get("@key"), str) and a["@key"].startswith("$"):
                named[a["@key"][1:]] = ref         # `<argument key="$repository" .../>`: by the parameter's name
                continue
            args.append(ref)
        if not args and di.get("refs"):
            args = list(di.get("refs"))
        tags = []
        for t in (svc.get("tag") if isinstance(svc.get("tag"), list) else [svc.get("tag")] if svc.get("tag") else []):
            if isinstance(t, dict):
                prio = t.get("@priority")
                tags.append({"name": t.get("@name"), "priority": int(prio) if isinstance(prio, str) and re.match(r"^-?\d+$", prio) else (prio if isinstance(prio, int) else 0),
                             "attrs": {k[1:]: v for k, v in t.items() if k.startswith("@") and k not in ("@name",) and isinstance(v, (str, int, float, bool))}})
            elif isinstance(t, str):
                tags.append({"name": t, "priority": 0})
        for t in di.get("tags") or []:
            tags.append({"name": t if isinstance(t, str) else t.get("name"), "priority": 0 if isinstance(t, str) else int(t.get("priority") or 0)})
        out[cls] = {"id": svc.get("id") or di.get("id") or cls, "args": args, "named": named, "tags": tags, "node": n.id,
                    "decorates": n.config.get("decorates")}
    return out


# Types Shopware and Symfony tag by themselves when a service is autoconfigured (Shopware's
# AutoconfigureCompilerPass, Symfony's FrameworkBundle). Tags of what lives in the plugin alone
# (entity definitions, indexers, scheduled tasks) are left out: they are no place where the shop calls it.
AUTOCONFIGURE = {
    "Shopware\\Core\\Framework\\Routing\\AbstractRouteScope": "shopware.route_scope",
    "Shopware\\Core\\Checkout\\Cart\\CartProcessorInterface": "shopware.cart.processor",
    "Shopware\\Core\\Checkout\\Cart\\CartDataCollectorInterface": "shopware.cart.collector",
    "Shopware\\Core\\Checkout\\Cart\\CartValidatorInterface": "shopware.cart.validator",
    "Shopware\\Core\\Checkout\\Cart\\LineItemFactoryHandler\\LineItemFactoryInterface": "shopware.cart.line_item.factory",
    "Shopware\\Core\\Checkout\\Cart\\LineItem\\Group\\LineItemGroupPackagerInterface": "lineitem.group.packager",
    "Shopware\\Core\\Checkout\\Cart\\LineItem\\Group\\LineItemGroupSorterInterface": "lineitem.group.sorter",
    "Shopware\\Core\\Checkout\\Customer\\Password\\LegacyEncoder\\LegacyEncoderInterface": "shopware.legacy_encoder",
    "Shopware\\Core\\Checkout\\Document\\Renderer\\AbstractDocumentRenderer": "document.renderer",
    "Shopware\\Core\\Checkout\\Payment\\Cart\\PaymentHandler\\AbstractPaymentHandler": "shopware.payment.method",
    "Shopware\\Core\\Checkout\\Promotion\\Cart\\Discount\\Filter\\FilterSorterInterface": "promotion.filter.sorter",
    "Shopware\\Core\\Checkout\\Promotion\\Cart\\Discount\\Filter\\FilterPickerInterface": "promotion.filter.picker",
    "Shopware\\Core\\Framework\\Rule\\Rule": "shopware.rule.definition",
    "Shopware\\Core\\Checkout\\Cart\\TaxProvider\\AbstractTaxProvider": "shopware.tax.provider",
    "Shopware\\Core\\Content\\Cms\\DataResolver\\Element\\CmsElementResolverInterface": "shopware.cms.data_resolver",
    "Shopware\\Core\\Content\\Flow\\Dispatching\\Storer\\FlowStorer": "flow.storer",
    "Shopware\\Core\\Content\\Sitemap\\Provider\\AbstractUrlProvider": "shopware.sitemap_url_provider",
    "Shopware\\Core\\System\\NumberRange\\ValueGenerator\\Pattern\\AbstractValueGenerator": "shopware.value_generator_pattern",
    "Shopware\\Core\\System\\Tax\\TaxRuleType\\TaxRuleTypeFilterInterface": "tax.rule_type_filter",
    "Shopware\\Core\\Content\\Seo\\SeoUrlRoute\\SeoUrlRouteInterface": "shopware.seo_url.route",
    "Shopware\\Core\\Content\\Product\\SalesChannel\\Listing\\Processor\\AbstractListingProcessor": "shopware.listing.processor",
    "Shopware\\Core\\Content\\Product\\SalesChannel\\Listing\\Filter\\AbstractListingFilterHandler": "shopware.listing.filter.handler",
    "Shopware\\Core\\Content\\Flow\\Dispatching\\Action\\FlowAction": "flow.action",
    "Symfony\\Component\\EventDispatcher\\EventSubscriberInterface": "kernel.event_subscriber",
    "Symfony\\Component\\Console\\Command\\Command": "console.command",
    "Twig\\Extension\\ExtensionInterface": "twig.extension",
    "Twig\\Extension\\AbstractExtension": "twig.extension",
}
_PROTOTYPE_XML = re.compile(r"<prototype\b[^>]*\bnamespace=\"([^\"]+)\"")
_PROTOTYPE_PHP = re.compile(r"->load\(\s*['\"]([^'\"]+)['\"]")
_PROTOTYPE_YAML = re.compile(r"^\s+['\"]?([A-Za-z_][\w\\]*\\)['\"]?\s*:\s*\n\s+resource\s*:", re.M)


# line item types of Shopware itself: no app adds one of these as its own
_SHOP_LINE_ITEM_TYPES = {"product", "credit", "custom", "promotion", "discount", "container", "quantity"}


def _own_line_item_types(analysis, consts):
    """The line item types the plugin brings: the TYPE of its own LineItem classes and its constants named
    for a line item type (`LINE_ITEM_TYPE`, `COD_FEE_LINE_ITEM_TYPE`). The shop lets an app add, change and
    remove those (CartInvariants), and no other."""
    out = set()
    for cls, info in (analysis.get("classes") or {}).items():
        if "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem" in _ancestors(cls, analysis):
            value = consts.get(cls + "::TYPE")
            if isinstance(value, str):
                out.add(value)
        for name, value in (info.get("constants") or {}).items():
            if isinstance(value, str) and re.search(r"LINE_?ITEM_?TYPE$", name):
                out.add(value)
        # new LineItem($id, 'its-type', ...): the type written where the line item is made
        for method in (info.get("methods") or {}).values():
            for new in method.get("new") or []:
                args = new.get("args") or []
                if new.get("class") == "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem" and len(args) > 1:
                    value = args[1].get("value") if args[1].get("kind") == "value" else None
                    if isinstance(value, dict) and value.get("const"):
                        value = consts.get(value["const"])
                    if isinstance(value, str):
                        out.add(value)
    return sorted(t for t in out if t and t not in _SHOP_LINE_ITEM_TYPES and re.match(r"^[\w.-]+$", t))


def _parents(cls, analysis):
    """The classes it extends, nearest first (not the interfaces)."""
    classes = analysis.get("classes") or {}
    out, c = [], (classes.get(cls) or {}).get("extends")
    while c and c not in out:
        out.append(c)
        c = (classes.get(c) or {}).get("extends")
    return out


def _ancestors(cls, analysis):
    classes = analysis.get("classes") or {}
    out, todo = [], [cls]
    while todo:
        c = todo.pop(0)
        if c in out:
            continue
        out.append(c)
        info = classes.get(c) or {}
        todo += [t for t in [info.get("extends")] + list(info.get("implements") or []) if t]
    return out[1:]


def _autoconfigured(services, analysis, files):
    """Services that Symfony registers by a prototype (`<prototype namespace="X\\" resource="../../"/>`,
    `$services->load('X\\', '../../')`) and tags by autoconfiguration: by the type they extend or
    implement, and by `#[AutoconfigureTag]`. A service declared by itself gets the tags of its type too
    when the plugin autoconfigures."""
    texts = [b.decode("utf-8", "replace") for p, b in files.items() if "/Resources/config/" in p and p.endswith((".xml", ".php", ".yaml", ".yml"))]
    if not any("autoconfigure" in t for t in texts):
        return services
    prefixes = [m.group(1).replace("\\\\", "\\").rstrip("\\") + "\\" for t in texts for rx in (_PROTOTYPE_XML, _PROTOTYPE_PHP, _PROTOTYPE_YAML) for m in rx.finditer(t)]
    for cls, info in (analysis.get("classes") or {}).items():
        if info.get("kind") != "class" or info.get("abstract"):
            continue
        if cls not in services and not any(cls.startswith(p) for p in prefixes):
            continue
        tags = [(AUTOCONFIGURE[t], {}) for t in _ancestors(cls, analysis) if t in AUTOCONFIGURE]
        for attr in info.get("attributes") or []:
            if str(attr.get("name", "")).split("\\")[-1] == "AutoconfigureTag":
                args = attr.get("args") or {}
                args = dict(enumerate(args)) if isinstance(args, list) else args
                name = args.get("name", args.get("0", args.get(0)))
                extra = args.get("attributes", args.get("1", args.get(1)))
                try:
                    extra = _literal_value(extra, {}) if isinstance(extra, dict) else {}
                except KeyError:
                    extra = {}
                if isinstance(name, str):
                    # the attribute's tag replaces the one of the same name the type would give
                    tags = [t for t in tags if t[0] != name] + [(name, extra if isinstance(extra, dict) else {})]
        if not tags and cls not in services:
            continue
        svc = services.setdefault(cls, {"id": cls, "args": [], "tags": [], "node": None, "decorates": None, "autoconfigured": True})
        have = set(t["name"] for t in svc["tags"])
        for tag, extra in tags:
            if tag not in have:
                attrs = {k: v for k, v in extra.items() if k != "priority"}
                prio = extra.get("priority") if isinstance(extra.get("priority"), int) else 0
                svc["tags"].append({"name": tag, "priority": prio, "attrs": attrs})
                have.add(tag)
    return services


# --- entry points ----------------------------------------------------------------------------------

def _event_timing(event):
    """async: Shopware can deliver it as a webhook after the fact. sync: it happens inside a request
    and only a call at that moment can take part."""
    if not event or event == "?":
        return "sync", "event name unknown"
    if sw.hookable(event):
        return "async", "webhook"
    if event in (sw.symbols().get("events") or {}):
        return "async", "business event"
    if event.endswith(".written") or event.endswith(".deleted"):
        return "async", "entity event without webhook"
    return "sync", "in-request event"


def entry_points(graph, analysis, services):
    eps = []
    nodes = graph.nodes.values() if isinstance(graph.nodes, dict) else graph.nodes
    classes = analysis.get("classes") or {}
    for n in nodes:
        cfg = n.config
        cls = cfg.get("class")
        roles = cfg.get("roles") or []
        if not cls or cls not in classes:
            continue
        svc = services.get(cls) or {}
        # what it inherits counts: a port bridge's services (zx/port.py) are empty subclasses of Zx\\Port\\Bridge\\*
        methods = {}
        for c in reversed([cls] + _parents(cls, analysis)):
            methods.update((classes.get(c) or {}).get("methods") or {})
        implements = [short(i) for i in _ancestors(cls, analysis)]
        if "cart-processor" in roles:
            tags = {t["name"]: t["priority"] for t in svc.get("tags") or []}
            if "process" in methods and ("CartProcessorInterface" in implements or "shopware.cart.processor" in tags):
                eps.append({"kind": "cart.process", "class": cls, "method": "process", "service": svc.get("id", cls),
                            "priority": tags.get("shopware.cart.processor", 0), "timing": "sync",
                            "collector": "collect" in methods and ("CartDataCollectorInterface" in implements or "shopware.cart.collector" in tags),
                            "collectorPriority": tags.get("shopware.cart.collector", 0)})
            elif "collect" in methods:
                eps.append({"kind": "cart.collect", "class": cls, "method": "collect", "service": svc.get("id", cls),
                            "priority": tags.get("shopware.cart.collector", 0), "timing": "sync"})
        if "subscriber" in roles:
            for e in cfg.get("events") or []:
                timing, why = _event_timing(e.get("event"))
                eps.append({"kind": "event", "event": e.get("event"), "class": cls, "method": e.get("method"),
                            "service": svc.get("id", cls), "priority": e.get("priority", 0), "timing": timing, "delivery": why})
        if "controller" in roles:
            for r in cfg.get("routes") or []:
                eps.append({"kind": "route", "route": r.get("name"), "path": r.get("path"), "scope": r.get("scope"),
                            "methods": r.get("methods") or [], "defaults": r.get("defaults") or {},
                            "requirements": r.get("requirements") or {}, "class": cls, "method": r.get("method"),
                            "service": svc.get("id", cls), "timing": "sync"})
        if "decorator" in roles:
            for m, info in methods.items():
                if m != "__construct" and info.get("visibility") == "public" and m != "getDecorated":
                    eps.append({"kind": "decorator", "decorates": svc.get("decorates") or cfg.get("decorates"),
                                "class": cls, "method": m, "service": svc.get("id", cls), "timing": "sync"})
        if "task-handler" in roles or "message-handler" in roles:
            m = "run" if "run" in methods else "__invoke" if "__invoke" in methods else "handle" if "handle" in methods else None
            if m:
                eps.append({"kind": "job", "class": cls, "method": m, "service": svc.get("id", cls), "timing": "async"})
        if "command" in roles and "execute" in methods:
            eps.append({"kind": "command", "class": cls, "method": "execute", "service": svc.get("id", cls), "timing": "async"})
        if "twig-extension" in roles:
            eps.append({"kind": "twig", "class": cls, "method": "getFunctions" if "getFunctions" in methods else "getFilters",
                        "service": svc.get("id", cls), "timing": "sync"})
        if "rule" in roles and "match" in methods:
            eps.append({"kind": "rule", "class": cls, "method": "match", "service": svc.get("id", cls), "timing": "sync"})
        shop_tags = [t for t in svc.get("tags") or [] if _shop_tag(t["name"])]
        stype = _shop_type(cls, analysis)
        if shop_tags and stype and "rule" not in roles and "twig-extension" not in roles:
            for m in _type_methods(cls, analysis):
                eps.append({"kind": "tagged", "class": cls, "method": m, "service": svc.get("id", cls), "timing": "sync",
                            "type": stype, "tags": shop_tags})
    return eps


# Tags through which Shopware's container hands a plugin's service to code of its own that runs in the
# request. Every other tag of a service that implements a type of Shopware is a place where the shop
# calls the plugin (document renderers, flow actions, payment handlers, CMS resolvers, cart validators,
# line item factories, tax providers, sitemap providers, SEO URL routes, ...): a proxy stands there.
HOST_TAGS = {"controller.service_arguments", "kernel.event_subscriber", "kernel.event_listener", "console.command",
             "shopware.scheduled.task", "messenger.message_handler", "kernel.reset", "shopware.entity.definition",
             "shopware.entity.extension", "shopware.cart.processor", "shopware.cart.collector", "twig.extension",
             "shopware.rule.definition", "controller.argument_value_resolver", "routing.loader", "validator.constraint_validator",
             "serializer.normalizer", "serializer.encoder", "shopware.feature"}


def _shop_tag(name):
    name = str(name or "")
    return bool(name) and name not in HOST_TAGS and not name.startswith(("monolog.", "container.", "kernel.", "console.", "messenger.", "doctrine."))


def _shop_type(cls, analysis):
    """The type of Shopware the shop knows the service by: the class it extends or the interface it
    implements, followed up through the plugin's own classes."""
    classes = analysis.get("classes") or {}
    seen = set()
    todo = [cls]
    while todo:
        c = todo.pop(0)
        if c in seen:
            continue
        seen.add(c)
        info = classes.get(c) or {}
        for t in [info.get("extends")] + list(info.get("implements") or []):
            if not t:
                continue
            if str(t).startswith("Shopware\\") and not str(t).endswith(("EventSubscriberInterface", "ResetInterface")):
                return t
            if t in classes:
                todo.append(t)
    return None


def _type_methods(cls, analysis):
    """The public methods of the plugin's class that the shop may call: what it declares, without the
    constructor and magic methods."""
    info = (analysis.get("classes") or {}).get(cls) or {}
    return sorted(m for m, i in (info.get("methods") or {}).items()
                  if i.get("visibility") == "public" and not m.startswith("__"))


def _literal_value(desc, consts):
    """A constant return value as JSON, or KeyError: a literal, ::class, a class constant, a list of those."""
    if isinstance(desc, dict) and desc.get("kind") == "value":
        desc = desc.get("value")
    if desc is None or isinstance(desc, (str, int, float, bool)):
        return desc
    if isinstance(desc, dict):
        if "class" in desc and len(desc) == 1:
            return desc["class"]
        if "const" in desc and desc["const"] in consts:
            return consts[desc["const"]]
        if "array" in desc and "keys" not in desc:
            return [_literal_value(v, consts) for v in desc["array"]]
        if "array" in desc and "keys" in desc:
            return {str(k): _literal_value(v, consts) for k, v in zip(desc["keys"], desc["array"])}
    raise KeyError("not a constant")


def _constant_methods(cls, analysis, consts):
    """Methods without parameters that return the same literal each time (getName, supports, getType,
    requirements): the shop answers them itself, without asking the host."""
    out = {}
    for m, info in (((analysis.get("classes") or {}).get(cls) or {}).get("methods") or {}).items():
        values = info.get("returnValues") or []
        if info.get("visibility") != "public" or info.get("params") or len(values) != 1 or info.get("calls"):
            continue
        try:
            out[m] = _literal_value(values[0], consts)
        except KeyError:
            continue
    return out


def _twig_callables(cls, analysis, findings, handler):
    """What a Twig extension adds: filters, functions and tests, with the method of the extension each
    one calls and its options (is_safe, needs_environment, needs_context, ...)."""
    out = {"filters": [], "functions": [], "tests": []}
    methods = ((analysis.get("classes") or {}).get(cls) or {}).get("methods") or {}
    for getter, key, klass in (("getFilters", "filters", "TwigFilter"), ("getFunctions", "functions", "TwigFunction"), ("getTests", "tests", "TwigTest")):
        for new in (methods.get(getter) or {}).get("new") or []:
            if short(new.get("class")) != klass:
                continue
            args = new.get("args") or []
            name = args[0].get("value") if args and isinstance(args[0], dict) else None
            target = args[1].get("value") if len(args) > 1 and isinstance(args[1], dict) else None
            method = None
            if isinstance(target, dict) and isinstance(target.get("array"), list) and len(target["array"]) == 2 and isinstance(target["array"][1], str):
                method = target["array"][1]
            options = {}
            if len(args) > 2 and isinstance(args[2], dict):
                try:
                    options = _literal_value(args[2], {})
                except KeyError:
                    options = {}
            if not isinstance(name, str) or method is None:
                findings.append({"code": "TWIG_CALLABLE_UNREAD", "handler": handler, "getter": getter,
                                 "detail": "a %s whose name or method is not a literal [$this, 'method']" % klass})
                continue
            out[key].append({"name": name, "method": method, "options": options if isinstance(options, dict) else {}})
    return out


def _own_interfaces(cls, analysis):
    """The plugin's own interfaces the class implements, through its own parents and the interfaces'
    own parents: the shop gets each as an interface of the same name, so that the stand-in is
    `instanceof` what the plugin's class is. Each with its methods' signatures, as the code gives them."""
    classes = analysis.get("classes") or {}
    out, seen, todo = [], set(), [cls]
    while todo:
        c = todo.pop(0)
        if c in seen:
            continue
        seen.add(c)
        info = classes.get(c) or {}
        parents = list(info.get("implements") or [])
        if info.get("extends"):
            parents += info["extends"] if isinstance(info["extends"], list) else [info["extends"]]
        for t in parents:
            if t in classes:
                todo.append(t)
        if c != cls and info.get("kind") == "interface":
            ext = [t for t in parents if t in classes and (classes[t].get("kind") == "interface")]
            methods = {}
            for m, mi in (info.get("methods") or {}).items():
                if mi.get("visibility", "public") == "public":
                    methods[m] = {"params": dict(mi.get("params") or {}), "returns": mi.get("returns"), "static": bool(mi.get("static"))}
            out.append({"name": c, "extends": ext, "methods": methods})
    return out


def _shop_interfaces(cls, analysis):
    """The interfaces of Shopware the class implements, itself or through its own parents (a route
    scope that is ApiContextRouteScopeDependant, ...): the shop asks for them by instanceof."""
    classes = analysis.get("classes") or {}
    out, seen, todo = [], set(), [cls]
    while todo:
        c = todo.pop(0)
        if c in seen or c not in classes:
            continue
        seen.add(c)
        info = classes[c]
        for t in info.get("implements") or []:
            if str(t).startswith("Shopware\\") and not str(t).endswith(("EventSubscriberInterface", "ResetInterface")):
                if t not in out:
                    out.append(t)
            else:
                todo.append(t)
        if info.get("extends"):
            todo.append(info["extends"])
    return out


def _property_defaults(cls, analysis, consts):
    """The literal defaults of the class's properties, its parents' first: a property of Shopware's type
    that the plugin sets by its default (a route scope's allowedPaths, ...) has it in the stand-in too."""
    classes = analysis.get("classes") or {}
    chain, c = [], cls
    while c in classes and c not in chain:
        chain.append(c)
        c = classes[c].get("extends")
    out = {}
    for c in reversed(chain):
        for name, desc in (classes[c].get("defaults") or {}).items():
            try:
                out[name] = _literal_value(desc, consts)
            except KeyError:
                continue
    return out


def _rule_meta(cls, analysis, consts):
    info = (analysis.get("classes") or {}).get(cls) or {}
    name = (info.get("constants") or {}).get("RULE_NAME")
    if not isinstance(name, str):
        name = consts.get(cls + "::RULE_NAME")
    if not isinstance(name, str):
        # a rule that names itself by getName() (Rule::getName returns RULE_NAME; a subclass may say it)
        name = _constant_methods(cls, analysis, consts).get("getName")
    props = {k: v for k, v in (info.get("properties") or {}).items() if not k.startswith("_")}
    return name, props

    return eps


def _dedupe(items):
    seen, out = set(), []
    for i in items:
        k = json.dumps(i, sort_keys=True, default=str)
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out


# The hooks the bus serves, and the hook each synchronous entry point needs.
SERVED_HOOKS = ("cart.process", "cart.collect", "event.sync", "service.decorate", "service.tagged", "rule.match",
                "twig.call", "route.call")


def _hook_of(ep):
    if ep["kind"] == "cart.process":
        return "cart.process"
    if ep["kind"] == "event":
        return "event.sync:" + str(ep.get("event"))
    if ep["kind"] == "decorator":
        return "service.decorate:" + str(ep.get("decorates"))
    return {"tagged": "service.tagged", "rule": "rule.match", "twig": "twig.call", "route": "route.call"}.get(ep["kind"], ep["kind"])


def _config_domains(reads):
    out = set()
    for r in reads:
        if r["what"] == "config" and r.get("key"):
            parts = r["key"].split(".")
            out.add(".".join(parts[:2]) if len(parts) > 2 else r["key"])
    return sorted(out)


def _money(ep, writes):
    """Does the handler decide about money? A cart processor that adds or prices line items, a decorator
    of a service that calculates prices, a handler that writes a price anywhere."""
    for w in writes:
        if w["what"] == "cart" and w.get("op") in ("add", "remove", "setPrice", "addLineItems"):
            return True
        if "price" in json.dumps(w, default=str).lower():
            return True
    if ep["kind"] == "decorator" and "price" in str(ep.get("decorates") or "").lower():
        return True
    return ep["kind"].startswith("payment.")


def _failure(ep, writes):
    """Money is fail-closed: if a hook that changes prices cannot be asked, the order must not go through
    with the wrong total, and a price must not be shown without the plugin's part. Everything else is
    fail-open: the shop goes on as if the plugin were not installed."""
    return "closed" if _money(ep, writes) else "open"


def _decorated_type(cls, analysis):
    """The type of the shop's service that a decorator stands in for: the Shopware class it extends or
    the Shopware interface it implements."""
    info = (analysis.get("classes") or {}).get(cls) or {}
    for t in [info.get("extends")] + list(info.get("implements") or []):
        if t and str(t).startswith("Shopware\\"):
            return t
    return info.get("extends") or ((info.get("implements") or [None])[0])


# Event names that services subscribe to by constant.
EVENT_CONSTS = {
    "Symfony\\Component\\HttpKernel\\KernelEvents::REQUEST": "kernel.request",
    "Symfony\\Component\\HttpKernel\\KernelEvents::CONTROLLER": "kernel.controller",
    "Symfony\\Component\\HttpKernel\\KernelEvents::CONTROLLER_ARGUMENTS": "kernel.controller_arguments",
    "Symfony\\Component\\HttpKernel\\KernelEvents::VIEW": "kernel.view",
    "Symfony\\Component\\HttpKernel\\KernelEvents::RESPONSE": "kernel.response",
    "Symfony\\Component\\HttpKernel\\KernelEvents::FINISH_REQUEST": "kernel.finish_request",
    "Symfony\\Component\\HttpKernel\\KernelEvents::TERMINATE": "kernel.terminate",
    "Symfony\\Component\\HttpKernel\\KernelEvents::EXCEPTION": "kernel.exception",
    "Symfony\\Component\\Console\\ConsoleEvents::COMMAND": "console.command",
    "Symfony\\Component\\Console\\ConsoleEvents::TERMINATE": "console.terminate",
    "Symfony\\Component\\Console\\ConsoleEvents::ERROR": "console.error",
    "Symfony\\Component\\Console\\ConsoleEvents::SIGNAL": "console.signal",
    "Shopware\\Core\\Framework\\Event\\BusinessEventCollectorEvent::NAME": "collect.business-events",
}

# Events of the process a plugin's own code runs in: around its commands, jobs and routes. In the
# host, that process is the host's.
HOST_EVENTS = ("console.", "Symfony\\Component\\Console\\Event\\", "Symfony\\Component\\Messenger\\Event\\")

# Requirements of a listener on every request that do not single out anything.
_GENERIC_PREFIXES = ("", "/", "/api", "/api/", "/api/_action", "/api/_action/", "/store-api", "/store-api/", "/widgets", "/widgets/")


def _event_name(event):
    event = str(event or "")
    if event.startswith("const:"):
        return EVENT_CONSTS.get(event[len("const:"):], event)
    return event


def _own_service(name, analysis):
    """A service id or class of the plugin itself (its own decorators are decorated in the host)."""
    classes = analysis.get("classes") or {}
    if not name:
        return False
    if name in classes:
        return True
    spaces = set(c.split("\\")[0] for c in classes)
    return name.split("\\")[0] in spaces and not name.startswith(("Shopware\\", "Symfony\\"))


def _kernel_placement(ep, analysis, routes, paths):
    """Where a listener on the shop's HTTP kernel runs. Its leading `if (...) return;` says which
    requests it acts on (analyzer: guards). Only the plugin's own routes: in the host, where they are
    served. A route or path of the shop: a bus hook that the shop calls only for those requests. No
    requirement it can read: in the host, around the plugin's own routes."""
    info = ((analysis.get("classes") or {}).get(ep["class"]) or {}).get("methods", {}).get(ep["method"]) or {}
    guards = list(info.get("guards") or [])
    picks = [g for g in guards if g["kind"] in ("route", "path", "pathPrefix")]
    for g in picks:
        v = g.get("value") or ""
        if g["kind"] == "route" and v in routes:
            return "host", "acts only on the plugin's route %s, which the host serves" % v, guards
        if g["kind"] in ("path", "pathPrefix") and v not in _GENERIC_PREFIXES and any(p.startswith(v) for p in paths):
            return "host", "acts only on the plugin's paths %s*, which the host serves" % v, guards
    if picks:
        return "bus", "acts on the shop's requests where %s" % ", ".join("%s %s" % (g["kind"], g.get("value", "")) for g in picks), guards
    # A response listener that reads the response's type (`str_contains($type, 'text/html')`) changes
    # the shop's pages: the shop asks for those responses, the others go out without a call.
    types = [g for g in guards if g["kind"] == "contentType"]
    if types and ep.get("event") == "kernel.response":
        return "bus", "changes the shop's responses of type %s" % ", ".join(g.get("value", "") for g in types), guards
    return "host", "acts on requests it cannot be told apart by: runs around the plugin's own routes in the host", guards


def _inner_first(cls, method, decorated, analysis):
    """The decorator's method begins by calling the same method of its inner service with the
    arguments it got, unchanged: the shop may run its own service before it asks the host, which saves
    the round in which the host would ask for it."""
    info = (analysis.get("classes") or {}).get(cls) or {}
    m = (info.get("methods") or {}).get(method) or {}
    first = m.get("first")
    if not first or first.get("method") != method:
        return False
    if list(first.get("args") or []) != list((m.get("params") or {}).keys()):
        return False
    holder = first.get("holder")
    if holder == "@getDecorated":
        return True
    held = (info.get("properties") or {}).get(holder)
    return bool(held) and (held == decorated or str(held).startswith("Shopware\\"))


# Services of Shopware the host answers itself: through the Admin API with the app's rights, or locally.
# services the host answers itself (Linker::remote() and the replica): the shop never runs them for the app
_HOST_ANSWERS = ("Shopware\\Core\\System\\SystemConfig\\SystemConfigService", "Doctrine\\DBAL\\Connection",
                 "Shopware\\Core\\Framework\\DataAbstractionLayer\\DefinitionInstanceRegistry",
                 "Shopware\\Core\\Checkout\\Cart\\SalesChannel\\CartService",
                 "Shopware\\Core\\System\\StateMachine\\StateMachineRegistry",
                 "Shopware\\Core\\Framework\\DataAbstractionLayer\\Write\\EntityWriter",
                 "Shopware\\Core\\Framework\\DataAbstractionLayer\\Write\\EntityWriterInterface",
                 "Shopware\\Core\\Content\\Mail\\Service\\MailSender",
                 "Shopware\\Core\\Content\\Mail\\Service\\AbstractMailSender",
                 "Shopware\\Core\\Framework\\App\\Payload\\AppPayloadServiceHelper")


_NOT_A_SERVICE = re.compile(r"(Entity|Collection|Struct|Event|Context|Criteria|Definition|Request|Response|Exception)$")


def _shop_services(services, analysis, files=None):
    """The services of the shop the plugin's services are built with: the shop may run them for the
    app (ShopServices), and the app's registration names them, so the merchant sees them. A service
    the plugin autowires names them by the types of its constructor (a prototype registers every class
    of its namespace)."""
    out = set()
    wired = set(cls for cls, svc in services.items() if not svc.get("args"))
    texts = [b.decode("utf-8", "replace") for p, b in (files or {}).items() if "/Resources/config/" in p and p.endswith((".xml", ".php", ".yaml", ".yml"))]
    if any("autowire" in t for t in texts):
        prefixes = [m.group(1).replace("\\\\", "\\").rstrip("\\") + "\\" for t in texts for rx in (_PROTOTYPE_XML, _PROTOTYPE_PHP, _PROTOTYPE_YAML) for m in rx.finditer(t)]
        wired |= set(c for c, i in (analysis.get("classes") or {}).items() if i.get("kind") == "class" and any(c.startswith(p) for p in prefixes)
                     and not _NOT_A_SERVICE.search(c))                  # an event or a struct of the namespace is built with data, not services
    args = [a for svc in services.values() for a in svc.get("args") or []]
    for cls in wired:
        ctor = (((analysis.get("classes") or {}).get(cls) or {}).get("methods") or {}).get("__construct") or {}
        args += [t for t in (ctor.get("params") or {}).values() if isinstance(t, str) and not _NOT_A_SERVICE.search(t)]
    for arg in args:
        if not arg or not isinstance(arg, str):
            continue
        arg = arg.lstrip("@")
        if not arg.startswith("Shopware\\") or arg.endswith(".repository") or arg in _HOST_ANSWERS or _own_service(arg, analysis):
            continue
        if arg.endswith("EntityRepository") or arg.endswith("SalesChannelRepository"):
            continue
        out.add(arg)
    return sorted(out)


def build(graph, files, analysis=None):
    """L1 graph and package files -> the logic graph (a dict, written as <name>.logic.json)."""
    analysis = analysis if analysis is not None else analyze(files)
    consts = _constants(analysis)
    services = _autoconfigured(_services(graph), analysis, files)
    reader = Reader(analysis, services, consts)
    handlers, hooks, unserved, findings, host_local = [], [], [], [], []
    eps = entry_points(graph, analysis, services)
    own_routes = set(e.get("route") for e in eps if e["kind"] == "route" and e.get("route"))
    own_paths = [str(e.get("path")) for e in eps if e["kind"] == "route" and e.get("path")]
    for ep in eps:
        if ep["kind"] == "event":
            ep["event"] = _event_name(ep.get("event"))
        f = reader.facts(ep["class"], ep["method"])
        if ep.get("collector"):
            self_collect = reader.facts(ep["class"], "collect")
            Reader._merge(f, self_collect)
        h = dict(ep)
        h["id"] = "%s:%s::%s" % (ep["kind"], ep["class"], ep["method"])
        h["reads"] = _dedupe(f["reads"])
        h["writes"] = _dedupe(f["writes"])
        h["emits"] = _dedupe(f["emits"])
        h["net"] = _dedupe(f["net"])
        h["uses"] = _dedupe(f["uses"])
        h["reaches"] = sorted(set(f["reaches"]))
        h["unresolved"] = _dedupe(f["unresolved"])
        h["numbers"] = sorted(f["numbers"], key=float)
        handlers.append(h)
        for r in h["reads"]:
            if r["what"] == "entity" and (r.get("entity") is None or str(r.get("entity")).endswith("?")):
                findings.append({"code": "REPOSITORY_ENTITY_GUESSED" if r.get("entity") else "REPOSITORY_ENTITY_UNKNOWN",
                                 "handler": h["id"], "at": r["at"], "entity": r.get("entity")})
        for w in h["writes"]:
            if w["what"] == "sql":
                findings.append({"code": "SQL_WRITE", "handler": h["id"], "at": w["at"], "tables": w["tables"]})
        if h["timing"] != "sync":
            continue
        when = None
        if ep["kind"] == "decorator" and _own_service(ep.get("decorates"), analysis):
            h["placement"] = "host"
            host_local.append({"handler": h["id"], "reason": "decorates %s, a service of the plugin: both run in the host" % ep.get("decorates")})
            continue
        if ep["kind"] == "event":
            event = str(ep.get("event") or "")
            if event.replace("class:", "", 1).startswith(HOST_EVENTS):
                h["placement"] = "host"
                host_local.append({"handler": h["id"], "reason": "%s happens around the plugin's commands and jobs, which run in the host" % event})
                continue
            if event.replace("class:", "", 1) in (analysis.get("classes") or {}):
                # an event class of the plugin's own: the plugin dispatches it, in the host
                h["placement"] = "host"
                host_local.append({"handler": h["id"], "reason": "%s is the plugin's own event, dispatched by its own code in the host" % event.replace("class:", "", 1)})
                continue
            if event.startswith("kernel."):
                where, why, guards = _kernel_placement(ep, analysis, own_routes, own_paths)
                h["guards"] = guards
                if where == "host":
                    h["placement"] = "host"
                    host_local.append({"handler": h["id"], "reason": why})
                    if "cannot be told apart" in why:
                        findings.append({"code": "KERNEL_LISTENER_HOST_ONLY", "handler": h["id"], "event": event,
                                         "detail": "the shop's own requests do not pass through it"})
                    continue
                when = guards
            if event in ("", "?") or event.startswith("const:"):
                unserved.append({"hook": "event.sync:" + event, "handler": h["id"], "reason": "the event's name cannot be read from the code"})
                continue
        h["placement"] = "bus"
        hook = _hook_of(ep)
        kind = hook.split(":")[0]
        if kind in SERVED_HOOKS:
            reg = {
                "hook": kind, "handler": h["id"], "service": ep["service"], "class": ep["class"],
                "priority": ep.get("priority", 0), "failure": _failure(ep, h["writes"]), "money": _money(ep, h["writes"]),
                "budgetMs": 250,
                "reads": {"config": _config_domains(h["reads"]),
                          "entities": sorted(set(str(r.get("entity")) for r in h["reads"] if r["what"] == "entity"))},
                "writes": sorted(set("%s:%s" % (w["what"], w.get("op") or w.get("key") or "") for w in h["writes"])),
            }
            if kind == "cart.process":
                own = set(w.get("key") for w in h["writes"] if w["what"] == "cart-data")
                reg["collect"] = bool(ep.get("collector"))
                reg["types"] = _own_line_item_types(analysis, consts)
                reg["data"] = any(r["what"] == "cart-data" and r.get("key") not in own for r in h["reads"])
            elif kind == "event.sync":
                event = str(ep.get("event") or "")
                reg["event"] = event[len("class:"):] if event.startswith("class:") else event
                if when:
                    reg["when"] = when
                reg["method"] = ep["method"]
                reg["handler"] = h["id"]
            elif kind == "service.decorate":
                same = [x for x in hooks if x["hook"] == kind and x["service"] == ep["service"]]
                if same:
                    same[0]["methods"] = sorted(set(same[0]["methods"] + [ep["method"]]))
                    if _inner_first(ep["class"], ep["method"], same[0]["type"], analysis):
                        same[0]["innerFirst"] = sorted(set(same[0]["innerFirst"] + [ep["method"]]))
                    same[0]["money"] = same[0]["money"] or reg["money"]
                    same[0]["failure"] = "closed" if same[0]["money"] else same[0]["failure"]
                    continue
                reg["decorates"] = ep.get("decorates")
                reg["type"] = _decorated_type(ep["class"], analysis)
                reg["methods"] = [ep["method"]]
                if reg["type"] in _parents(ep["class"], analysis):
                    # it extends the class it decorates: the methods it inherits run Shopware's code with the
                    # plugin's object as $this, and reach its overrides. All of them are called in the host.
                    reg["inherits"] = True
                reg["innerFirst"] = [m for m in [ep["method"]] if _inner_first(ep["class"], m, reg["type"], analysis)]
                reg["handler"] = "decorator:%s" % ep["class"]
            elif kind == "service.tagged":
                same = [x for x in hooks if x["hook"] == kind and x["service"] == ep["service"]]
                if same:
                    same[0]["methods"] = sorted(set(same[0]["methods"] + [ep["method"]]))
                    same[0]["money"] = same[0]["money"] or reg["money"]
                    same[0]["failure"] = "closed" if same[0]["money"] else same[0]["failure"]
                    same[0]["reads"]["config"] = sorted(set(same[0]["reads"]["config"] + reg["reads"]["config"]))
                    same[0]["reads"]["entities"] = sorted(set(same[0]["reads"]["entities"] + reg["reads"]["entities"]))
                    continue
                reg["type"] = ep["type"]
                reg["tags"] = [{"name": t["name"], "attrs": dict(t.get("attrs") or {}, **({"priority": t["priority"]} if t.get("priority") else {}))}
                               for t in ep["tags"]]
                reg["methods"] = [ep["method"]]
                reg["constants"] = _constant_methods(ep["class"], analysis, consts)
                reg["interfaces"] = _own_interfaces(ep["class"], analysis)
                reg["defaults"] = _property_defaults(ep["class"], analysis, consts)
                reg["shopInterfaces"] = [t for t in _shop_interfaces(ep["class"], analysis) if t != reg["type"]]
                reg["handler"] = "tagged:%s" % ep["class"]
            elif kind == "rule.match":
                name, props = _rule_meta(ep["class"], analysis, consts)
                if not name:
                    unserved.append({"hook": kind, "handler": h["id"], "reason": "the rule's RULE_NAME is not a literal"})
                    continue
                reg["name"] = name
                reg["properties"] = props
                reg["interfaces"] = _own_interfaces(ep["class"], analysis)
                reg["failure"] = "open"
            elif kind == "twig.call":
                reg.update(_twig_callables(ep["class"], analysis, findings, h["id"]))
                if not (reg["filters"] or reg["functions"] or reg["tests"]):
                    own = set((((analysis.get("classes") or {}).get(ep["class"]) or {}).get("methods") or {}))
                    compiles = sorted(own & {"getNodeVisitors", "getTokenParsers", "getOperators"})
                    unserved.append({"hook": kind, "handler": h["id"], "reason":
                                     "it changes how Twig compiles templates (%s), which the shop does itself; a node visitor or tag cannot be asked per call" % ", ".join(compiles)
                                     if compiles else "no filter, function or test could be read"})
                    continue
            elif kind == "route.call":
                reg["route"] = ep.get("route")
                reg["path"] = ep.get("path")
                reg["methods"] = list(ep.get("methods") or [])
                reg["scope"] = list(ep.get("scope") or [])
                reg["action"] = ep["method"]
                reg["defaults"] = dict(ep.get("defaults") or {})
                reg["requirements"] = dict(ep.get("requirements") or {})
                reg["budgetMs"] = 10000
            hooks.append(reg)
        else:
            entry = {"hook": hook, "handler": h["id"], "reason": "the bus has no %s hook yet" % kind}
            scope = ep.get("scope") or []
            if ep["kind"] == "route" and "storefront" in scope:
                entry["servedBy"] = "context gateway of the PHP host (zx host)"
            elif ep["kind"] == "route" and "api" in scope:
                entry["servedBy"] = "Admin API of the PHP host (zx host)"
            unserved.append(entry)
    name = graph.meta.get("name") if hasattr(graph, "meta") else None
    return {
        "zx": LOGIC_VERSION, "name": name, "shopware": sw.current(),
        "parser": analysis.get("parser"), "parseErrors": analysis.get("errors") or [],
        "classes": len(analysis.get("classes") or {}),
        "handlers": handlers, "hooks": hooks, "unserved": unserved, "findings": findings, "host": host_local,
        "services": _shop_services(services, analysis, files),
    }


def summary(logic):
    counts = {}
    for h in logic["handlers"]:
        counts[h["timing"]] = counts.get(h["timing"], 0) + 1
    return {"handlers": len(logic["handlers"]), "sync": counts.get("sync", 0), "async": counts.get("async", 0),
            "hooks": len(logic["hooks"]), "unserved": sum(1 for u in logic["unserved"] if not u.get("servedBy")), "findings": len(logic["findings"])}


# --- trace -----------------------------------------------------------------------------------------

def _trace_key(fact):
    w = fact.get("what")
    if w == "config":
        return "config:" + str(fact.get("key"))
    if w == "entity":
        return "entity:%s:%s" % (str(fact.get("entity") or "").rstrip("?"), "read" if fact.get("op") in REPO_READ or fact.get("op") == "read" else "write")
    if w == "cart":
        return "cart:" + ("write" if fact.get("op") in CART_WRITE else "read")
    if w == "sql":
        return "sql:" + ",".join(fact.get("tables") or [])
    return "%s:%s" % (w, fact.get("op") or fact.get("key") or fact.get("part") or "")


def merge_trace(logic, records):
    """Compare the static facts with what a running shop recorded (ZxTrace, one JSON object per line).

    Each record: {"frame": "Class::method", "kind", "reads": [...], "writes": [...], "ms"}. A fact seen at
    runtime and not found in the code is UNSEEN_STATICALLY: the analysis missed it, and the bus must not
    rely on the static read set for that handler. A static fact never observed is NOT_EXERCISED: the
    scenarios did not reach it. -> logic with "evidence" per handler and the findings appended."""
    by_frame = {}
    for r in records:
        by_frame.setdefault(r.get("frame"), []).append(r)
    for h in logic["handlers"]:
        frame = h["class"] + "::" + h["method"]
        recs = by_frame.get(frame, [])
        if h.get("collector"):
            recs = recs + by_frame.get(h["class"] + "::collect", [])
        static = set(_trace_key(f) for f in h["reads"] + h["writes"] if f["what"] in ("config", "entity", "sql"))
        seen = set()
        for r in recs:
            for f in (r.get("reads") or []) + (r.get("writes") or []):
                seen.add(_trace_key(f))
        durations = sorted(r.get("ms", 0) for r in recs)
        h["evidence"] = {
            "calls": len(recs),
            "observed": sorted(seen),
            "unseenStatically": sorted(k for k in seen - static if k.split(":")[0] in ("config", "entity", "sql")),
            "notExercised": sorted(static - seen) if recs else sorted(static),
            "p50ms": durations[len(durations) // 2] if durations else None,
            "maxMs": durations[-1] if durations else None,
        }
        for k in h["evidence"]["unseenStatically"]:
            logic["findings"].append({"code": "UNSEEN_STATICALLY", "handler": h["id"], "fact": k})
    return logic
