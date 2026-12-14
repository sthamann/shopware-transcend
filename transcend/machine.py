"""One transition semantics for direct callers, tools, event handlers and forms."""

from __future__ import annotations

import operator
import sqlite3
from .model import Program, check, copy, decode, encode, identity, ref, schema, shape

FUNCTIONS = {
    "eq": operator.eq,
    "lt": operator.lt,
    "le": operator.le,
    "add": operator.add,
    "sub": operator.sub,
    "mul": operator.mul,
    "concat": operator.add,
    "not": operator.not_,
    "and": operator.and_,
    "or": operator.or_,
}


class Missing(Exception):
    """The host can resolve this request and resume the same transition by replay."""


def authority(p, policy):
    check(
        set(policy) == {"instance", "actor", "actions", "read", "write", "ports"}
        and all(type(policy[k]) is list for k in ("actions", "read", "write"))
        and type(policy["ports"]) is dict
        and all(isinstance(policy[k], str) and policy[k] for k in ("instance", "actor")),
        "invalid authority",
    )
    check(
        set(policy["actions"]) <= p.edges.keys()
        and set(policy["read"]) <= p.state.keys()
        and set(policy["write"]) <= p.state.keys()
        and set(policy["ports"]) <= p.doc["ports"].keys(),
        "unknown grant",
    )
    check(all(type(v) is str and v for v in policy["ports"].values()), "invalid service version")
    available = {}
    for name in policy["actions"]:
        deps = p.closure[name]
        blocked = [
            f"{t}.{k}"
            for t, k in sorted(deps)
            if t in ("state", "write", "ports") and k not in policy["read" if t == "state" else t]
        ]
        available[name] = blocked
    return available


class Machine:
    def __init__(self, program, policy):
        self.program = Program(program.doc)
        self.policy = copy(policy)
        self.grants = authority(self.program, self.policy)
        self.id = identity([self.program.id, self.policy])

    def describe(self):
        index = self.program.index()
        return {
            "binding": self.id,
            "version": self.program.id,
            "actions": {k: {**index["actions"][k], "missing": v} for k, v in self.grants.items()},
        }

    def tools(self):
        return [
            {
                "name": k,
                "description": "Preview a transition. Never commits.",
                "inputSchema": schema(self.program.doc["actions"][k]["in"]),
                "annotations": {"readOnlyHint": True, "openWorldHint": False},
            }
            for k, v in self.grants.items()
            if not v
        ]

    def preview(self, action, args, state=None, version=0, answers=None):
        check(identity([identity(self.program.doc), self.policy]) == self.id, "binding changed")
        grants = authority(self.program, self.policy)
        check(action in grants and not grants[action], "action unavailable")
        tx = Transaction(self, state if state is not None else self.program.doc["state"], answers or {})
        request = {
            "binding": self.id,
            "action": action,
            "input": args,
            "version": version,
            "before": identity(tx.state),
        }
        try:
            result = tx.invoke(action, args, 0)
        except Missing as pending:
            return {**request, "status": "suspended", "request": pending.args[0]}
        check(set(tx.reads) == set(tx.answers), "unused read evidence")
        record = {
            **request,
            "result": result,
            "state": tx.state,
            "effects": tx.effects,
            "reads": tx.reads,
            "trace": tx.trace,
        }
        check(len(encode(record)) <= 1 << 20, "transition limit")
        return {"status": "proposed", "approval": identity(record), "record": record}


class Transaction:
    def __init__(self, machine, state, answers):
        self.p = machine.program
        check(shape(state) == self.p.state and len(encode(state)) <= 1 << 20, "incompatible state")
        self.state = copy(state)
        self.services = machine.policy["ports"]
        self.answers = answers
        self.effects = []
        self.trace = []
        self.reads = {}
        self.fuel = 4096

    def tick(self):
        self.fuel -= 1
        check(self.fuel >= 0, "execution budget exceeded")

    def invoke(self, name, args, depth):
        self.tick()
        check(depth < 48, "call depth exceeded")
        a = self.p.doc["actions"][name]
        check(shape(args) == a["in"] and len(encode(args)) <= 131072, "invalid input for " + name)
        self.trace.append(name)
        env = {"in": args, "state": self.state, "local": {}}

        def evaluate(x):
            self.tick()
            if isinstance(x, str) and x.startswith("$"):
                return ref(env, x)
            if isinstance(x, dict):
                return {k: evaluate(v) for k, v in x.items()}
            if not isinstance(x, list):
                return x
            op, *argv = x
            if op == "literal":
                return argv[0]
            if op == "choose":
                return evaluate(argv[1] if evaluate(argv[0]) else argv[2])
            if op == "call":
                return self.invoke(argv[0], evaluate(argv[1]), depth + 1)
            if op in ("read", "emit"):
                k = argv[0]
                request = {"port": k, "provider": self.services[k], "input": evaluate(argv[1])}
                if op == "emit":
                    self.effects.append(request)
                    return {}
                key = identity(request)
                if key not in self.answers:
                    raise Missing({"key": key, **request})
                value = self.answers[key]
                check(shape(value) == self.p.doc["ports"][k]["out"], "invalid provider response")
                self.reads[key] = identity(value)
                return value
            result = FUNCTIONS[op](*(evaluate(a) for a in argv))
            shape(result)
            return result

        def block(steps):
            for step in steps:
                self.tick()
                op, key, *args = step
                if op == "if":
                    local = env["local"].copy()
                    block(args[0] if evaluate(key) else args[1])
                    env["local"] = local
                elif op == "require":
                    check(evaluate(key), "precondition failed in " + name)
                elif op == "emit":
                    evaluate(step)
                else:
                    value = evaluate(args[0])
                    check(len(encode(value)) <= 131072, "intermediate value too large")
                    env["local" if op == "let" else "state"][key] = value

        block(a["steps"])
        result = evaluate(a["return"])
        check(shape(result) == a["out"], "invalid output")
        return result


class Instance:
    """Trusted local host. The application cannot access the database or deliver effects."""

    def __init__(self, path, machine):
        self.machine = machine
        self.db = sqlite3.connect(path)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS instance(
          id INTEGER PRIMARY KEY CHECK(id=1),binding TEXT,version INTEGER,state BLOB);
        CREATE TABLE IF NOT EXISTS transitions(
          digest TEXT PRIMARY KEY, version INTEGER, record BLOB);
        CREATE TABLE IF NOT EXISTS outbox(
          id TEXT PRIMARY KEY, effect BLOB, receipt BLOB);
        """)
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO instance VALUES (1,?,0,?)",
                (machine.id, encode(machine.program.doc["state"])),
            )
            self.snapshot()

    def close(self):
        self.db.close()

    def snapshot(self):
        binding, v, state = self.db.execute("SELECT binding,version,state FROM instance").fetchone()
        check(binding == self.machine.id, "instance belongs to another binding")
        return v, decode(state)

    def preview(self, name, args, answers=None):
        version, state = self.snapshot()
        return self.machine.preview(name, args, state, version, answers)

    def apply(self, proposal, approved, answers=None):
        record = proposal["record"]
        check(identity(record) == approved and record["binding"] == self.machine.id, "unapproved transition")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.snapshot()
            previous = self.db.execute(
                "SELECT version FROM transitions WHERE digest=?", (approved,)
            ).fetchone()
            if previous:
                return previous[0]
            fresh = self.preview(record["action"], record["input"], answers)
            check(fresh.get("approval") == approved, "state, version or observations changed")
            v = record["version"] + 1
            self.db.execute("UPDATE instance SET version=?,state=?", (v, encode(record["state"])))
            self.db.execute("INSERT INTO transitions VALUES (?,?,?)", (approved, v, encode(record)))
            for i, effect in enumerate(record["effects"]):
                self.db.execute(
                    "INSERT INTO outbox VALUES (?,?,NULL)", (identity([approved, i]), encode(effect))
                )
        return v

    def pending(self):
        return [
            {"id": k, **decode(raw)}
            for k, raw in self.db.execute("SELECT id,effect FROM outbox WHERE receipt IS NULL ORDER BY rowid")
        ]

    def acknowledge(self, key, proof):
        check(proof.get("id") == key and proof.get("reference"), "missing delivery evidence")
        with self.db:
            stored = self.db.execute(
                "UPDATE outbox SET receipt=? WHERE id=? AND (receipt IS NULL OR receipt=?)",
                (encode(proof), key, encode(proof)),
            )
            check(stored.rowcount == 1, "unknown or conflicting receipt")

    def upgrade_plan(self, next_machine):
        version, state = self.snapshot()
        check(not self.pending(), "unresolved effects")
        check(
            self.machine.policy["instance"] == next_machine.policy["instance"]
            and self.machine.program.state == next_machine.program.state,
            "explicit migration required",
        )
        return {"from": self.machine.id, "to": next_machine.id, "version": version, "state": identity(state)}

    def upgrade(self, next_machine, approved):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            transition = self.upgrade_plan(next_machine)
            version = transition["version"]
            check(identity(transition) == approved, "unapproved upgrade")
            self.db.execute("UPDATE instance SET version=?,binding=?", (version + 1, next_machine.id))
            self.db.execute(
                "INSERT INTO transitions VALUES (?,?,?)", (approved, version + 1, encode(transition))
            )
        self.machine = next_machine
        return version + 1
