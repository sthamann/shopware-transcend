"""Conservative, review-only lowering of PHP syntax into portable decisions.

Candidate selection never authorizes execution. The target profile is deliberately
narrower than the source languages. Unknown functions stay in the source archive.
"""

import base64
import json
import re
import subprocess
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET

from .. import logic


def cents(value):
    n = Decimal(str(value)) * 100
    if not n.is_finite() or n != int(n) or not 0 <= n <= 10**12:
        raise ValueError("outside the two decimal profile")
    return int(n)


def syntax(files, *, inspect=False):
    inputs = {
        k: base64.b64encode(v).decode()
        for k, v in files.items()
        if k.endswith(".php") and not re.search(r"(^|/)(vendor|tests?|node_modules)/", k)
    }
    if not inputs:
        return {"methods": [], "errors": {}}
    if not logic.analyzer_ready():
        raise ValueError("run composer install --working-dir=zx/analyzer first")
    return json.loads(
        subprocess.check_output(
            [logic.php_binary(), "-d", "memory_limit=512M", str(Path(logic.ANALYZER) / "portable.php")]
            + (["--inspect"] if inspect else []),
            input=json.dumps(inputs).encode(),
            timeout=120,
        )
    )


def settings(files, platform, descriptor):
    cards = platform.surfaces(files) or descriptor["settings"]
    if platform.key.startswith("shopware"):
        for path, data in files.items():
            if path.endswith("Resources/config/config.xml"):
                for card in ET.fromstring(data).findall("card"):
                    fields = [
                        {
                            "key": f.findtext("name"),
                            "type": f.get("type", "text"),
                            "label": f.findtext("label"),
                            "default": f.findtext("defaultValue"),
                        }
                        for f in card.findall("input-field")
                        if f.findtext("name")
                    ]
                    cards.append({"kind": "settings", "title": card.findtext("title"), "fields": fields})
    return cards


def extract(files, descriptor, cards, overrides):
    """Match normalized statement/call shapes, never package names or file hashes."""
    ast = syntax(files)
    methods = ast["methods"]
    platform = descriptor["platform"]
    owner = descriptor["id"]
    hooks = descriptor["hooks"]
    options = {f["key"]: f.get("default") for c in cards for f in c.get("fields", [])}
    options.update(overrides)
    results, notes = [], []
    for path, error in (ast["errors"] or {}).items():
        notes.append(f"{path}: {error}")

    def emit(m, when, op, **args):
        rid = f"{owner}.{op}.{len(results) + 1}"
        results.append(
            {
                "rule": {"id": rid, "owner": owner, "when": when, "emit": {"op": op, **args}},
                "evidence": {
                    "file": m["file"],
                    "line": m["line"],
                    "method": m["name"],
                    "class": m["class"],
                    "status": "review",
                },
            }
        )

    def option(key, fallback):
        return options.get(key, fallback)

    def enabled(v):
        return str(v).lower() in ("1", "yes", "true", "on")

    for m in methods:
        body = re.sub(r"/\*.*?\*/|//[^\n]*", "", m["body"], flags=re.DOTALL).replace("\\", "")
        body = " ".join(body.split())
        calls = m["calls"]
        names = {c["name"] for c in calls}
        if platform == "woocommerce":
            callbacks = {h["name"] for h in ast.get("hooks", []) if h["callback"] == m["name"]}
            args = [c["args"] for c in calls if c["name"] == "get_option"]
            for arg in args:
                if len(arg) == 2 and isinstance(arg[0], str):
                    options.setdefault(arg[0], arg[1])
            if "get_fees" in names and "get_total" in names:
                notes.append(f"{m['file']}:{m['line']} reads all fees, including other extensions")
            # Simple callbacks including free functions. Match the entire body.
            direct = re.fullmatch(
                r"if \((\$\w+)->get_subtotal\(\) (<|<=) ([0-9.]+)\) \{ \1->add_fee\('([^']+)', ([0-9.]+)(?:, (true|false))?\); \}",
                body,
            )
            if direct and "woocommerce_cart_calculate_fees" in callbacks:
                _, cmp, limit, label, amount, taxable = direct.groups()
                emit(
                    m,
                    [["net", "lt" if cmp == "<" else "le", cents(limit)]],
                    "fee",
                    net=cents(amount),
                    purpose="subtotal",
                    tax="goods" if taxable == "true" else "none",
                    label=label,
                )
            fee = re.search(r"->add_fee\(\$\w+, (\$\w+), (true|false)\);$", body)
            cond = re.search(r"if \((\$\w+) >= (\$\w+) \|\| (\$\w+) <= 0\) \{ return; \}", body)
            if (
                "woocommerce_cart_calculate_fees" in callbacks
                and fee
                and cond
                and fee[1] == cond[3]
                and body.count("if (") == 4
                and len(args) == 4
            ):
                bindings = dict(re.findall(r"(\$\w+) = \(float\) get_option\('([^']+)', [0-9.]+\);", body))
                total = re.search(
                    re.escape(cond[1])
                    + r" = \(float\) (\$\w+)->get_subtotal\(\)( \+ \(float\) \1->get_subtotal_tax\(\))?;",
                    body,
                )
                if (
                    total
                    and cond[2] in bindings
                    and fee[1] in bindings
                    and enabled(option(args[0][0], "yes"))
                    and "'yes' !== get_option(" in body
                    and "->is_empty()" in body
                ):
                    amount = cents(options[bindings[fee[1]]])
                    if amount:
                        emit(
                            m,
                            [["gross" if total[2] else "net", "lt", cents(options[bindings[cond[2]]])]],
                            "fee",
                            net=amount,
                            tax="goods" if fee[2] == "true" else "none",
                            purpose="subtotal",
                            label=option(args[-1][0], "") or "Small order fee",
                        )
            if (
                "woocommerce_check_cart_items" in callbacks
                and "wc_add_notice" in names
                and len(args) == 1
                and "absint(get_option(" in body
                and re.search(r"\['quantity'\] > \$\w+\)", body)
                and "'error'" in body
                and body.count("if (") == 2
            ):
                limit = abs(int(options[args[0][0]]))
                if limit:
                    emit(m, [["max_quantity", "gt", limit]], "reject", message=f"Maximum per line: {limit}")
        elif platform == "magento2":
            if m["name"] == "collect" and any(
                h.get("class") == m["class"] and h["kind"] == "total" for h in hooks
            ):
                guard = re.search(r"->(\w+)\(\) !== '([^']+)' \|\| !\$this->\w+->(\w+)\(\$\w+\)", body)
                price = re.search(r"->round\(\$this->\w+->(\w+)\(\)\)", body)
                if not (
                    guard
                    and price
                    and {"setTotalAmount", "setBaseTotalAmount"} <= names
                    and body.count("if (") == 1
                ):
                    continue
                helpers = [x for x in methods if x["name"] == guard[3]]
                if len(helpers) != 1:
                    continue
                below = re.fullmatch(
                    r"return \$this->(\w+)\(\) && \$\w+->getAllVisibleItems\(\) && \(float\) \$\w+->(getBaseSubtotal|getSubtotalInclTax)\(\) < \$this->(\w+)\(\);",
                    helpers[0]["body"],
                )
                if not below:
                    continue
                keys = {}
                for helper in methods:
                    if helper["class"] == helpers[0]["class"]:
                        key = re.search(r"self::\w+ \. '(\w+)'", helper["body"])
                        if key:
                            keys[helper["name"]] = key[1]
                if not all(keys.get(k) in options for k in (below[1], below[3], price[1], guard[1])):
                    continue
                if (
                    enabled(options[keys[below[1]]])
                    and options[keys[guard[1]]] == guard[2]
                    and cents(options[keys[price[1]]])
                ):
                    emit(
                        m,
                        [
                            [
                                "net" if below[2] == "getBaseSubtotal" else "gross",
                                "lt",
                                cents(options[keys[below[3]]]),
                            ]
                        ],
                        "fee",
                        net=cents(options[keys[price[1]]]),
                        tax="none",
                        purpose="subtotal",
                        label="Minimum order surcharge",
                    )
            if m["name"] == "execute" and any(
                h.get("class") == m["class"] and h["place"] == "cart.check" for h in hooks
            ):
                for field in descriptor.get("checkoutFields", []):
                    key = field["key"]
                    if (
                        field["type"] == "date"
                        and f"getData('{key}')" in body
                        and f"setData('{key}'," in body
                        and re.search(r"strtotime\(\$\w+\) < strtotime\('today'\)", body)
                        and body.count("if (") == 1
                    ):
                        emit(m, [], "date", key=key, required=False, lead=0, weekdays_only=False)
        elif (
            platform == "shopware-plugin"
            and m["name"] == "process"
            and any(h["name"] == m["class"] and h["kind"] == "cart-processor" for h in hooks)
        ):
            vals = {
                var: option(key, default)
                for var, key, default in re.findall(
                    r"(\$\w+) = \$this->\w+->getFloat\('[^']+\.config\.(\w+)', .*?\) \?: ([0-9.]+);", body
                )
            }
            cond = re.search(r"->getPrices\(\)->sum\(\)->getTotalPrice\(\) < (\$\w+)\) \{ return; \}", body)
            pct = re.search(r"->calculate\(-(\$\w+), \$\w+->getPrices\(\),", body)
            collector = next(
                (x["body"] for x in methods if x["class"] == m["class"] and x["name"] == "collect"), ""
            )
            flag = re.search(r"getBool\('[^']+\.config\.(\w+)'", collector)
            if (
                cond
                and pct
                and cond[1] in vals
                and pct[1] in vals
                and "filterGoods()" in body
                and body.count("if (") == 2
                and "markAsTopseller" in collector
                and flag
                and "!in_array(" in body
                and "PercentagePriceDefinition(-" in body
            ):
                emit(
                    m,
                    [["gross", "ge", cents(vals[cond[1]])]],
                    "discount",
                    bps=cents(vals[pct[1]]),
                    exclude_topsellers=enabled(option(flag[1], True)),
                    label="Volume discount",
                )
    return results, notes, options
