"""Resolve a typed capability against another app without adapters or executing the provider."""

from .model import Program, NAME, check, copy


def matches(target, provider, entry):
    source = provider.doc["actions"][entry]
    if target["mode"] != "read" or target["in"] != source["in"] or target["out"] != source["out"]:
        return False
    return not any(
        t == "write" or (t == "ports" and provider.doc["ports"][k]["mode"] == "emit")
        for t, k in provider.closure[entry]
    )


def candidates(consumer, port, providers):
    """Offer structural matches. Choosing the intended behavior is an explicit author decision."""
    target = consumer.doc["ports"][port]
    return [
        {"provider": p.id, "name": p.doc["name"], "entry": entry, "contract": spec}
        for p in providers
        for entry, spec in p.index()["actions"].items()
        if matches(target, p, entry)
    ]


def connect(consumer, port, provider, entry, namespace):
    check(NAME.fullmatch(namespace), "invalid namespace")
    target = consumer.doc["ports"][port]
    check(matches(target, provider, entry), "incompatible contract or mutating provider")
    deps = provider.closure[entry]
    qualified = lambda name: namespace + "__" + name
    doc = copy(consumer.doc)

    def expr(node, foreign):
        if isinstance(node, str) and foreign and node.startswith("$state."):
            return "$state." + qualified(node[7:])
        if isinstance(node, dict):
            return {k: expr(v, foreign) for k, v in node.items()}
        if not isinstance(node, list) or not node or node[0] == "literal":
            return node
        op, *args = node
        if op in ("call", "read", "emit"):
            name, payload = args
            if foreign:
                name = qualified(name)
            elif op == "read" and name == port:
                op, name = "call", qualified(entry)
            return [op, name, expr(payload, foreign)]
        return [op, *(expr(v, foreign) for v in args)]

    def steps(rows, foreign):
        out = []
        for row in rows:
            if row[0] == "if":
                out.append(["if", expr(row[1], foreign), steps(row[2], foreign), steps(row[3], foreign)])
            else:
                out.append(expr(row, foreign))
        return out

    def rewrite(a, foreign):
        return {**a, "steps": steps(a["steps"], foreign), "return": expr(a["return"], foreign)}

    del doc["ports"][port]
    doc["actions"] = {k: rewrite(v, False) for k, v in doc["actions"].items()}
    for kind, name in deps | {("actions", entry)}:
        key = qualified(name)
        check(key not in doc[kind], "namespace collision")
        item = provider.doc[kind][name]
        doc[kind][key] = rewrite(item, True) if kind == "actions" else item
    app = Program(doc)
    return app, {
        "consumer": consumer.id,
        "provider": provider.id,
        "port": port,
        "entry": entry,
        "namespace": namespace,
        "version": app.id,
    }
