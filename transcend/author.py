"""Tools for an author. Staged programs obtain no authority from this interface."""

from .model import Program, check, encode, decode
from .machine import Machine
from .link import connect, candidates

LANGUAGE = """Return only a JSON app. Fields schema="transcend.app/2", name, state, ports, actions, assets={}.
All names (including app name) must match [A-Za-z][A-Za-z0-9_]{0,62}. State is a record of initial values. Types are "text","bool","int", or records of types.
An action is {"in":{inputName:type},"out":type,"steps":[],"return":expression}.
Expressions: literals, object records, "$in.name", "$state.name", "$local.name", ["literal",value],
["choose",condition,yes,no], ["not",expr], [op,left,right] for add,sub,mul,lt,le,eq,concat,and,or,
["call",actionName,inputRecord], ["read",portName,inputRecord].
Steps: ["let",name,expr], ["put",stateName,expr], ["if",condition,thenSteps,elseSteps], ["require",expr],
["emit",portName,inputRecord]. A port is {"mode":"read" or "emit","in":{field:type},"out":type}.
Emits have out={}. All inputs and outputs are explicit. No arbitrary code, network or credentials.
Every reference MUST start with $in. or $local. or $state. Never use a bare $name.
A put takes a plain key and updates state immediately. Return expressions see the updated state.
Example of a valid action using a local variable and a state field called count:
{"in":{"delta":"int"},"out":"int","steps":[["let","next",["add","$state.count","$in.delta"]],["put","count","$local.next"]],"return":"$state.count"}
Use only needed operations. Prefer a single compact JSON object. No explanations."""


def fields(**props):
    return {"type": "object", "properties": props, "additionalProperties": False, "required": sorted(props)}


TEXT = {"type": "string"}
OBJECT = {"type": "object"}
EDIT = {
    "type": "object",
    "properties": {
        "section": {"enum": ["state", "ports", "assets", "actions"], "type": "string"},
        "name": TEXT,
        "value": {},
    },
    "required": ["section", "name"],
    "additionalProperties": False,
}


def tool(name, description, params, readonly=True):
    return {
        "name": name,
        "description": description,
        "inputSchema": params,
        "annotations": {"readOnlyHint": readonly, "destructiveHint": False, "openWorldHint": False},
    }


class Studio:
    def __init__(self, program, output, blobs=None, providers=()):
        self.providers = {p.id: p for p in providers}
        self.program = program
        self.out = output
        self.blobs = blobs or {}
        self.revisions = {program.id: program}

    def tools(self):
        return [
            tool("catalog", "Read the base revision, language and available action contracts.", fields()),
            tool(
                "slice", "Get one action and its transitive dependencies.", fields(version=TEXT, action=TEXT)
            ),
            tool(
                "discover",
                "Find read-only actions with the exact port signature. Inspect each candidate with slice before choosing.",
                fields(version=TEXT, port=TEXT),
            ),
            tool(
                "compose",
                "Stage an app with the selected provider action linked to a read port.",
                fields(base=TEXT, port=TEXT, provider=TEXT, entry=TEXT, namespace=TEXT),
                False,
            ),
            tool(
                "revise",
                "Compile a structural patch. Omit value to remove a symbol. Stage only.",
                fields(base=TEXT, edits={"type": "array", "items": EDIT}),
                False,
            ),
            tool(
                "simulate",
                "Run a staged action in fresh, isolated memory. Reads can suspend. Effects stay inert.",
                fields(version=TEXT, action=TEXT, input=OBJECT, answers=OBJECT),
            ),
        ]

    def preview(self, name, args):
        if name == "catalog":
            return {"language": LANGUAGE, "base": self.program.index(), "versions": sorted(self.revisions)}
        if name == "slice":
            version = args["version"]
            p = self.revisions.get(version) or self.providers[version]
            return p.slice(args["action"])
        p = self.revisions[args["base"] if name in ("revise", "compose") else args["version"]]
        if name == "discover":
            return {"matches": candidates(p, args["port"], self.providers.values())}
        if name in ("revise", "compose"):
            if name == "revise":
                revised, summary = p.change(args)
            else:
                revised, summary = connect(
                    p, args["port"], self.providers[args["provider"]], args["entry"], args["namespace"]
                )
                summary["requires"] = revised.index()["actions"]
            data = revised.pack(self.blobs)
            self.out.mkdir(parents=True, exist_ok=True, mode=0o700)
            target = self.out / (revised.id + ".tapp")
            if target.exists():
                check(target.read_bytes() == data, "staging conflict")
            else:
                with target.open("xb") as f:
                    f.write(data)
            self.revisions[revised.id] = revised
            return summary
        check(name == "simulate", "unknown author tool")
        action = args["action"]
        # The author sees only the program's initial values and supplied mock evidence.
        policy = {
            "instance": "simulation",
            "actor": "author",
            "actions": [action],
            "write": list(p.state),
            "read": list(p.state),
            "ports": {k: "fixture" for k in p.doc["ports"]},
        }
        return Machine(p, policy).preview(action, args["input"], answers=args["answers"])


def synthesize(prompt, ask):
    """Model-independent protocol. Only a syntax/type diagnostic may guide a second attempt."""
    diagnostic = ""
    for _ in range(2):
        data = ask(LANGUAGE, prompt, diagnostic)
        try:
            p = Program(decode(data))
            check(p.doc["actions"] and not p.doc["assets"], "expected actions without file references")
            return p
        except (ValueError, TypeError, KeyError, IndexError, AttributeError) as e:
            diagnostic = str(e)[:250] + " Previous rejected draft: " + data[:12000]
    raise ValueError("generation rejected: " + diagnostic.split(" Previous rejected draft: ")[0])


def local_model(model):
    import http.client

    def ask(spec, prompt, diagnostic):
        conversation = [{"role": "system", "content": spec}, {"role": "user", "content": prompt}]
        if diagnostic:
            conversation.append({"role": "user", "content": "Regenerate. Compiler diagnostic: " + diagnostic})
        body = encode(
            {
                "model": model,
                "format": "json",
                "stream": False,
                "think": False,
                "options": {"temperature": 0, "num_predict": 2500},
                "messages": conversation,
            }
        )
        conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=120)
        try:
            conn.request("POST", "/api/chat", body, {"Content-Type": "application/json"})
            res = conn.getresponse()
            check(res.status == 200, "local model unavailable")
            return decode(res.read(1 << 20))["message"]["content"]
        finally:
            conn.close()

    return ask
