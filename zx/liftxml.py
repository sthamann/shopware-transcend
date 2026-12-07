"""Lift a declarative XML file into graph nodes, and emit it again.

A FileSchema says which elements become which node kinds. The layout of the
file (order of sections, root attributes, namespaces) is stored on the file
entry, so regeneration reproduces the document and edits to a node's
configuration show up in the output.
"""
from __future__ import annotations

from .ir import sha
from .xmlcodec import X, XmlUnsupported, canon_tree, dec, enc, parse, serialize


class Entry(object):
    def __init__(self, kind, tier, spec, slot=None, name_key=None):
        self.kind = kind
        self.tier = tier
        self.spec = spec
        self.slot = slot          # store the config under node.config[slot]
        self.name_key = name_key


class FileSchema(object):
    """
    one    {tag: Entry}         root child that is a single node
    items  {tag: Entry}         root children that are each a node
    each   {tag: {tag: Entry}}  container whose children are each a node
    heads  {tag: Entry}         container of `each` that is a node itself; the
                                node holds what is not a member (title, name)
    order  root child order for sections added later
    """

    def __init__(self, name, root, fragment, tier="declarative", one=None, items=None, each=None, order=None,
                 heads=None):
        self.name = name
        self.root = root
        self.fragment = fragment
        self.tier = tier
        self.one = one or {}
        self.items = items or {}
        self.each = each or {}
        self.heads = heads or {}
        self.order = order or []
        self.by_kind = {}
        for tag, e in list(self.one.items()) + list(self.items.items()) + list(self.heads.items()):
            self.by_kind[e.kind] = (None, tag, e)
        for section, members in self.each.items():
            for tag, e in members.items():
                # A kind that may also stand at the root is added there.
                self.by_kind.setdefault(e.kind, (section, tag, e))

    def entry(self, section, tag):
        if section is None:
            return self.one.get(tag) or self.items.get(tag) or self.heads.get(tag)
        return self.each.get(section, {}).get(tag)

    def locate(self, node):
        if node.kind in self.by_kind:
            return self.by_kind[node.kind]
        for loc in self.by_kind.values():
            if loc[2].slot and loc[2].slot in node.config:
                return loc
        return None


def _default_make(graph, entry, tag, cfg):
    name = None
    for key in ([entry.name_key] if entry.name_key else []) + ["name", "identifier", "id", "action"]:
        if isinstance(cfg.get(key), str) and cfg[key]:
            name = cfg[key]
            break
    if name is None and isinstance(cfg.get("meta"), dict):
        name = cfg["meta"].get("name")
    node = graph.add(entry.kind, entry.tier, name or tag, cfg)
    return node.id, None, True


def lift(graph, path, data, schema, make_node=None):
    """Create nodes for `data` and return its file entry. Raises XmlUnsupported
    (after undoing its changes) when the model cannot reproduce the source."""
    root, ns = parse(data)
    if root.tag != schema.root:
        raise XmlUnsupported("unexpected root element <%s>" % root.tag)
    made = []

    def place(entry, tag, x):
        cfg = entry.spec.lift(x)
        res = make_node(graph, entry, tag, cfg) if make_node else None
        nid, slot, new = res or _default_make(graph, entry, tag, cfg)
        made.append((nid, slot, new))
        node = graph.nodes[nid]
        if path not in node.files:
            node.files.append(path)
        item = {"tag": tag, "node": nid}
        if slot:
            item["slot"] = slot
        return item

    def fragment(tag, x):
        node = graph.add(schema.fragment, schema.tier, tag, {"tag": tag, "xml": enc(x)})
        node.files.append(path)
        made.append((node.id, None, True))
        return {"tag": tag, "node": node.id, "frag": True}

    try:
        body = []
        for c in root.children:
            entry = schema.one.get(c.tag) or schema.items.get(c.tag)
            if entry:
                body.append(place(entry, c.tag, c))
            elif c.tag in schema.each and not (c.text or "").strip():
                members = schema.each[c.tag]
                head = schema.heads.get(c.tag)
                if head:
                    # By default the section's own content comes first, then its members.
                    own = X(c.tag, c.attrs, None, [cc for cc in c.children if cc.tag not in members])
                    section = place(head, c.tag, own)
                    section["nodes"] = [place(members[cc.tag], cc.tag, cc)
                                        for cc in c.children if cc.tag in members]
                    seq = [cc.tag for cc in c.children]
                    if seq != [t for t in seq if t not in members] + [t for t in seq if t in members]:
                        section["order"] = seq      # members and own content are interleaved
                else:
                    nodes = [place(members[cc.tag], cc.tag, cc) if cc.tag in members else fragment(cc.tag, cc)
                             for cc in c.children]
                    section = {"tag": c.tag, "nodes": nodes}
                    if c.attrs:
                        section["attrs"] = c.attrs
                if c.text:           # an empty section written as <admin>\n</admin>
                    section["blank"] = c.text
                body.append(section)
            else:
                body.append(fragment(c.tag, c))
        entry = {"mode": "lifted", "emitter": schema.name,
                 "layout": {"root": root.tag, "attrs": root.attrs, "ns": ns, "body": body}}
        if not root.children and root.text and not root.text.strip():
            entry["layout"]["blank"] = root.text
        regen = emit(graph, path, entry, schema)
        if canon_tree(regen) != canon_tree(data):
            raise XmlUnsupported("the lifted model does not regenerate the source")
    except Exception as e:
        for nid, slot, new in reversed(made):
            node = graph.nodes.get(nid)
            if node is None:
                continue
            if new:
                del graph.nodes[nid]
            else:
                node.config.pop(slot, None)
                if path in node.files:
                    node.files.remove(path)
        if isinstance(e, XmlUnsupported):
            raise
        raise XmlUnsupported("%s: %s" % (type(e).__name__, e))
    entry["regen"] = sha(regen)
    return entry


def emit(graph, path, entry, schema):
    """Regenerate the document from the nodes."""
    lay = entry["layout"]
    root = X(lay["root"], lay.get("attrs"))
    seen = set()

    def render(item, section):
        node = graph.nodes.get(item["node"])
        if node is None:
            return None
        seen.add(node.id)
        cfg = node.config.get(item["slot"]) if item.get("slot") else node.config
        if cfg is None:
            return None
        if item.get("frag"):
            return dec(cfg["tag"], cfg["xml"])
        return schema.entry(section, item["tag"]).spec.emit(item["tag"], cfg)

    for item in lay.get("body", []):
        if "nodes" in item:
            section = render(item, None) if item.get("node") else X(item["tag"], item.get("attrs"))
            if section is None:      # the section's node was removed; its members move to the root
                continue
            members = [x for x in (render(member, item["tag"]) for member in item["nodes"]) if x is not None]
            if item.get("order"):
                own, section.children = section.children, []
                for tag in item["order"]:
                    queue = members if tag in schema.each.get(item["tag"], {}) else own
                    hit = next((x for x in queue if x.tag == tag), None)
                    if hit is not None:
                        queue.remove(hit)
                        section.children.append(hit)
                section.children += own
            section.children += members
            if not section.children and not section.text:
                section.text = item.get("blank")
            root.children.append(section)
        else:
            x = render(item, None)
            if x is not None:
                root.children.append(x)

    # Nodes added after decompilation: place them where the schema wants them.
    for node in graph.nodes.values():
        if node.id in seen or path not in node.files:
            continue
        loc = schema.locate(node)
        if not loc:
            continue
        section, tag, e = loc
        cfg = node.config.get(e.slot) if e.slot else node.config
        x = e.spec.emit(tag, cfg)
        if section is None:
            _insert(root, x, schema.order)
            continue
        holder = next((c for c in root.children if c.tag == section), None)
        if holder is None:
            holder = X(section)
            _insert(root, holder, schema.order)
        holder.children.append(x)
    if not root.children:
        root.text = lay.get("blank")
    return serialize(root, lay.get("ns") or {})


def _insert(root, x, order):
    if x.tag in order:
        rank = order.index(x.tag)
        for i, c in enumerate(root.children):
            if c.tag in order and order.index(c.tag) > rank:
                root.children.insert(i, x)
                return
    root.children.append(x)


def empty_entry(schema, attrs=None, ns=None):
    """File entry for a document that is authored, not decompiled."""
    return {"mode": "lifted", "emitter": schema.name,
            "layout": {"root": schema.root, "attrs": attrs or {}, "ns": ns or {}, "body": []}}
