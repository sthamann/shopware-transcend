"""XML <-> configuration, in both directions.

Two codecs live here:

  enc / dec     generic and lossless; attributes become "@name" keys. Used for
                deep, open-ended structures and for anything not understood.
  Spec          typed; turns a known element into clean configuration
                ({"name": ..., "url": ...}) and back.

Both are verified by the caller: after lifting, the model is regenerated and
compared with the source (canon_tree). Anything a Spec does not know is kept
under "_attrs" / "_more", and unusual child order under "_order", so an
incomplete Spec costs readability, never data.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from io import BytesIO

XML_NS = "http://www.w3.org/XML/1998/namespace"


class XmlUnsupported(Exception):
    pass


class X(object):
    """A minimal element: prefixed tag, attributes, leaf text, children."""
    __slots__ = ("tag", "attrs", "text", "children")

    def __init__(self, tag, attrs=None, text=None, children=None):
        self.tag = tag
        self.attrs = dict(attrs or {})
        self.text = text
        self.children = list(children or [])


# -- parsing ---------------------------------------------------------------
def parse(data):
    """bytes -> (X tree with prefixed names, {prefix: uri})."""
    nsmap, root = {}, None
    try:
        for ev, obj in ET.iterparse(BytesIO(data), events=("start-ns", "start")):
            if ev == "start-ns":
                prefix, uri = obj
                if nsmap.get(prefix, uri) != uri:
                    raise XmlUnsupported("namespace prefix '%s' is bound twice" % prefix)
                nsmap[prefix] = uri
            elif root is None:
                root = obj
    except ET.ParseError as e:
        raise XmlUnsupported("not well-formed: %s" % e)
    if root is None:
        raise XmlUnsupported("empty document")
    rev_el, rev_at = {}, {}
    for prefix, uri in nsmap.items():
        rev_el.setdefault(uri, prefix)
        if prefix:
            rev_at.setdefault(uri, prefix)

    def qname(clark, rev):
        if clark[:1] != "{":
            return clark
        uri, local = clark[1:].split("}", 1)
        if uri == XML_NS:
            return "xml:" + local
        if uri not in rev:
            raise XmlUnsupported("namespace without usable prefix: " + uri)
        return local if rev[uri] == "" else rev[uri] + ":" + local

    def conv(e):
        if not isinstance(e.tag, str):
            raise XmlUnsupported("unexpected node")
        kids = [conv(c) for c in e]
        text = e.text
        if kids:
            if text and text.strip():
                raise XmlUnsupported("mixed content in <%s>" % e.tag)
            for c in e:
                if c.tail and c.tail.strip():
                    raise XmlUnsupported("mixed content in <%s>" % e.tag)
            text = None
        attrs = dict((qname(k, rev_at), v) for k, v in e.attrib.items())
        return X(qname(e.tag, rev_el), attrs, text or None, kids)

    return conv(root), nsmap


def canon_tree(data):
    """Comparable form: ignores formatting, comments, prefixes and attribute order."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise XmlUnsupported("not well-formed: %s" % e)

    def c(e):
        kids = tuple(c(k) for k in e)
        text = e.text or ""
        tails = ()
        if kids:
            text = text.strip()
            tails = tuple((k.tail or "").strip() for k in e)
        return (e.tag, tuple(sorted(e.attrib.items())), text, tails, kids)

    return c(root)


# -- serialising -----------------------------------------------------------
def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#13;")


def _esca(s):
    return _esc(s).replace('"', "&quot;").replace("\n", "&#10;").replace("\t", "&#9;")


def serialize(root, nsmap=None):
    out = ['<?xml version="1.0" encoding="UTF-8"?>\n']

    def w(x, depth, top=False):
        ind = "    " * depth
        attrs = ""
        if top:
            for prefix, uri in (nsmap or {}).items():
                attrs += ' xmlns%s="%s"' % (":" + prefix if prefix else "", _esca(uri))
        for k, v in x.attrs.items():
            attrs += ' %s="%s"' % (k, _esca(str(v)))
        if x.children:
            out.append("%s<%s%s>\n" % (ind, x.tag, attrs))
            for c in x.children:
                w(c, depth + 1)
            out.append("%s</%s>\n" % (ind, x.tag))
        elif x.text:
            out.append("%s<%s%s>%s</%s>\n" % (ind, x.tag, attrs, _esc(x.text), x.tag))
        else:
            out.append("%s<%s%s/>\n" % (ind, x.tag, attrs))

    w(root, 0, True)
    return "".join(out).encode("utf-8")


# -- generic codec ---------------------------------------------------------
def enc(x):
    if not x.attrs and not x.children:
        return x.text or ""
    d = {}
    for k, v in x.attrs.items():
        d["@" + k] = v
    if x.text is not None and not x.children:
        d["#"] = x.text
    seq = []
    for c in x.children:
        seq.append(c.tag)
        v = enc(c)
        if c.tag in d:
            if not isinstance(d[c.tag], list):
                d[c.tag] = [d[c.tag]]
            d[c.tag].append(v)
        else:
            d[c.tag] = v
    default = []
    for k, v in d.items():
        if k[:1] == "@" or k in ("#", "_order"):
            continue
        default += [k] * (len(v) if isinstance(v, list) else 1)
    if seq != default:
        d["_order"] = seq
    return d


def dec(tag, v):
    if not isinstance(v, dict):
        return X(tag, text=_s(v) or None)
    x = X(tag)
    queues = {}
    for k, val in v.items():
        if k[:1] == "@":
            x.attrs[k[1:]] = _s(val)
        elif k == "#":
            x.text = _s(val) or None
        elif k != "_order":
            queues[k] = list(val) if isinstance(val, list) else [val]
    seq = v.get("_order")
    if seq is None:
        seq = [k for k, q in queues.items() for _ in q]
    for t in seq:
        if queues.get(t):
            x.children.append(dec(t, queues[t].pop(0)))
    for t, q in queues.items():
        for item in q:
            x.children.append(dec(t, item))
    return x


def aslist(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _s(v):
    if v is True:
        return "true"
    if v is False:
        return "false"
    return "" if v is None else str(v)


# -- typed codec -----------------------------------------------------------
class Spec(object):
    """Typed description of one element.

    fields: (tag, type[, sub-spec]) in schema order, type being one of
        s  single text child            -> "value"
        l  repeated text child          -> ["a", "b"]
        i  localised text child (lang=) -> {"default": "...", "de-DE": "..."}
        o  single structured child      -> {...}   (sub-spec)
        n  repeated structured child    -> [{...}] (sub-spec)
        x  single open-ended child      -> generic encoding
        g  repeated open-ended child    -> [generic encoding]
    attrs: attribute names, or (attribute, config key) pairs.
    text:  config key for the element's own text.
    """

    def __init__(self, fields=(), attrs=(), text=None):
        self.attrs = [(a, a) if isinstance(a, str) else tuple(a) for a in attrs]
        self.fields = {}
        for f in fields:
            self.fields[f[0]] = (f[1], f[2] if len(f) > 2 else None)
        self.text = text
        keys = [k for _, k in self.attrs]
        assert not (set(keys) & set(self.fields)), "attribute and child share a key"

    def lift(self, x):
        cfg, extra, more, seq = {}, {}, {}, []
        known = dict(self.attrs)
        for k, v in x.attrs.items():
            if k in known:
                cfg[known[k]] = v
            else:
                extra[k] = v
        for c in x.children:
            tag = c.tag
            seq.append(tag)
            typ, sub = self.fields.get(tag, (None, None))
            plain = not c.attrs and not c.children
            if tag in more:
                typ = None
            if typ == "s" and plain and tag not in cfg:
                cfg[tag] = c.text or ""
            elif typ == "l" and plain:
                cfg.setdefault(tag, []).append(c.text or "")
            elif (typ == "i" and not c.children and set(c.attrs) <= {"lang"}
                  and c.attrs.get("lang") != "default"
                  and c.attrs.get("lang", "default") not in cfg.get(tag, {})):
                cfg.setdefault(tag, {})[c.attrs.get("lang", "default")] = c.text or ""
            elif typ == "o" and tag not in cfg:
                cfg[tag] = sub.lift(c)
            elif typ == "n":
                cfg.setdefault(tag, []).append(sub.lift(c))
            elif typ == "x" and tag not in cfg:
                cfg[tag] = enc(c)
            elif typ == "g":
                cfg.setdefault(tag, []).append(enc(c))
            else:
                more.setdefault(tag, []).append(enc(c))
        if x.text is not None and not x.children:
            cfg[self.text or "_text"] = x.text
        if extra:
            cfg["_attrs"] = extra
        if more:
            cfg["_more"] = more
        if seq != self.default_seq(cfg):
            cfg["_order"] = seq
        return cfg

    def _queues(self, cfg):
        q = {}
        for tag, (typ, sub) in self.fields.items():
            if tag not in cfg or cfg[tag] is None:
                continue
            v = cfg[tag]
            if typ == "s":
                items = [X(tag, text=_s(v) or None)]
            elif typ == "l":
                items = [X(tag, text=_s(i) or None) for i in aslist(v)]
            elif typ == "i":
                if not isinstance(v, dict):
                    v = {"default": v}
                items = [X(tag, {} if lang == "default" else {"lang": lang}, _s(t) or None)
                         for lang, t in v.items()]
            elif typ == "o":
                items = [sub.emit(tag, v)]
            elif typ == "n":
                items = [sub.emit(tag, i) for i in aslist(v)]
            elif typ == "g":
                items = [dec(tag, i) for i in aslist(v)]
            else:
                items = [dec(tag, v)]
            q[tag] = items
        for tag, items in (cfg.get("_more") or {}).items():
            q.setdefault(tag, []).extend(dec(tag, i) for i in items)
        return q

    def default_seq(self, cfg):
        return [t for t, items in self._queues(cfg).items() for _ in items]

    def emit(self, tag, cfg):
        x = X(tag)
        for attr, key in self.attrs:
            if cfg.get(key) is not None:
                x.attrs[attr] = _s(cfg[key])
        for k, v in (cfg.get("_attrs") or {}).items():
            x.attrs[k] = _s(v)
        q = self._queues(cfg)
        seq = cfg.get("_order") or [t for t, items in q.items() for _ in items]
        for t in seq:
            if q.get(t):
                x.children.append(q[t].pop(0))
        for items in q.values():
            x.children.extend(items)
        key = self.text or "_text"
        if key in cfg and not x.children:
            x.text = _s(cfg[key]) or None
        return x


class FlagSpec(Spec):
    """An element whose children are empty elements used as switches:
    <requirements><public-access/></requirements> -> {"requirements": ["public-access"]}.
    Anything else in the element falls back to the tolerant Spec encoding."""

    def __init__(self, key):
        Spec.__init__(self)
        self.key = key

    def lift(self, x):
        tags = [c.tag for c in x.children]
        plain = all(not c.attrs and not c.children and c.text is None for c in x.children)
        if plain and not x.attrs and x.text is None and len(set(tags)) == len(tags):
            return {self.key: tags}
        return Spec.lift(self, x)

    def emit(self, tag, cfg):
        if self.key not in cfg:
            return Spec.emit(self, tag, cfg)
        x = X(tag)
        for flag in aslist(cfg[self.key]):
            x.children.append(X(str(flag)))
        return x
