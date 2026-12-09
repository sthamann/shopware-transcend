"""A structural scanner for PHP source.

Not a PHP parser: it tokenises correctly (strings, heredocs, comments,
attributes) and then reads the parts of a file that say what a class *is*:
namespace, imports, class header, methods, attributes, literal values.
Whatever it cannot read stays unknown; it never guesses a value.
"""
from __future__ import annotations

import re

_ID = re.compile(r"[A-Za-z_\\\u0080-￿][A-Za-z0-9_\\\u0080-￿]*")
_NUM = re.compile(r"0[xX][0-9a-fA-F_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?")
_OPS3 = ("?->", "...", "<=>", "===", "!==", "**=", "??=", "<<=", ">>=")
_OPS2 = ("=>", "::", "->", "==", "!=", "<=", ">=", "&&", "||", "??", "++", "--",
         "+=", "-=", ".=", "*=", "/=", "|=", "&=", "<<", ">>")
_OPEN = {"(": ")", "[": "]", "{": "}", "#[": "]"}


def tokenize(src):
    """-> list of (type, value); type in doc, str, id, var, num, op."""
    toks, i, n, php = [], 0, len(src), False
    while i < n:
        if not php:
            a, b = src.find("<?php", i), src.find("<?=", i)
            cands = [(a, 5), (b, 3)]
            cands = [c for c in cands if c[0] != -1]
            if not cands:
                break
            pos, size = min(cands)
            i, php = pos + size, True
            continue
        c = src[i]
        if c.isspace():
            i += 1
        elif src.startswith("?>", i):
            php, i = False, i + 2
        elif src.startswith("#[", i):
            toks.append(("op", "#["))
            i += 2
        elif c == "#" or src.startswith("//", i):
            nl, close = src.find("\n", i), src.find("?>", i)
            ends = [e for e in (nl, close) if e != -1]
            i = min(ends) if ends else n
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j == -1 else j + 2
            if src.startswith("/**", i):
                toks.append(("doc", src[i:j]))
            i = j
        elif c == "'":
            j, buf = i + 1, []
            while j < n and src[j] != "'":
                if src[j] == "\\" and j + 1 < n and src[j + 1] in "\\'":
                    j += 1
                buf.append(src[j])
                j += 1
            toks.append(("str", "".join(buf)))
            i = j + 1
        elif c == '"':
            j, buf = i + 1, []
            while j < n and src[j] != '"':
                if src[j] == "\\" and j + 1 < n:
                    nxt = src[j + 1]
                    buf.append({"n": "\n", "t": "\t", "r": "\r"}.get(nxt, nxt if nxt in '"\\$' else "\\" + nxt))
                    j += 2
                    continue
                buf.append(src[j])
                j += 1
            toks.append(("str", "".join(buf)))
            i = j + 1
        elif src.startswith("<<<", i):
            m = re.compile(r"<<<[ \t]*(['\"]?)([A-Za-z_]\w*)\1[ \t]*\r?\n").match(src, i)
            if not m:
                toks.append(("op", "<<"))
                i += 2
                continue
            end = re.compile(r"^[ \t]*" + re.escape(m.group(2)) + r"\b", re.M).search(src, m.end())
            stop = end.start() if end else n
            toks.append(("str", src[m.end():stop]))
            i = end.end() if end else n
        elif c == "$" and i + 1 < n and (src[i + 1].isalpha() or src[i + 1] == "_"):
            m = _ID.match(src, i + 1)
            toks.append(("var", "$" + m.group(0)))
            i = m.end()
        else:
            m = _ID.match(src, i)
            if m:
                toks.append(("id", m.group(0)))
                i = m.end()
                continue
            m = _NUM.match(src, i)
            if m:
                toks.append(("num", m.group(0)))
                i = m.end()
                continue
            for size, table in ((3, _OPS3), (2, _OPS2)):
                if src[i:i + size] in table:
                    toks.append(("op", src[i:i + size]))
                    i += size
                    break
            else:
                toks.append(("op", c))
                i += 1
    return toks


def _is(tok, typ, val=None):
    return tok[0] == typ and (val is None or tok[1] == val)


def match(toks, i):
    """Index of the bracket closing the one at i (or len(toks))."""
    depth, n = 0, len(toks)
    while i < n:
        t, v = toks[i]
        if t == "op":
            if v in _OPEN:
                depth += 1
            elif v in (")", "]", "}"):
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    return n


# -- literal values ---------------------------------------------------------
class Arr(list):
    """A PHP array literal: list of (key or None, value)."""

    def values(self):
        return [v for _, v in self]

    def get(self, key, default=None):
        for k, v in self:
            if k == key:
                return v
        return default

    def positional(self):
        return [v for k, v in self if k is None]


def const_name(v):
    return v.get("$const") if isinstance(v, dict) else None


def parse_array(toks, i, close, named=False):
    """Parse items up to `close`; i is the first token inside. -> (Arr, index after close)."""
    items, n = Arr(), len(toks)
    while i < n:
        if _is(toks[i], "op", close):
            return items, i + 1
        if _is(toks[i], "op", ","):
            i += 1
            continue
        if _is(toks[i], "op", "..."):
            i += 1
        start, key = i, None
        if named and toks[i][0] == "id" and i + 1 < n and _is(toks[i + 1], "op", ":"):
            key, i = toks[i][1], i + 2
        val, i = parse_value(toks, i, close)
        if i < n and _is(toks[i], "op", "=>"):
            key, (val, i) = val, parse_value(toks, i + 1, close)
        items.append((key, val))
        if i == start:
            i += 1
    return items, n


def parse_value(toks, i, close=None):
    """-> (value, next index). Values: str, int, float, bool, None, Arr,
    {"$const": "A::B"}, {"$new": "Class", "args": Arr}, {"$concat": [parts]}, {"$expr": "..."}."""
    n, start = len(toks), i
    if i >= n:
        return None, i
    t, v = toks[i]
    val, simple = None, True
    if t == "str":
        val, i = v, i + 1
    elif t == "num":
        raw = v.replace("_", "")
        try:
            val = int(raw, 0) if not re.search(r"[.eE]", raw) or raw[:2].lower() == "0x" else float(raw)
        except ValueError:
            val = raw
        i += 1
    elif t == "op" and v == "-" and i + 1 < n and toks[i + 1][0] == "num":
        inner, i = parse_value(toks, i + 1, close)
        val = -inner if isinstance(inner, (int, float)) else inner
    elif t == "op" and v == "[":
        val, i = parse_array(toks, i + 1, "]")
    elif t == "id" and v.lower() == "array" and i + 1 < n and _is(toks[i + 1], "op", "("):
        val, i = parse_array(toks, i + 2, ")")
    elif t == "id" and v.lower() == "new" and i + 1 < n and toks[i + 1][0] == "id":
        name, i, args = toks[i + 1][1], i + 2, Arr()
        if i < n and _is(toks[i], "op", "("):
            args, i = parse_array(toks, i + 1, ")", named=True)
        val = {"$new": name, "args": args}
    elif t == "id":
        low = v.lower()
        i += 1
        if i + 1 < n and _is(toks[i], "op", "::") and toks[i + 1][0] == "id":
            val, i = {"$const": v + "::" + toks[i + 1][1]}, i + 2
        elif low in ("true", "false"):
            val = low == "true"
        elif low == "null":
            val = None
        else:
            val = {"$const": v}
    else:
        simple = False
    stops = (",", ";", "=>", ")", "]", "}")
    if simple and (i >= n or (toks[i][0] == "op" and toks[i][1] in stops)):
        return val, i
    # A concatenation of literals and constants (`Definition::ENTITY_NAME . '.written'`): its parts.
    if simple and i < n and _is(toks[i], "op", ".") and (isinstance(val, str) or (isinstance(val, dict) and "$const" in val)):
        parts, j = [val], i
        while j < n and _is(toks[j], "op", "."):
            part, j = parse_value(toks, j + 1, close)
            if isinstance(part, dict) and "$concat" in part:
                parts += part["$concat"]
                continue
            if not (isinstance(part, (str, int)) or (isinstance(part, dict) and "$const" in part)):
                parts = None
                break
            parts.append(part)
        if parts is not None and (j >= n or (toks[j][0] == "op" and toks[j][1] in stops)):
            return {"$concat": parts}, j
    # Not a plain literal: keep the source text, skip to the end of the expression.
    depth = 0
    while i < n:
        tt, tv = toks[i]
        if tt == "op":
            if tv in _OPEN:
                depth += 1
            elif tv in (")", "]", "}"):
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and tv in (",", ";", "=>"):
                break
        i += 1
    return {"$expr": " ".join(tv for _, tv in toks[start:i]), "head": val}, i


# -- structure --------------------------------------------------------------
class Method(object):
    def __init__(self, name):
        self.name = name
        self.attrs = []     # [(name, Arr)]
        self.doc = ""
        self.params = []    # [(type or "", "$name")]
        self.body = []
        self.modifiers = []


class PhpClass(object):
    def __init__(self, name, kind):
        self.name = name
        self.kind = kind    # class | interface | trait | enum
        self.fqcn = name
        self.extends = []
        self.implements = []
        self.attrs = []
        self.doc = ""
        self.methods = {}
        self.consts = {}
        self.const_tokens = {}   # name -> the tokens of its value, for values that are an expression
        self.props = {}     # name -> {"attrs": [(name, Arr)], "nullable": bool}: the properties declared in the body
        self.abstract = False


class PhpFile(object):
    def __init__(self):
        self.namespace = ""
        self.uses = {}
        self.classes = []
        self.tokens = []

    def resolve(self, name):
        if not name:
            return name
        if name[0] == "\\":
            return name[1:]
        if name.lower() in ("self", "static", "parent"):
            return name
        head, _, rest = name.partition("\\")
        if head in self.uses:
            return self.uses[head] + ("\\" + rest if rest else "")
        return (self.namespace + "\\" if self.namespace else "") + name


def _parse_attrs(toks):
    """Tokens inside #[ ... ] -> [(name, Arr)]."""
    out, i, n = [], 0, len(toks)
    while i < n:
        if toks[i][0] == "id":
            name, args, i = toks[i][1], Arr(), i + 1
            if i < n and _is(toks[i], "op", "("):
                args, i = parse_array(toks, i + 1, ")", named=True)
            out.append((name, args))
        else:
            i += 1
    return out


_MODIFIERS = ("public", "protected", "private", "static", "abstract", "final", "readonly")


def scan(src):
    f = PhpFile()
    toks = f.tokens = tokenize(src)
    n, i = len(toks), 0
    attrs, doc, abstract = [], "", False
    while i < n:
        t, v = toks[i]
        if t == "doc":
            doc = v
        elif t == "op" and v == "#[":
            j = match(toks, i)
            attrs += _parse_attrs(toks[i + 1:j])
            i = j
        elif t == "op" and v in (";", "}"):
            attrs, doc, abstract = [], "", False
        elif t == "id":
            low = v.lower()
            nxt = toks[i + 1] if i + 1 < n else ("", "")
            prev = toks[i - 1] if i else ("", "")
            if low == "namespace" and nxt[0] == "id":
                f.namespace = nxt[1].strip("\\")
                i += 1
            elif low == "use" and nxt[0] == "id" and not _is(prev, "op", ")"):
                i = _parse_use(f, toks, i + 1)
                continue
            elif low == "abstract":
                abstract = True
            elif (low in ("class", "interface", "trait", "enum") and nxt[0] == "id"
                  and not _is(prev, "op", "::") and not _is(prev, "op", "->")
                  and not (prev[0] == "id" and prev[1].lower() == "new")):
                cls, i = _parse_class(f, toks, i)
                cls.attrs, cls.doc, cls.abstract = attrs, doc, abstract
                f.classes.append(cls)
                attrs, doc, abstract = [], "", False
                continue
        i += 1
    return f


def _parse_use(f, toks, i):
    n = len(toks)
    if toks[i][1].lower() in ("function", "const"):
        while i < n and not _is(toks[i], "op", ";"):
            i += 1
        return i + 1
    while i < n and not _is(toks[i], "op", ";"):
        if toks[i][0] != "id":
            i += 1
            continue
        name = toks[i][1].lstrip("\\")
        i += 1
        if i < n and _is(toks[i], "op", "{"):            # use A\B\{C, D as E};
            end = match(toks, i)
            j = i + 1
            while j < end:
                if toks[j][0] == "id" and toks[j][1].lower() not in ("function", "const"):
                    member, alias = toks[j][1], None
                    if j + 2 < end and toks[j + 1][1].lower() == "as":
                        alias, j = toks[j + 2][1], j + 2
                    f.uses[alias or member.split("\\")[-1]] = name + member
                j += 1
            i = end + 1
            continue
        alias = None
        if i + 1 < n and toks[i][0] == "id" and toks[i][1].lower() == "as":
            alias, i = toks[i + 1][1], i + 2
        f.uses[alias or name.split("\\")[-1]] = name
    return i + 1


def _parse_class(f, toks, i):
    n = len(toks)
    cls = PhpClass(toks[i + 1][1], toks[i][1].lower())
    cls.fqcn = (f.namespace + "\\" if f.namespace else "") + cls.name
    j, target = i + 2, None
    while j < n and not _is(toks[j], "op", "{"):
        t, v = toks[j]
        if t == "id" and v.lower() == "extends":
            target = cls.extends
        elif t == "id" and v.lower() == "implements":
            target = cls.implements
        elif t == "id" and target is not None:
            target.append(f.resolve(v))
        elif t == "op" and v == ";":
            return cls, j + 1
        j += 1
    end = match(toks, j)
    k, attrs, doc, mods, typed = j + 1, [], "", [], []
    while k < end:
        t, v = toks[k]
        low = v.lower() if t == "id" else ""
        if t == "var" and (mods or attrs):
            # a property: `public ?Foo $name = null;`. Its type is what stands between the modifiers and the name.
            cls.props[v[1:]] = {"attrs": attrs, "nullable": "?" in typed or "null" in typed}
            while k < end and not _is(toks[k], "op", ";"):
                k = match(toks, k) if toks[k][0] == "op" and toks[k][1] in _OPEN else k
                k += 1
            attrs, doc, mods, typed = [], "", [], []
            k += 1
            continue
        if t in ("id", "op") and mods and low not in _MODIFIERS and v != "#[":
            typed.append(low or v)
        if t == "doc":
            doc = v
        elif t == "op" and v == "#[":
            close = match(toks, k)
            attrs += _parse_attrs(toks[k + 1:close])
            k = close
        elif low in _MODIFIERS:
            mods.append(low)
        elif low == "const":
            eq = k
            while eq < end and not _is(toks[eq], "op", "=") and not _is(toks[eq], "op", ";"):
                eq += 1
            if eq < end and _is(toks[eq], "op", "=") and toks[eq - 1][0] == "id":
                cls.consts[toks[eq - 1][1]], k = parse_value(toks, eq + 1)
                cls.const_tokens[toks[eq - 1][1]] = toks[eq + 1:k]
            else:
                k = eq + 1      # always move on, also when the declaration is unreadable
            attrs, doc, mods, typed = [], "", [], []
            continue
        elif low == "function":
            k += 1
            if k < end and _is(toks[k], "op", "&"):
                k += 1
            if k < end and toks[k][0] == "id":
                m = Method(toks[k][1])
                m.attrs, m.doc, m.modifiers = attrs, doc, mods
                k += 1
                if k < end and _is(toks[k], "op", "("):
                    close = match(toks, k)
                    m.params = _parse_params(f, toks[k + 1:close])
                    k = close + 1
                while k < end and not _is(toks[k], "op", "{") and not _is(toks[k], "op", ";"):
                    k += 1
                if k < end and _is(toks[k], "op", "{"):
                    close = match(toks, k)
                    m.body = toks[k + 1:close]
                    k = close
                cls.methods[m.name] = m
            attrs, doc, mods, typed = [], "", [], []
        elif t == "op" and v == "{":
            k = match(toks, k)
        elif t == "op" and v == ";":
            attrs, doc, mods, typed = [], "", [], []
        k += 1
    return cls, end + 1


def _parse_params(f, toks):
    params, depth, typ = [], 0, ""
    for t, v in toks:
        if t == "op" and v in _OPEN:
            depth += 1
        elif t == "op" and v in (")", "]", "}"):
            depth -= 1
        elif depth == 0 and t == "id" and v.lower() not in _MODIFIERS and v.lower() != "null":
            typ = f.resolve(v) if v[:1].isupper() or "\\" in v else v
        elif depth == 0 and t == "var":
            params.append((typ, v))
            typ = ""
        elif depth == 0 and t == "op" and v == ",":
            typ = ""
    return params


def returned_value(method):
    """The value of the first top-level `return` in a method body."""
    toks, depth = method.body, 0
    for i, (t, v) in enumerate(toks):
        if t == "op" and v in _OPEN:
            depth += 1
        elif t == "op" and v in (")", "]", "}"):
            depth -= 1
        elif depth == 0 and t == "id" and v.lower() == "return":
            return parse_value(toks, i + 1)[0]
    return None


# -- behaviour hints ---------------------------------------------------------
CALL_EFFECTS = {
    "exec": "process:exec", "shell_exec": "process:exec", "system": "process:exec",
    "passthru": "process:exec", "proc_open": "process:exec", "popen": "process:exec",
    "pcntl_exec": "process:exec", "eval": "code:eval", "unserialize": "code:unserialize",
    "curl_init": "net:out:*", "curl_exec": "net:out:*", "fsockopen": "net:out:*",
    "file_put_contents": "fs:write", "fwrite": "fs:write", "unlink": "fs:write", "mkdir": "fs:write",
    "rmdir": "fs:write", "rename": "fs:write", "copy": "fs:write", "move_uploaded_file": "fs:write",
    "chmod": "fs:write", "file_get_contents": "fs:read", "fopen": "fs:read", "readfile": "fs:read",
    "mail": "mail:send",
}
CLASS_EFFECTS = {
    "Doctrine\\DBAL\\Connection": "sql:raw",
    "Symfony\\Contracts\\HttpClient\\HttpClientInterface": "net:out:*",
    "GuzzleHttp\\Client": "net:out:*", "GuzzleHttp\\ClientInterface": "net:out:*",
    "Psr\\Http\\Client\\ClientInterface": "net:out:*",
    "Shopware\\Core\\System\\SystemConfig\\SystemConfigService": "config:read",
    "Shopware\\Core\\Content\\Mail\\Service\\AbstractMailService": "mail:send",
    "Shopware\\Core\\Content\\Mail\\Service\\MailService": "mail:send",
    "Symfony\\Component\\Mailer\\MailerInterface": "mail:send",
    "League\\Flysystem\\FilesystemOperator": "fs:write",
    "League\\Flysystem\\FilesystemInterface": "fs:write",
    "Symfony\\Component\\Filesystem\\Filesystem": "fs:write",
    "Symfony\\Component\\DependencyInjection\\ContainerInterface": "di:dynamic",
    "Psr\\Container\\ContainerInterface": "di:dynamic",
    "Symfony\\Component\\Process\\Process": "process:exec",
    "Symfony\\Component\\Messenger\\MessageBusInterface": "queue:dispatch",
    "Symfony\\Contracts\\EventDispatcher\\EventDispatcherInterface": "event:dispatch",
    "Symfony\\Component\\EventDispatcher\\EventDispatcherInterface": "event:dispatch",
    "Psr\\EventDispatcher\\EventDispatcherInterface": "event:dispatch",
    "Shopware\\Core\\Checkout\\Cart\\SalesChannel\\CartService": "checkout:cart",
}
_HOST = re.compile(r"https?://([A-Za-z0-9][A-Za-z0-9.-]*\.[A-Za-z]{2,})")
_SQL = re.compile(r"\b(CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?|ALTER\s+TABLE|DROP\s+TABLE(?:\s+IF\s+EXISTS)?)"
                  r"\s+`?([A-Za-z0-9_]+)`?", re.I)


def scan_effects(f):
    """-> (effects, called method names, sql tables). Over-approximates on purpose."""
    effects, methods, tables, hosts = [], set(), [], []
    toks = f.tokens
    for i, (t, v) in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else ("", "")
        prev = toks[i - 1] if i else ("", "")
        if t == "id":
            if _is(nxt, "op", "(") and prev[0] == "op" and prev[1] in ("->", "?->", "::"):
                methods.add(v)
            elif (_is(nxt, "op", "(") and v.lower().lstrip("\\") in CALL_EFFECTS
                  and not (prev[0] == "id" and prev[1].lower() in ("function", "new"))):
                effects.append(CALL_EFFECTS[v.lower().lstrip("\\")])
            elif "\\" in v and v.lstrip("\\") in CLASS_EFFECTS:
                effects.append(CLASS_EFFECTS[v.lstrip("\\")])
        elif t == "var" and v in ("$_GET", "$_POST", "$_REQUEST", "$_COOKIE", "$_SERVER", "$_FILES", "$_SESSION"):
            effects.append("http:globals")
        elif t == "op" and v == "`":
            effects.append("process:exec")
        elif t == "str":
            hosts += _HOST.findall(v)
            for m in _SQL.finditer(v):
                tables.append((m.group(1).split()[0].lower(), m.group(2)))
    for fq in f.uses.values():
        if fq in CLASS_EFFECTS:
            effects.append(CLASS_EFFECTS[fq])
    if "config:read" in effects and "set" in methods:
        effects.append("config:write")
    for i, (t, v) in enumerate(toks[:-3]):
        if t == "var" and v == "$this" and toks[i + 2][1] == "container" and toks[i + 4:i + 5] == [("id", "get")]:
            effects.append("di:dynamic")
    if "net:out:*" in effects:
        effects += ["net:out:" + h for h in hosts if not h.endswith(("w3.org", "symfony.com"))]
    seen, out = set(), []
    for e in effects:
        if e not in seen:
            seen.add(e)
            out.append(e)
    return out, methods, tables


_DOC_ROUTE = re.compile(r"@Route\(\s*\"([^\"]*)\"(.*?)\)\s*(?:\n|\*)", re.S)


def _http_method(v):
    """'GET' or Request::METHOD_GET -> 'GET'"""
    if isinstance(v, str):
        return v
    name = const_name(v) or ""
    return name.rsplit("METHOD_", 1)[1] if "METHOD_" in name else None


# Route defaults written with Shopware's constants: PlatformRequest::ATTRIBUTE_ROUTE_SCOPE => [StorefrontRouteScope::ID]
_ROUTE_ATTRIBUTE = {
    "ATTRIBUTE_ACL": "_acl", "ATTRIBUTE_CAPTCHA": "_captcha", "ATTRIBUTE_ROUTE_SCOPE": "_routeScope", "ATTRIBUTE_ENTITY": "_entity",
    "ATTRIBUTE_NO_STORE": "_noStore", "ATTRIBUTE_HTTP_CACHE": "_httpCache", "ATTRIBUTE_CONTEXT_TOKEN_REQUIRED": "_contextTokenRequired",
    "ATTRIBUTE_LOGIN_REQUIRED": "_loginRequired", "ATTRIBUTE_LOGIN_REQUIRED_ALLOW_GUEST": "_loginRequiredAllowGuest",
    "ATTRIBUTE_IS_ALLOWED_IN_MAINTENANCE": "allow_maintenance", "ATTRIBUTE_CLEAR_SITE_DATA": "_clearSiteData",
    "ATTRIBUTE_ALLOW_ORDER_RESTORATION": "_allowOrderRestoration",
}
_ROUTE_SCOPE = {"StorefrontRouteScope::ID": "storefront", "ApiRouteScope::ID": "api", "StoreApiRouteScope::ID": "store-api",
                "AdministrationRouteScope::ID": "administration"}


def _route_defaults(defaults):
    """The `defaults` of a route with Shopware's constants replaced by what they stand for."""
    if not isinstance(defaults, Arr):
        return defaults
    out = Arr()
    for k, v in defaults:
        name = (const_name(k) or "").rsplit("\\", 1)[-1]
        if name.startswith("PlatformRequest::") and name[17:] in _ROUTE_ATTRIBUTE:
            k = _ROUTE_ATTRIBUTE[name[17:]]
        if k == "_routeScope" and isinstance(v, Arr):
            scopes = Arr()
            for kk, vv in v:
                scopes.append((kk, _ROUTE_SCOPE.get((const_name(vv) or "").rsplit("\\", 1)[-1], vv)))
            v = scopes
        out.append((k, v))
    return out


def routes_of(cls):
    """Routes declared by attributes or docblock annotations."""
    def from_attr(args):
        pos = args.positional()
        path = args.get("path", pos[0] if pos else None)
        defaults = _route_defaults(args.get("defaults"))
        scope = defaults.get("_routeScope") if isinstance(defaults, Arr) else None
        methods = args.get("methods")
        out = {"path": path if isinstance(path, str) else None,
               "name": args.get("name") if isinstance(args.get("name"), str) else None,
               "methods": [m for m in map(_http_method, methods.values()) if m] if isinstance(methods, Arr) else [],
               "scope": [s for s in scope.values() if isinstance(s, str)] if isinstance(scope, Arr) else []}
        # what Shopware reads from a route's defaults (_httpCache, XmlHttpRequest, _loginRequired,
        # csrf_protected, ...) and its requirements: a route served by the shop needs them as declared
        def plain(v):
            if isinstance(v, (str, int, float, bool)):
                return v
            if isinstance(v, Arr) and all(k is None and isinstance(x, (str, int, float, bool)) for k, x in v):
                return v.values()          # _acl: ["order:read"], _loginRequiredAllowGuest, ...
            return None
        kept = {k: plain(v) for k, v in (defaults if isinstance(defaults, Arr) else []) if isinstance(k, str) and k != "_routeScope"
                and plain(v) is not None}
        requirements = args.get("requirements")
        needs = {k: v for k, v in (requirements if isinstance(requirements, Arr) else []) if isinstance(k, str) and isinstance(v, str)}
        if kept:
            out["defaults"] = kept
        if needs:
            out["requirements"] = needs
        return out

    def from_doc(doc):
        out = []
        for m in _DOC_ROUTE.finditer(doc or ""):
            rest = m.group(2)
            name = re.search(r"name\s*=\s*\"([^\"]+)\"", rest)
            methods = re.search(r"methods\s*=\s*\{([^}]*)\}", rest)
            scope = re.search(r"_routeScope\"?\s*=\s*\{([^}]*)\}", rest)
            out.append({"path": m.group(1), "name": name.group(1) if name else None,
                        "methods": re.findall(r"\"(\w+)\"", methods.group(1)) if methods else [],
                        "scope": re.findall(r"\"([\w-]+)\"", scope.group(1)) if scope else []})
        return out

    base = [from_attr(a) for name, a in cls.attrs if name.split("\\")[-1] == "Route"] + from_doc(cls.doc)
    scope_doc = re.search(r"@RouteScope\(scopes=\{([^}]*)\}", cls.doc or "")
    prefix = next((b["path"] for b in base if b["path"]), "") or ""
    scope = next((b["scope"] for b in base if b["scope"]), [])
    # Symfony gives a method's route the defaults and requirements of the class's route, the method's own winning
    shared = {}
    for b in base:
        for key in ("defaults", "requirements"):
            for k, v in (b.get(key) or {}).items():
                shared.setdefault(key, {}).setdefault(k, v)
    if scope_doc:
        scope = re.findall(r"\"([\w-]+)\"", scope_doc.group(1))
    out = []
    for m in cls.methods.values():
        found = [from_attr(a) for name, a in m.attrs if name.split("\\")[-1] == "Route"] + from_doc(m.doc)
        for r in found:
            if r["path"] is None:
                continue
            r["path"] = prefix.rstrip("/") + r["path"] if prefix else r["path"]
            r["scope"] = r["scope"] or scope
            for key, values in shared.items():
                merged = dict(values, **(r.get(key) or {}))
                if merged:
                    r[key] = merged
            r["method"] = m.name
            out.append(r)
    return out


def fields_of(method):
    """`new XyzField(...)` calls in defineFields(), with their flags. `new CustomFields()` is one of them:
    the only field class of Shopware whose name does not end in Field."""
    toks, out, i, n = method.body, [], 0, len(method.body)
    while i < n:
        t, v = toks[i]
        if (t == "id" and v.lower() == "new" and i + 2 < n and toks[i + 1][0] == "id"
                and toks[i + 1][1].split("\\")[-1].endswith(("Field", "CustomFields"))
                and _is(toks[i + 2], "op", "(")):
            args, j = parse_array(toks, i + 3, ")", named=True)
            field = {"type": toks[i + 1][1].split("\\")[-1],
                     "args": [a if isinstance(a, (str, int, float, bool)) else const_name(a) for a in args.values()],
                     "flags": []}
            while j < n and _is(toks[j], "op", ")"):
                j += 1
            if j + 2 < n and toks[j][1] in ("->", "?->") and toks[j + 1][1] in ("addFlags", "setFlags"):
                flags, j = parse_array(toks, j + 3, ")")
                field["flags"] = [f["$new"].split("\\")[-1] for f in flags.values()
                                  if isinstance(f, dict) and "$new" in f]
            out.append(field)
            i = j
            continue
        i += 1
    return out


# -- Symfony service configuration written in PHP or YAML ---------------------
def _di_name(v, f):
    if isinstance(v, str):
        return v.lstrip("\\")
    c = const_name(v)
    if c and c.endswith("::class"):
        return f.resolve(c[:-7])
    return None


def di_services(f):
    """Services declared with the PHP configurator:
    $services->set(Id::class[, Class::class])->decorate(..)->tag(..)->args([service('x')])
    -> [{"id", "class", "decorates", "tags", "refs"}]"""
    toks, out, i, n = f.tokens, [], 0, len(f.tokens)
    while i < n:
        if (toks[i] == ("id", "set") and i > 1 and toks[i - 1][1] in ("->", "?->")
                and i + 1 < n and _is(toks[i + 1], "op", "(")
                and toks[i - 2] != ("var", "$parameters")
                and not (i > 4 and toks[i - 4] == ("id", "parameters"))):
            args, j = parse_array(toks, i + 2, ")", named=True)
            vals = args.values()
            sid = _di_name(vals[0], f) if vals else None
            svc = {"id": sid, "class": (_di_name(vals[1], f) if len(vals) > 1 else None) or sid,
                   "decorates": None, "tags": [], "refs": []}
            while j + 2 < n and toks[j][1] in ("->", "?->") and toks[j + 1][0] == "id" and _is(toks[j + 2], "op", "("):
                name, close = toks[j + 1][1], match(toks, j + 2)
                inner = toks[j + 3:close]
                if name == "decorate" and inner:
                    svc["decorates"] = _di_name(parse_value(inner, 0)[0], f)
                elif name == "tag" and inner and inner[0][0] == "str":
                    svc["tags"].append(inner[0][1])
                for k in range(len(inner) - 2):
                    if (inner[k][0] == "id" and inner[k][1] in ("service", "service_closure")
                            and _is(inner[k + 1], "op", "(")):
                        ref = _di_name(parse_value(inner, k + 2)[0], f)
                        if ref:
                            svc["refs"].append(ref)
                j = close + 1
            if sid:
                out.append(svc)
            i = max(j, i + 1)
            continue
        i += 1
    return out


_YAML_KEY = re.compile(r"^( +)(['\"]?)([^'\"#:\s][^'\"#]*?)\2:\s*(.*)$")


def di_yaml_services(text):
    """The `services:` block of a Symfony YAML file, read line by line.
    Good enough for ids, decorates, tags and '@service' references."""
    out, cur, indent, inside = [], None, None, False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            inside = line.startswith("services:")
            cur = None
            continue
        if not inside:
            continue
        m = _YAML_KEY.match(line)
        if m and (indent is None or len(m.group(1)) == indent):
            indent = len(m.group(1))
            name = m.group(3).strip()
            cur = None
            if name != "_defaults" and not name.endswith("\\"):
                cur = {"id": name.lstrip("\\"), "class": name.lstrip("\\"), "decorates": None, "tags": [], "refs": []}
                if m.group(4).startswith("@"):
                    cur = None       # alias
                else:
                    out.append(cur)
            continue
        if cur is None:
            continue
        body = line.strip()
        key = re.match(r"(class|decorates):\s*['\"]?([^'\"\s#]+)", body)
        if key:
            cur[key.group(1)] = key.group(2).lstrip("\\")
        cur["refs"] += [r for r in re.findall(r"['\"]@([\w.\\]+)['\"]", body) if r != ".inner"]
        cur["tags"] += re.findall(r"name:\s*['\"]?([\w.]+)", body)
        if body.startswith("tags:"):
            cur["tags"] += re.findall(r"['\"]([\w.]+)['\"]", body.split(":", 1)[1].split("{")[0])
        elif re.match(r"-\s*['\"]?[\w.]+['\"]?\s*$", body) and "." in body:
            cur["tags"].append(body.lstrip("- ").strip("'\""))
    return out
