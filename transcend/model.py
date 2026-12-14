"""Portable programs. The model contains no host addresses, grants or instances."""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile

SCHEMA = "transcend.app/2"
MAX = 8 << 20
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,62}")
TYPES = {bool: "bool", str: "text", int: "int"}
OPS = {
    "add": ("int", "int"),
    "sub": ("int", "int"),
    "mul": ("int", "int"),
    "lt": ("int", "bool"),
    "le": ("int", "bool"),
    "and": ("bool", "bool"),
    "or": ("bool", "bool"),
    "concat": ("text", "text"),
}


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(x):
    return json.dumps(x, sort_keys=True, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode()


def decode(raw):
    def pairs(xs):
        result = dict(xs)
        check(len(xs) == len(result), "duplicate object member")
        return result

    return json.loads(raw, object_pairs_hook=pairs)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def identity(x):
    return sha(encode(x))


def copy(x):
    return decode(encode(x))


def names(obj):
    check(type(obj) is dict and all(NAME.fullmatch(k) for k in obj), "invalid record names")


def shape(value):
    if type(value) is dict:
        names(value)
        return {k: shape(v) for k, v in value.items()}
    check(type(value) in TYPES, "expected a record, text, integer or boolean")
    if type(value) is int:
        check(abs(value) < 2**53, "nonportable integer")
    if type(value) is str:
        check(len(value.encode()) <= 65536, "text limit")
    return TYPES[type(value)]


def schema(t):
    if type(t) is dict:
        names(t)
        return {
            "type": "object",
            "properties": {k: schema(v) for k, v in t.items()},
            "required": sorted(t),
            "additionalProperties": False,
        }
    check(t in TYPES.values(), "unknown type")
    return {"type": {"int": "integer", "bool": "boolean", "text": "string"}[t]}


def blank(name):
    return {"schema": SCHEMA, "name": name, "state": {}, "ports": {}, "actions": {}, "assets": {}}


def ref(env, path):
    value = env
    for part in path[1:].split("."):
        check(isinstance(value, dict) and part in value, "unknown reference " + path)
        value = value[part]
    return value


class Program:
    """Check all branches before a caller is allowed to supply inputs."""

    def __init__(self, document):
        raw = encode(document)
        check(len(raw) <= 1 << 20, "program limit")
        self.doc = d = decode(raw)
        self.id = sha(raw)
        check(
            set(d) == set(blank("")) and d["schema"] == SCHEMA,
            "invalid program",
        )
        check(
            NAME.fullmatch(d["name"]),
            "use an identifier for the application name, letters, digits and underscore only",
        )
        self.state = shape(d["state"])
        for section in ("state", "actions", "ports", "assets"):
            names(d[section])
        for h in d["assets"].values():
            check(re.fullmatch("[0-9a-f]{64}", h), "invalid asset digest")
        for p in d["ports"].values():
            check(set(p) == {"mode", "in", "out"} and p["mode"] in ("read", "emit"), "invalid port")
            names(p["in"])
            schema(p["in"])
            schema(p["out"])
            check(p["mode"] == "read" or p["out"] == {}, "effects have no synchronous return value")
        self.edges = {k: set() for k in d["actions"]}
        for action, a in d["actions"].items():
            check(set(a) == {"in", "out", "steps", "return"}, "invalid action " + action)
            names(a["in"])
            schema(a["in"])
            schema(a["out"])
        for action, a in d["actions"].items():
            env = {"in": a["in"], "state": self.state, "local": {}}
            self.block(action, a["steps"], env)
            check(self.expr(action, a["return"], env) == a["out"], "wrong return type in " + action)
        self.closure = {}
        for name in self.edges:
            self.dependencies(name, ())

    def dependencies(self, name, path):
        check(name not in path and len(path) < 48, "recursive actions or depth limit")
        if name not in self.closure:
            result = set(self.edges[name])
            for kind, key in self.edges[name]:
                if kind == "actions":
                    result.update(self.dependencies(key, (*path, name)))
            self.closure[name] = result
        return self.closure[name]

    def expr(self, action, x, env, statement=False):
        infer = lambda v: self.expr(action, v, env)
        if isinstance(x, str) and x.startswith("$"):
            if x.startswith("$state."):
                self.edges[action].add(("state", x.split(".")[1]))
            check(x not in ("$state", "$local"), "state and local references must access a named field")
            return ref(env, x)
        if isinstance(x, dict):
            names(x)
            return {k: infer(v) for k, v in x.items()}
        if not isinstance(x, list):
            return shape(x)
        check(x and isinstance(x[0], str), "invalid expression")
        op, *args = x
        if op == "literal" and len(args) == 1:
            return shape(args[0])
        if op == "not" and len(args) == 1 and infer(args[0]) == "bool":
            return "bool"
        if op == "choose" and len(args) == 3:
            check(infer(args[0]) == "bool", "choose needs a boolean")
            t = infer(args[1])
            check(t == infer(args[2]), "branch type mismatch")
            return t
        check(len(args) == 2, "invalid arity for " + op)
        a, b = args
        if op in ("call", "read", "emit"):
            check(op != "emit" or statement, "emit requires an explicit step")
            kind = "actions" if op == "call" else "ports"
            target = self.doc[kind].get(a)
            check(
                target is not None and (op == "call" or target["mode"] == op), "unknown capability " + str(a)
            )
            check(infer(b) == target["in"], "wrong arguments to " + a)
            self.edges[action].add((kind, a))
            return target["out"]
        if op == "eq":
            check(infer(a) == infer(b), "incompatible equality")
            return "bool"
        check(op in OPS, "unknown operation " + op)
        t, result = OPS[op]
        check(infer(a) == infer(b) == t, "invalid operands for " + op)
        return result

    def block(self, action, steps, env):
        check(type(steps) is list, "expected steps")
        for step in steps:
            check(type(step) is list and len(step) >= 2, "invalid step")
            op, key, *args = step
            if op == "if":
                check(len(args) == 2 and self.expr(action, key, env) == "bool", "invalid conditional")
                for branch in args:
                    self.block(action, branch, copy(env))
            elif op == "require":
                check(not args and self.expr(action, key, env) == "bool", "invalid precondition")
            elif op == "emit":
                self.expr(action, step, env, statement=True)
            else:
                check(len(args) == 1 and NAME.fullmatch(key), "invalid step binding")
                t = self.expr(action, args[0], env)
                if op == "let":
                    check(key not in env["local"], "duplicate local")
                    env["local"][key] = t
                elif op == "put":
                    check(self.state.get(key) == t, "invalid state update")
                    self.edges[action].add(("write", key))
                else:
                    raise ValueError("unknown step " + op)

    def index(self):
        return {
            "version": self.id,
            "name": self.doc["name"],
            "actions": {
                k: {"in": a["in"], "out": a["out"], "requires": [list(e) for e in sorted(self.closure[k])]}
                for k, a in self.doc["actions"].items()
            },
            "assets": self.doc["assets"],
            "ports": self.doc["ports"],
        }

    def slice(self, action):
        check(action in self.edges, "unknown action")
        symbols = {("actions", action)} | self.closure[action]
        return {
            "base": self.id,
            "symbols": {
                kind: {
                    k: self.doc[kind][k]
                    for t, k in sorted(symbols)
                    if t == kind or (kind == "state" and t == "write")
                }
                for kind in ("actions", "ports", "state")
            },
        }

    def change(self, patch):
        check(set(patch) == {"base", "edits"} and patch["base"] == self.id, "stale base")
        doc = copy(self.doc)
        seen = set()
        for e in patch["edits"]:
            check(set(e) in ({"section", "name"}, {"section", "name", "value"}), "invalid edit")
            section, key = e["section"], e["name"]
            check(
                section in ("state", "actions", "ports", "assets")
                and NAME.fullmatch(key)
                and (section, key) not in seen,
                "invalid or duplicate symbol",
            )
            seen.add((section, key))
            if "value" in e:
                doc[section][key] = e["value"]
            else:
                check(key in doc[section], "missing symbol")
                del doc[section][key]
        revised = Program(doc)
        check(revised.id != self.id, "no changes")
        impacted = {}
        for name in sorted(set(self.edges) | set(revised.edges)):
            before = self.closure.get(name, set())
            after = revised.closure.get(name, set())
            affected = (
                {("actions", name)}
                | before
                | after
                | {("state", k) for t, k in before | after if t == "write"}
            )
            if seen & affected:
                impacted[name] = {
                    "added": sorted([list(e) for e in after - before]),
                    "removed": sorted([list(e) for e in before - after]),
                }
        return revised, {
            "before": self.id,
            "after": revised.id,
            "affected": impacted,
            "stateSchemaChanged": self.state != revised.state,
        }

    def pack(self, blobs=None):
        data = {"app.json": encode(self.doc)}
        for h in self.doc["assets"].values():
            check(blobs and h in blobs and sha(blobs[h]) == h, "asset required")
            data["blobs/" + h] = blobs[h]
        check(sum(map(len, data.values())) <= MAX, "bundle limit")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            for k, v in sorted(data.items()):
                archive.writestr(zipfile.ZipInfo(k), v)
        return buf.getvalue()

    @classmethod
    def unpack(cls, raw):
        check(len(raw) <= MAX + 1048576, "bundle limit")
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            check(
                sum(i.file_size for i in z.infolist()) <= MAX and len(set(z.namelist())) == len(z.namelist()),
                "invalid archive",
            )
            app = cls(decode(z.read("app.json")))
            expected = {"blobs/" + h for h in app.doc["assets"].values()}
            check(set(z.namelist()) == expected | {"app.json"}, "unexpected assets")
            blobs = {k[6:]: z.read(k) for k in expected}
            check(all(sha(b) == h for h, b in blobs.items()), "asset digest mismatch")
            return app, blobs
