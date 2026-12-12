"""Bind a finite call graph to the method's lexical PHP scope.

Only immutable, frame-local slot numbers and branch decisions cross the ABI.
The VM cannot select a method name, manufacture a receiver or access other frames.
"""

import base64
import math
import re


class Unsupported(Exception):
    pass


def ident(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z_]\w*", value):
        raise Unsupported
    return value


def scalar(value):
    if isinstance(value, str):
        return "\\base64_decode('" + base64.b64encode(value.encode()).decode() + "',true)"
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int) and abs(value) < 2**63 or isinstance(value, float) and math.isfinite(value):
        return repr(value)
    raise Unsupported


class Compiler:
    def __init__(self, p):
        self.params = {ident(k): "$" + k for k in p["params"]}
        self.actions = []
        self.constants = []
        self.used = False

    def request(self, code, operands, truth=False):
        if len(self.actions) >= 24 or len(operands) > 32:
            raise Unsupported
        key = ("test" if truth else "op") + str(len(self.actions))
        self.actions.append("'" + key + "'=>" + code)
        return ["import", key, operands]

    def value(self, x):
        op = x[0]
        if op == "literal":
            self.constants.append(scalar(x[1]))
            return ["literal", len(self.constants) - 1]
        if op == "local":
            if x[1] == "this":
                self.params["this"] = "$this"
            return x
        if op == "index" and x[1] == ["local", "this"] and x[2][0] == "literal":
            return self.request("$a[0]->" + ident(x[2][1]), [self.value(x[1])])
        if op == "import" and x[1].startswith("method:"):
            self.used = True
            method = ident(x[1][7:])
            operands = [self.value(v) for v in x[2]]
            args = ",".join(f"$a[{i}]" for i in range(1, len(operands)))
            return self.request("$a[0]->" + method + "(" + args + ")", operands)
        if op == "write" and x[1] == "this" and len(x[2]) == 1 and x[2][0][0] == "literal":
            self.used = True
            return self.request(
                "($a[0]->" + ident(x[2][0][1]) + "=$a[1])", [self.value(["local", "this"]), self.value(x[3])]
            )
        if op == "binary" and x[1] in ("===", "!==", ">", ">=", "<", "<=", "+", "-", "*", "/", "%", "."):
            return self.request("($a[0] " + x[1] + " $a[1])", [self.value(x[2]), self.value(x[3])])
        if op == "not":
            return self.request("!$a[0]", [self.value(x[1])])
        if op == "select":
            return ["select", self.condition(x[1]), self.value(x[2]), self.value(x[3])]
        if op in ("list", "object"):
            values = []
            keys = []
            for item in x[1]:
                prefix = scalar(item[0]) + "=>" if op == "object" else ""
                keys.append(prefix + f"$a[{len(values)}]")
                values.append(self.value(item[1] if op == "object" else item))
            return self.request("[" + ",".join(keys) + "]", values)
        raise Unsupported

    def condition(self, x):
        if x[0] == "binary" and x[1] in ("&&", "||"):
            return ["binary", x[1], self.condition(x[2]), self.condition(x[3])]
        if x[0] == "not":
            return ["not", self.condition(x[1])]
        return self.request("(bool)$a[0]", [self.value(x)], True)

    def block(self, body, available):
        output = []
        for stmt in body:
            kind = stmt[0]
            if kind in ("eval", "return"):
                expr = stmt[1]
                if kind == "eval" and expr[0] == "write" and not expr[2] and expr[1] != "this":
                    stmt = ["set", expr[1], expr[3]]
                    kind = "set"
                else:
                    output.append([kind, self.value(expr)])
            if kind == "set":
                output.append(["set", ident(stmt[1]), self.value(stmt[2])])
            elif kind == "if":
                output.append(
                    [
                        "if",
                        self.condition(stmt[1]),
                        self.block(stmt[2], set(available)),
                        self.block(stmt[3], set(available)),
                    ]
                )
            elif kind not in ("eval", "return"):
                raise Unsupported

            def check(node):
                if not isinstance(node, list):
                    return
                if len(node) == 2 and node[0] == "local" and node[1] not in available:
                    raise Unsupported
                for child in node:
                    check(child)

            check(output[-1][1] if kind == "if" else output[-1][-1])
            if kind == "set":
                available.add(stmt[1])
        return output


def build(key, p):
    if not p.get("slotEligible") or not p.get("body") or not p["public"]:
        return None
    try:
        c = Compiler(p)
        body = c.block(p["body"], set(c.params) | {"this"})
        if not c.used or len(c.constants) > 96 or len(c.params) > 32:
            return None
        program = {"public": True, "params": list(c.params), "body": body}
        values = ",".join("'" + k + "'=>" + v for k, v in c.params.items())
        handler = (
            r"static fn($op,$a)=>match($op){"
            + ",".join(c.actions)
            + r",default=>throw new \LogicException('Unbound UCIR operation')}"
        )
        code = "::drive('" + key + "S',[" + values + "],[" + ",".join(c.constants) + "]," + handler + ")"
        return program, code
    except Unsupported:
        return None
