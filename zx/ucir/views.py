"""Compile declarative template fragments to inert typed nodes in the UCIR VM."""

import json
import re
from html.parser import HTMLParser

from .effects import lit

TAGS = {
    "article",
    "section",
    "aside",
    "header",
    "footer",
    "nav",
    "div",
    "span",
    "strong",
    "b",
    "em",
    "i",
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "small",
    "label",
    "ul",
    "ol",
    "li",
    "dl",
    "dt",
    "dd",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "code",
    "pre",
    "button",
    "a",
    "br",
    "hr",
    "img",
    "figure",
    "figcaption",
    "blockquote",
    "main",
}
VOID = {"br", "hr", "img"}
IDENT = r"[A-Za-z_]\w*"
PATH = IDENT + r"(?:\." + IDENT + ")*"
PART = re.compile(r"({{.*?}}|{%.*?%})", re.DOTALL)


def obj(**fields):
    return ["object", list(map(list, fields.items()))]


def translations(files):
    out = {}
    for path, raw in sorted(files.items()):
        if "snippet/" not in path or len(raw) > 1 << 20:
            continue
        match = re.search(r"([a-z]{2}-[A-Z]{2})\.json$", path)
        if not match:
            continue
        try:
            root = json.loads(raw)
        except (ValueError, RecursionError):
            continue

        def collect(x, prefix, dest):
            if isinstance(x, str) and len(x) <= 2048:
                dest[prefix] = x
            elif isinstance(x, dict) and len(prefix) < 220:
                for k, v in x.items():
                    collect(v, prefix + "." + k if prefix else k, dest)

        collect(root, "", out.setdefault(match[1], {}))
    return out


class View(HTMLParser):
    def __init__(self, snippets):
        super().__init__()
        self.snippets = snippets
        self.content = []
        self.stack = []
        self.sample = {}
        self.omitted = set()
        self.blocks = []
        self.strings = {}
        self.locals = {}

    def ref(self, source, kind="value"):
        path = source.strip()
        if not re.fullmatch(PATH, path) or len(path) > 180:
            raise ValueError("dynamic expression")
        keys = path.split(".")
        if keys[0] in self.locals:
            key = keys.pop(0)
            code, scope = self.locals[key]
        else:
            code, scope = ["local", "context"], self.sample
        for i, k in enumerate(keys):
            code = ["index", code, lit(k)]
            if not isinstance(scope, dict):
                raise TypeError("conflicting field types")
            if i == len(keys) - 1:
                if kind == "list":
                    scope[k] = [{}]
                    return code, scope[k][0]
                if kind == "test":
                    scope.setdefault(k, True)
                else:
                    scope.setdefault(k, k)
            else:
                scope = scope.setdefault(k, {})
        return code

    def expression(self, s):
        s = s.strip()
        if s == "parent()":
            self.omitted.add("parent")
            return lit("〔parent〕")
        m = re.fullmatch(r"""['"]([\w.-]+)['"]\s*\|\s*trans(?:\s*\|\s*sw_sanitize)?""", s)
        if m:
            key = m[1]
            self.sample.setdefault("@translations", {})
            for lang, values in self.snippets.items():
                if key in values:
                    self.strings.setdefault(lang, {})[key] = values[key]
            return [
                "binary",
                "??",
                ["index", ["index", ["local", "context"], lit("@translations")], lit(key)],
                lit(key),
            ]
        return self.ref(s)

    def push(self, tag, meta):
        if len(self.stack) >= 14:
            raise ValueError("view depth")
        self.stack.append((tag, meta, self.content))
        self.content = []

    def pop(self, tag):
        if not self.stack or self.stack[-1][0] != tag:
            raise ValueError("unbalanced template")
        body = ["list", self.content]
        _, meta, self.content = self.stack.pop()
        if tag == "#if":
            cond, yes = meta
            result = ["select", cond, yes or body, body if yes else lit([])]
        elif tag == "#for":
            name, source = meta
            self.locals.pop(name)
            result = ["sequence", "map", source, [name], body]
        elif tag == "#block":
            result = body
        else:
            result = obj(tag=lit(tag), children=body)
        self.content.append(result)
        if tag[0] != "#":
            for wrap in reversed(meta):
                self.pop(wrap)

    def control(self, expr):
        expr = expr.strip()
        if m := re.fullmatch(r"for\s+(" + IDENT + r")\s+in\s+(" + PATH + r")", expr):
            var = m[1]
            if var in self.locals or var in ("context", "this"):
                raise ValueError("duplicate loop variable")
            src, sample = self.ref(m[2], "list")
            self.locals[var] = (["local", var], sample)
            self.push("#for", (var, src))
        elif m := re.fullmatch(r"if\s+(not\s+|!)?(" + PATH + r")", expr):
            test = self.ref(m[2], "test")
            self.push("#if", [["not", test] if m[1] else test, None])
        elif expr == "else" and self.stack and self.stack[-1][0] == "#if" and self.stack[-1][1][1] is None:
            self.stack[-1][1][1] = ["list", self.content]
            self.content = []
        elif m := re.fullmatch(r"block\s+(" + IDENT + r")", expr):
            self.blocks.append(m[1])
            self.push("#block", None)
        elif expr in ("endif", "endfor", "endblock"):
            self.pop("#" + expr[3:])
        elif re.fullmatch(r"""(?:sw_)?extends\s+['"][^'"]+['"]""", expr):
            self.omitted.add("base")
        else:
            raise ValueError("unsupported control")

    def handle_starttag(self, tag, attrs):
        if tag not in TAGS:
            raise ValueError("unmapped element")
        wrap = []
        for k, v in attrs:
            if k in ("v-if", "v-for") and v:
                self.control(k[2:] + " " + v)
                wrap.append("#" + k[2:])
            elif k in ("class", "style", "id") or k.startswith("data-") and k != "data-bind":
                self.omitted.add("styling or metadata")
            elif k in ("href", "src", "alt", "title", "target", "rel") or k.startswith(("aria-", ":", "@")):
                self.omitted.add("attributes or actions")
            else:
                raise ValueError("unsupported attribute")
        self.push(tag, wrap)
        if tag == "img":
            self.content.append(obj(text=lit(dict(attrs).get("alt") or "〔image〕")))
        if tag in VOID:
            self.pop(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.pop(tag)

    def handle_endtag(self, tag):
        self.pop(tag)

    def handle_data(self, data):
        for chunk in PART.split(data):
            if chunk.startswith("{%") and chunk.endswith("%}"):
                self.control(chunk[2:-2])
            elif chunk.startswith("{{") and chunk.endswith("}}"):
                self.content.append(obj(text=self.expression(chunk[2:-2])))
            elif any(s in chunk for s in ("{{", "{%", "<?")):
                raise ValueError("unparsed expression")
            elif chunk.strip():
                self.content.append(obj(text=lit(chunk)))

    def handle_comment(self, data):
        if re.search(r"\bko\b", data):
            raise ValueError("external template control")

    def compile(self, path, raw):
        if len(raw) > 65536:
            raise ValueError("view size")
        s = raw.decode()
        if path.endswith(".vue"):
            match = re.search(r"<template>(.*?)</template>", s, re.DOTALL)
            if not match:
                raise ValueError("missing template")
            self.omitted.add("component logic")
            s = match[1]
        s = re.sub(r"{#.*?#}", "", s, flags=re.DOTALL)
        s = re.sub(r"<\?=\s*\$(" + IDENT + r")\s*;?\s*\?>", r"{{\1}}", s)
        if "<?" in s:
            raise ValueError("server code")
        self.feed(s)
        self.close()
        if self.stack or not self.content:
            raise ValueError("incomplete template")
        if self.strings:
            self.sample["@translations"] = self.strings.get("de-DE", next(iter(self.strings.values())))
        return ["list", self.content]
