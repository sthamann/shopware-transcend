"""Bounded OpenAI compiler pass. A model has no authority over the source, verifier or runtime."""

import copy
import re
from collections import Counter

from . import openai_api, witness
from .lower import syntax
from .package import encode, sha

DEFAULT_MODEL = "gpt-5.4-mini"
ALLOWED = {"cart.totals": {"fee", "discount"}, "cart.check": {"reject", "date"}}
WOO = {"woocommerce_cart_calculate_fees": "cart.totals", "woocommerce_check_cart_items": "cart.check"}
SAFE_CONSTANTS = {
    "yes",
    "no",
    "enabled",
    "threshold",
    "amount",
    "fee",
    "percent",
    "mode",
    "block",
    "surcharge",
    "quantity",
    "price",
    "tax",
    "date",
    "today",
    "error",
    "DOING_AJAX",
    "markAsTopseller",
}
PRIVATE = re.compile(
    r"(?i)(password|passwd|secret|access_?token|api_?key|private_?key|authorization|client_?token|sk-[a-zA-Z0-9_-]{10}|[a-zA-Z0-9_]{48})"
)


def location(m):
    return (
        {k: m[k] for k in ("file", "class", "method", "line")}
        if "method" in m
        else {"file": m["file"], "class": m["class"], "method": m["name"], "line": m["line"]}
    )


def identify(method, ast, descriptor):
    places = set()
    if descriptor["platform"] == "woocommerce":
        for h in ast.get("hooks", []):
            if h["callback"] == method["name"] and h["name"] in WOO:
                places.add(WOO[h["name"]])
    for h in descriptor["hooks"]:
        if h["place"] not in ALLOWED:
            continue
        kind = (h["kind"], method["name"])
        if (
            descriptor["platform"] == "magento2"
            and h.get("class") == method["class"]
            and kind in (("total", "collect"), ("observer", "execute"))
        ):
            places.add(h["place"])
        if (
            descriptor["platform"] == "shopware-plugin"
            and h.get("name") == method["class"]
            and kind in (("cart-processor", "process"), ("cart-validator", "validate"))
        ):
            places.add(h["place"])
    return next(iter(places)) if len(places) == 1 else None


def view(method, options):
    """Literal aliases are local to each method. Never send the original file, paths or string table."""
    body = method.get("view")
    if not body or len(body.encode()) > 7500 or PRIVATE.search(body + method["name"] + method["class"]):
        return None
    facts = {}
    for token, value in (method["literals"] or {}).items():
        if value in SAFE_CONSTANTS:
            facts[token] = value
        if PRIVATE.search(value):
            continue
        key = value.rsplit(".config.", 1)[-1]
        default = options.get(key)
        if isinstance(default, (int, float, bool, str)) and re.fullmatch(
            r"(?:[0-9]{1,8}(?:\.\d{1,4})?|true|false|yes|no|block|surcharge)", str(default), re.IGNORECASE
        ):
            facts[token] = {"setting": str(default)}
    return {"body": body, "public_constants": facts}


def money_view(method):
    """Supply units and control flow without exposing strings or verifier outcomes."""
    names = {}
    handles = {v: k for k, v in (method["literals"] or {}).items() if re.fullmatch(r"S[0-9]+", k)}

    def local(value):
        return names.setdefault(value, f"V{len(names)}")

    def expression(e):
        op, *args = e
        if op == "var":
            return ["read", local(args[0])]
        if op == "amount" and type(args[0]) is int:
            return ["cents", args[0]]
        if op not in ("net", "tax", "+", "-", "<", ">", "<=", ">=", "&&", "||", "not"):
            raise ValueError("unrecognized operation")
        return [op, *(expression(a) for a in args)]

    def statements(block):
        result = []
        for op, *args in block:
            if op == "set":
                result.append(["set", local(args[0]), expression(args[1])])
            elif op == "if":
                result.append(["if", expression(args[0]), statements(args[1]), statements(args[2])])
            elif op == "return":
                result.append(["return"])
            elif op == "fee" and args[0] in handles and args[2] in ("goods", "none"):
                result.append(["fee", handles[args[0]], expression(args[1]), args[2]])
            else:
                raise ValueError("unrecognized statement")
        return result

    return statements(method["witness"])


def inventory(files, descriptor, options, rows):
    ast = syntax(files, inspect=True)
    by_name = Counter(m["name"] for m in ast["methods"])
    fields = [
        f["key"]
        for f in descriptor.get("checkoutFields", [])
        if f.get("type") == "date"
        and re.fullmatch(r"[a-z][a-z0-9_]{0,47}", f["key"])
        and not PRIVATE.search(f["key"])
    ]
    methods = {}
    for idx, m in enumerate(ast["methods"]):
        safe = view(m, options)
        if safe is None:
            continue
        place = identify(m, ast, descriptor)
        if descriptor["platform"] == "woocommerce" and by_name[m["name"]] != 1:
            place = None
        if descriptor["platform"] == "woocommerce":
            hooks = [h for h in ast["hooks"] if h["callback"] == m["name"] and h["name"] in WOO]
            if (
                not m.get("global")
                or len(hooks) != 1
                or not hooks[0]["direct"]
                or hooks[0]["file"] != m["file"]
                or ast["errors"]
            ):
                m["witness"] = None
        if m.get("witness") and place == "cart.totals" and descriptor["platform"] == "woocommerce":
            try:
                safe["money_flow"] = money_view(m)
            except ValueError:
                pass
        previous = [r for r in rows if location(r["evidence"]) == location(m)]
        key = f"M{idx}"
        methods[key] = {
            "source": m,
            "view": safe,
            "place": place,
            "previous": previous,
            "name": m["class"].split("\\")[-1] + "::" + m["name"],
            "fields": fields,
        }
    # Stable unseen entry points first, then cross-check existing candidates.
    targets = sorted((k for k, m in methods.items() if m["place"]), key=lambda k: bool(methods[k]["previous"]))
    digest = sha(
        encode(
            {
                "source": {k: sha(v) for k, v in files.items()},
                "settings": options,
                "platform": descriptor["platform"],
                "owner": descriptor["id"],
            }
        )
    )
    return methods, targets, digest, len(ast["methods"]) - len(methods)


def references(data, fingerprint, targets):
    if data is None:
        return {}
    if (
        not isinstance(data, dict)
        or data.get("fingerprint") != fingerprint
        or not isinstance(data.get("cases"), dict)
    ):
        raise ValueError("reference belongs to another source or configuration")
    for key, cases in data["cases"].items():
        if key not in targets or not isinstance(cases, list) or not 4 <= len(cases) <= 256:
            raise ValueError("expected 4..256 reference cases for an eligible entry")
        seen = set()
        for c in cases:
            if (
                not isinstance(c, dict)
                or set(c) != {"request", "expected", "holdout"}
                or type(c["holdout"]) is not bool
            ):
                raise ValueError("invalid reference")
            if (
                not isinstance(c["request"], dict)
                or set(c["request"]) - {"items", "checkout"}
                or not isinstance(c["request"].get("items"), list)
            ):
                raise ValueError("expected only items and optional checkout")
            if (
                not isinstance(c["expected"], dict)
                or set(c["expected"]) != {"effects", "errors", "order_fields"}
                or not isinstance(c["expected"]["effects"], list)
                or not all(isinstance(e, dict) for e in c["expected"]["effects"])
                or not isinstance(c["expected"]["errors"], list)
                or not isinstance(c["expected"]["order_fields"], dict)
            ):
                raise ValueError("expected effects, errors and order_fields")
            payload = encode(c["request"])
            if payload in seen or len(payload) > 16384:
                raise ValueError("duplicate or oversized reference")
            seen.add(payload)
        for group in (True, False):
            if len({encode(c["expected"]) for c in cases if c["holdout"] == group}) < 2:
                raise ValueError("use distinct outcomes in both public and held-out examples")
    return data["cases"]


def candidate(step, entry, owner, mid):
    rows = []
    for i, decision in enumerate(step["decisions"]):
        e = decision["emit"].copy()
        if e["op"] not in ALLOWED[entry["place"]]:
            raise ValueError("operation outside registered hook")
        if e["op"] == "date" and e["key"] not in entry["fields"]:
            raise ValueError("undeclared date field")
        if e["op"] == "fee":
            e["purpose"] = "subtotal"
        for k in ("label", "message"):
            if k not in e:
                continue
            val = e[k]
            if val == "original":
                labels = entry["displays"].get(e["op"], set())
                if len(labels) != 1:
                    raise ValueError("no unambiguous original label")
                val = next(iter(labels))
            elif re.fullmatch("S[0-9]+", val):
                if e["op"] != "fee" or not re.search(r"->add_fee\(\s*'" + val + "'", entry["view"]["body"]):
                    raise ValueError("only a direct fee label handle or original is supported")
                val = entry["source"]["literals"][val]
            if (
                not val.strip()
                or len(val.encode()) > 180
                or PRIVATE.search(val)
                or re.search(r"[\x00-\x1f<>]", val)
            ):
                raise ValueError("unsafe display string")
            e[k] = val
        when = [[c["field"], c["op"], c["value"]] for c in decision["when"]]
        rid = f"{owner}.ai.{mid}.{i + 1}"
        rows.append({"owner": owner, "id": rid, "when": when, "emit": e})
    if not rows:
        raise ValueError("missing decisions")
    return rows


def payload(descriptor, entry, mid, methods, opened):
    # Limit the index and prefer helpers from the same class or file.
    src = entry["source"]
    ordered = sorted(
        methods,
        key=lambda k: (
            k != mid,
            methods[k]["source"]["class"] != src["class"],
            methods[k]["source"]["file"] != src["file"],
        ),
    )
    return {
        "platform": descriptor["platform"],
        "entry": mid,
        "hook": entry["place"],
        "original_display_available_for": sorted(k for k, v in entry["displays"].items() if len(v) == 1),
        "date_keys": entry["fields"],
        "profile": "EUR, before discounts. All monetary predicates and effects use integer cents.",
        "catalogue": {k: methods[k]["name"][:110] for k in ordered[:80]},
        "opened": {k: methods[k]["view"] for k in opened},
    }


def compile_entry(client, descriptor, methods, mid, examples, rounds):
    entry = methods[mid]
    m = entry["source"]
    event = {"entry": mid, "location": location(m), "status": "budget", "attempts": []}
    previous = [r["rule"] for r in entry["previous"]]
    # Import the display policy from public reference cases. Holdouts are never consulted here.
    entry["displays"] = {}
    displays = [r["emit"] for r in previous] + [
        e for c in examples if not c["holdout"] for e in c["expected"]["effects"]
    ]
    for e in displays:
        if e.get("op") in ("discount", "fee", "reject"):
            v = e.get("label", e.get("message"))
            if isinstance(v, str):
                entry["displays"].setdefault(e["op"], set()).add(v)
    opened = [mid]
    hint = None
    for _ in range(rounds):
        if client.calls >= client.limit:
            break
        prompt = payload(descriptor, entry, mid, methods, opened)
        if hint:
            prompt["repair"] = hint
        record = {"input": sha(encode(prompt)), "context": list(opened)}
        event["attempts"].append(record)
        try:
            step = client.ask(prompt)
            openai_api.validate(step)
            action = step["action"]
            record["action"] = action
            text = step["explanation"]
            event["explanation"] = "[redacted]" if PRIVATE.search(text) else text[:500]
            if action != "propose" and step["decisions"]:
                raise ValueError("unexpected decisions")
            if action == "abstain":
                event["status"] = "abstained"
                break
            if action == "inspect":
                ids = step["methods"]
                if (
                    not ids
                    or any(k not in prompt["catalogue"] or k in opened for k in ids)
                    or len(opened) + len(ids) > 8
                ):
                    raise ValueError("request new catalogue IDs only, at most eight methods total")
                opened.extend(dict.fromkeys(ids))
                hint = None
                event["status"] = "context_only"
                continue
            if step["methods"]:
                raise ValueError("propose cannot request methods")
            rules = candidate(step, entry, descriptor["id"], mid)
            program = (
                m["witness"]
                if descriptor["platform"] == "woocommerce" and entry["place"] == "cart.totals"
                else None
            )
            status, n, hint = witness.evaluate(rules, previous, program, examples)
            record.update(outcome=status, cases=n, proposal=sha(encode(rules)))
            event.update(status=status, cases=n)
            if status == "mismatch":
                hint["previous_decisions"] = step["decisions"]
                continue
            if status == "holdout_failed":
                break
            if status in ("proposal", "insufficient_coverage"):
                event["proposal"] = rules
                break
            if status == "agreement":
                break
            if status not in {"source", "reference", "source+reference"}:
                raise ValueError("unknown verification status")
            event["status"] = "verified_cases"
            evidence = dict(
                location(m),
                status="tested",
                provider="openai",
                model=client.model,
                verifier=status,
                cases=n,
                entry=mid,
            )
            return event, [{"rule": r, "evidence": dict(evidence)} for r in rules]
        except openai_api.ApiFailure:
            raise
        except ValueError as ex:
            # Only local, static validation messages are suitable feedback.
            event["status"] = "invalid"
            record["outcome"] = "invalid"
            record["reason"] = str(ex)[:160]
            hint = {"message": str(ex)[:160]}
    return event, []


def assist(
    files, descriptor, options, rows, *, client=None, reference=None, targets=None, rounds=3, preview=False
):
    if not 1 <= rounds <= 6:
        raise ValueError("use 1..6 steps per target")
    if client:
        client.check_sources(files)
    methods, eligible, fingerprint, excluded = inventory(files, descriptor, options, rows)
    if targets and not set(targets) <= set(eligible):
        raise ValueError("unknown or ineligible entry, inspect ai-preview")
    selected = list(dict.fromkeys(targets or eligible))
    if preview:
        return {
            "fingerprint": fingerprint,
            "eligible": eligible,
            "excluded": excluded,
            "platform": descriptor["platform"],
            "methods": {
                k: dict(m["view"], name=m["name"], hook=m["place"], date_keys=m["fields"])
                for k, m in methods.items()
            },
        }
    refs = references(reference, fingerprint, eligible)
    output = copy.deepcopy(rows)
    report = {
        "schema": "transcend.ai/1",
        "model": client.model,
        "fingerprint": fingerprint,
        "eligible": len(eligible),
        "excluded": excluded,
        "entries": [],
        "selected": len(selected),
        "reference": sha(encode(reference)) if reference else None,
    }
    for mid in selected:
        if client.calls >= client.limit:
            break
        event, admitted = compile_entry(client, descriptor, methods, mid, refs.get(mid, []), rounds)
        report["entries"].append(event)
        if admitted:
            indexes = [i for i, r in enumerate(output) if location(r["evidence"]) == event["location"]]
            if indexes:
                if indexes != list(range(indexes[0], indexes[-1] + 1)):
                    raise ValueError("ambiguous rule order")
                output[indexes[0] : indexes[-1] + 1] = admitted
            else:
                output.extend(admitted)
    report.update(calls=client.calls, usage=client.usage, unvisited=len(selected) - len(report["entries"]))
    return output, report
