"""Lower stored source trees to bounded data, state and control instructions.

This is a release projection. It also works with existing capsules, without
changing their signed source, syntax, analysis, or earlier value programs.
"""

import re

OPERATORS = {
    "Plus": "+",
    "Minus": "-",
    "Mul": "*",
    "Div": "/",
    "Mod": "%",
    "Concat": ".",
    "BooleanAnd": "&&",
    "BooleanOr": "||",
    "Coalesce": "??",
    "Identical": "===",
    "NotIdentical": "!==",
    "Greater": ">",
    "GreaterOrEqual": ">=",
    "Smaller": "<",
    "SmallerOrEqual": "<=",
    "BitwiseAnd": "&",
    "BitwiseOr": "|",
}
CASTS = {"String": "string", "Double": "float", "Int": "int", "Bool": "bool", "Array": "array"}


class Native(Exception):
    """Stop at a construct whose semantics require the original runtime."""


def identifier(n):
    if n.get("type") in ("Name", "Name_FullyQualified", "Identifier", "Expr_Variable"):
        label = n["children"]["name"]
        if isinstance(label, str):
            return label
    raise Native("dynamic name")


def variable(n):
    if n.get("type") != "Expr_Variable":
        raise Native("variable pattern")
    v = identifier(n)
    if v in ("GLOBALS", "_REQUEST", "_GET", "_POST", "_SERVER", "_COOKIE", "_FILES", "_SESSION", "_ENV"):
        raise Native("ambient state")
    return v


def lit(value):
    return ["literal", value]


def args(c):
    values = []
    for arg in c.get("args", []):
        fields = arg.get("children", {})
        if arg["type"] != "Arg" or fields.get("byRef") or fields.get("unpack") or "name" in fields:
            raise Native("reference, named or spread argument")
        values.append(expr(fields["value"]))
    return values


def path(n):
    keys = []
    while n["type"] in ("Expr_ArrayDimFetch", "Expr_PropertyFetch"):
        c = n["children"]
        if n["type"] == "Expr_PropertyFetch":
            if (
                c["var"]["type"] != "Expr_Variable"
                or variable(c["var"]) != "this"
                or c["name"]["type"] != "Identifier"
            ):
                raise Native("write through object reference")
            keys.append(lit(identifier(c["name"])))
        elif "dim" in c:
            keys.append(expr(c["dim"]))
        else:
            keys.append(lit(None))
        n = c["var"]
    root = variable(n)
    if not keys and root == "this" or len(keys) > 24:
        raise Native("invalid write path")
    return root, keys[::-1]


def assignment(n, value, op=None):
    root, keys = path(n)
    if op:
        if any(key[0] != "literal" or key[1] is None for key in keys):
            raise Native("compound dynamic key")
        value = ["binary", op, expr(n), value]
    return ["write", root, keys, value]


def seq(c):
    items = []
    pairs = {}
    for item in c.get("items", []):
        if not item or item["type"] != "ArrayItem":
            raise Native("destructuring")
        a = item["children"]
        if a["unpack"] or a["byRef"]:
            raise Native("array aliases")
        if "key" not in a:
            items.append(expr(a["value"]))
        else:
            key = expr(a["key"])
            if (
                key[0] != "literal"
                or not isinstance(key[1], str)
                or re.fullmatch(r"-?[0-9]+", key[1])
                or key[1] in pairs
            ):
                raise Native("ordered associative array")
            pairs[key[1]] = expr(a["value"])
    if pairs and items:
        raise Native("mixed array")
    return ["object", [[k, v] for k, v in pairs.items()]] if pairs else ["list", items]


def expr(n):
    kind = n["type"]
    c = n.get("children", {})
    if kind in ("Scalar_Int", "Scalar_Float", "Scalar_String", "InterpolatedStringPart"):
        return lit(c["value"])
    if kind in ("Scalar_MagicConst_Method", "Scalar_MagicConst_Function", "Scalar_MagicConst_Class"):
        return ["@magic", kind]
    if kind == "Expr_Variable":
        return ["local", variable(n)]
    if kind == "Expr_ConstFetch":
        label = identifier(c["name"])
        if label.lower() in ("true", "false", "null"):
            return lit({"true": True, "false": False, "null": None}[label.lower()])
        return ["import", "constant:" + label, []]
    if kind == "Expr_ClassConstFetch" and c["name"]["type"] == "Identifier":
        return ["import", "constant:" + identifier(c["class"]) + "::" + identifier(c["name"]), []]
    if kind == "Expr_Array":
        return seq(c)
    if kind == "Expr_ArrayDimFetch" and "dim" in c:
        return ["index", expr(c["var"]), expr(c["dim"])]
    if kind == "Expr_PropertyFetch" and c["name"]["type"] == "Identifier":
        return ["index", expr(c["var"]), lit(identifier(c["name"]))]
    if kind == "Expr_Instanceof" and c["class"]["type"] in ("Name", "Name_FullyQualified"):
        label = identifier(c["class"])
        if label.lower() not in ("self", "parent", "static"):
            return ["import", "instanceof:" + label, [expr(c["expr"])]]
    if kind in ("Expr_NullsafePropertyFetch", "Expr_NullsafeMethodCall") and c["name"]["type"] == "Identifier":
        name = identifier(c["name"])
        receiver = ["local", "@receiver"]
        inner = (
            ["import", "method:" + name, [receiver, *args(c)]]
            if kind == "Expr_NullsafeMethodCall"
            else ["index", receiver, lit(name)]
        )
        return ["if-present", expr(c["var"]), inner]
    if kind == "Expr_Assign":
        return assignment(c["var"], expr(c["expr"]))
    if kind.startswith("Expr_AssignOp_") and kind[14:] in OPERATORS:
        return assignment(c["var"], expr(c["expr"]), OPERATORS[kind[14:]])
    if kind.startswith("Expr_BinaryOp_") and kind[14:] in OPERATORS:
        return ["binary", OPERATORS[kind[14:]], expr(c["left"]), expr(c["right"])]
    if kind == "Expr_BooleanNot":
        return ["not", expr(c["expr"])]
    if kind == "Expr_UnaryMinus":
        return ["binary", "-", lit(0), expr(c["expr"])]
    if kind == "Expr_Isset":
        checks = [["isset", expr(v)] for v in c["vars"]]
        result = checks.pop()
        for test in reversed(checks):
            result = ["binary", "&&", test, result]
        return result
    if kind == "Expr_Empty":
        return ["empty", expr(c["expr"])]
    if kind.startswith("Expr_Cast_") and kind[10:] in CASTS:
        return ["cast", CASTS[kind[10:]], expr(c["expr"])]
    if kind == "Expr_Ternary":
        if "if" not in c:
            return ["default", expr(c["cond"]), expr(c["else"])]
        return ["select", expr(c["cond"]), expr(c["if"]), expr(c["else"])]
    if kind == "Expr_FuncCall" and c["name"]["type"] in ("Name", "Name_FullyQualified"):
        label = identifier(c["name"])
        if label.lower() in (
            "extract",
            "compact",
            "get_defined_vars",
            "preg_match",
            "preg_match_all",
            "parse_str",
            "sort",
            "usort",
            "array_pop",
            "array_push",
            "array_shift",
            "array_unshift",
        ):
            raise Native("implicit variables or reference parameters")
        return ["import", "function:" + label, args(c)]
    if kind == "Expr_MethodCall" and c["name"]["type"] == "Identifier":
        return ["import", "method:" + identifier(c["name"]), [expr(c["var"]), *args(c)]]
    if (
        kind == "Expr_StaticCall"
        and c["name"]["type"] == "Identifier"
        and c["class"]["type"] in ("Name", "Name_FullyQualified")
    ):
        return ["import", "static:" + identifier(c["class"]) + "::" + identifier(c["name"]), args(c)]
    if kind == "Expr_New" and c["class"]["type"] in ("Name", "Name_FullyQualified"):
        return ["import", "new:" + identifier(c["class"]), args(c)]
    if kind == "Scalar_InterpolatedString":
        result = lit("")
        for part in c.get("parts", []):
            result = ["binary", ".", result, expr(part)]
        return result
    if kind == "Expr_Throw":
        target = c["expr"]
        if target["type"] == "Expr_New" and target["children"]["class"]["type"] in ("Name", "Name_FullyQualified"):
            d = target["children"]
            values = args(d)
            fields = [["type", lit(identifier(d["class"]))]]
            if values:
                fields.append(["message", values[0]])
            if len(values) > 1:
                fields.append(["arguments", ["list", values[1:]]])
            return ["raise", ["object", fields]]
        return ["raise", expr(target)]
    raise Native(kind)


def block(c):
    result = []
    for stmt in c.get("stmts", []):
        t = stmt["type"]
        d = stmt.get("children", {})
        if t == "Stmt_Nop":
            continue
        if t == "Stmt_Return":
            result.append(["return", expr(d["expr"]) if "expr" in d else lit(None)])
        elif t == "Stmt_Expression":
            value = d["expr"]
            if value["type"] in ("Expr_PostInc", "Expr_PostDec", "Expr_PreInc", "Expr_PreDec"):
                op = "+" if value["type"].endswith("Inc") else "-"
                result.append(["eval", assignment(value["children"]["var"], lit(1), op)])
            else:
                result.append(["eval", expr(value)])
        elif t == "Stmt_If":
            rest = block(d.get("else", {}).get("children", {}))
            for alt in reversed(d.get("elseifs", [])):
                a = alt["children"]
                rest = [["if", expr(a["cond"]), block(a), rest]]
            result.append(["if", expr(d["cond"]), block(d), rest])
        elif t == "Stmt_Foreach" and not d["byRef"]:
            result.append(
                [
                    "each",
                    variable(d["valueVar"]),
                    expr(d["expr"]),
                    block(d),
                    variable(d["keyVar"]) if "keyVar" in d else None,
                ]
            )
        elif t == "Stmt_While":
            result.append(["while", expr(d["cond"]), block(d)])
        elif t in ("Stmt_Break", "Stmt_Continue") and "num" not in d:
            result.append([t[5:].lower()])
        elif t == "Stmt_TryCatch":
            handlers = []
            for catch in d.get("catches", []):
                a = catch["children"]
                handlers.append(
                    [[identifier(x) for x in a["types"]], variable(a["var"]) if "var" in a else None, block(a)]
                )
            result.append(["try", block(d), handlers, block(d.get("finally", {}).get("children", {}))])
        else:
            raise Native(t)
    return result


def lower(node, proc):
    c = node["children"]
    if c.get("byRef"):
        raise Native("returned reference")
    params = []
    body = []
    constructor = proc["symbol"].lower().endswith("::__construct")
    for item in c.get("params", []):
        a = item["children"]
        if a["byRef"] or a["variadic"]:
            raise Native("reference or variadic parameter")
        key = variable(a["var"])
        params.append(key)
        if constructor and a.get("flags"):
            body.append(["eval", ["write", "this", [lit(key)], ["local", key]]])
    body.extend(block(c))

    def materialize(x):
        if not isinstance(x, list):
            return x
        if len(x) == 2 and x[0] == "@magic":
            owner, _, method = proc["symbol"].rpartition("::")
            if x[1] == "Scalar_MagicConst_Class":
                return lit(owner)
            if owner and x[1] == "Scalar_MagicConst_Function":
                return lit(method)
            return lit(proc["symbol"])
        return [materialize(y) for y in x]

    body = materialize(body)
    if not body:
        raise Native("empty declaration")
    out = {**proc, "params": params, "body": body, "projection": "effects/1"}
    if c.get("stmts") and not constructor and not proc["symbol"].split("::")[-1].startswith("__"):
        result_type = c.get("returnType", {}).get("children", {}).get("name", "")
        out["start"] = c["stmts"][0]["range"][0]
        if result_type not in ("void", "never"):
            out["offset"] = out["start"]
        out["void"] = result_type == "void"
    out.pop("hostReason", None)
    return out


def upgrade(tree, lookup, procedures, walk):
    for n in walk(tree):
        if n["type"] not in ("Stmt_ClassMethod", "Stmt_Function"):
            continue
        key = lookup.get(tuple(n["range"]))
        if key is not None and "body" not in procedures[key]:
            try:
                procedures[key] = lower(n, procedures[key])
            except Native as exc:
                procedures[key] = {**procedures[key], "hostReason": str(exc)}
