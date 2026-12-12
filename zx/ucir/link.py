"""Link a reviewed slice, never silently install a subset of a legacy package."""

import json
import re
import subprocess
import tempfile
from pathlib import Path

from .. import source
from .package import encode, sha, unpack

HERE = Path(__file__).parent
ROOT = HERE.parents[1]


def binary():
    for profile in ("release", "debug"):
        exe = ROOT / "runtime" / "target" / profile / "transcend"
        if exe.exists():
            return exe
    raise ValueError("build runtime/Cargo.toml first")


def contract(plan):
    names = [r["id"] for r in plan["rules"]]
    amounts = [r["emit"]["bps"] for r in plan["rules"] if r["emit"]["op"] == "discount"]
    fields = [r["emit"]["key"] for r in plan["rules"] if r["emit"]["op"] == "date"]
    return f"""-- Concrete linked values. No theorem about equivalence to arbitrary PHP.
-- Plan SHA256 {sha(encode(plan))}
def ruleIds : List String := {json.dumps(names)}
def discountRates : List Nat := {json.dumps(amounts)}
def checkoutWrites : List String := {json.dumps(fields)}
theorem stableIds : ruleIds.Nodup := by decide
theorem singleWriter : checkoutWrites.Nodup := by decide
theorem discountBounds : discountRates.all (fun n => decide (0 < n ∧ n ≤ 10000)) = true := by decide
""".encode()


def adapter(plan):
    files = {
        f.relative_to(HERE / "adapter").as_posix(): f.read_bytes()
        for f in (HERE / "adapter").rglob("*")
        if f.is_file() and f.name != ".DS_Store"
    }
    files["src/Fields.php"] = (HERE.parent / "portkit/Fields.php").read_bytes()
    files["src/Resources/plan.json"] = encode(plan)
    fields, inputs, mail, properties, required = [], [], [], {}, []
    for r in plan["rules"]:
        op = r["emit"]
        if op["op"] != "date":
            continue
        key = op["key"]
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", key):
            raise ValueError("unsupported Shopware field key")
        name = "zx_checkout_portable__" + key
        fields.append(
            {"set": "zx_checkout_portable", "key": key, "name": name, "type": "date", "ports": [r["owner"]]}
        )
        label = key.replace("_", " ").capitalize()
        req = " required" if op["required"] else ""
        if req:
            required.append(key)
        inputs.append(
            f'<label class="form-label" for="ucir_{key}">{label}</label>\n'
            f'<input class="form-control" id="ucir_{key}" form="confirmOrderForm" name="ucir[{key}]"'
            f' type="date" min="{{{{ "+{op["lead"]} days"|date("Y-m-d","UTC") }}}}"{req}>'
        )
        mail.append(
            "{% if order.customFields."
            + name
            + " is defined and order.customFields."
            + name
            + " %}"
            + label
            + ": {{ order.customFields."
            + name
            + "|slice(0, 10) }}{% endif %}"
        )
        properties[key] = {
            "type": "string",
            "format": "date",
            "description": label,
            "x-leadDays": op["lead"],
            "x-weekdaysOnly": op["weekdays_only"],
        }
    files["src/Resources/fields.json"] = encode(fields)
    if fields:
        files["src/Resources/views/storefront/page/checkout/confirm/index.html.twig"] = (
            "{% sw_extends '@Storefront/storefront/page/checkout/confirm/index.html.twig' %}\n"
            "{% block page_checkout_confirm_payment_shipping %}\n{{ parent() }}\n"
            + "\n".join(inputs)
            + "\n{% endblock %}\n"
        ).encode()
    for locale, message in (
        ("en-GB", "Check your cart or contact the shop before ordering."),
        ("de-DE", "Bitte prüfe deinen Warenkorb oder kontaktiere den Shop."),
    ):
        files[f"src/Resources/snippet/{locale}/storefront.{locale}.json"] = encode(
            {"checkout": {"zx-ucir": message}}
        )
    return {
        "ZxPortable.zip": source.zip_bytes(files, "ZxPortable"),
        "order-mail.twig": ("\n".join(mail) + "\n").encode(),
        "checkout.tool.json": encode(
            {
                "name": "validate_checkout",
                "description": "Check the selected checkout fields",
                "inputSchema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": properties,
                    "required": required,
                },
            }
        ),
    }


def build(packages, tenant, policy, key=None, edits=None):
    reports, rules, by_id, owners, known_edits = [], [], {}, set(), set()
    for blob in packages:
        doc, _, _ = unpack(blob, key)
        owner = doc["source"]["id"]
        if owner in owners:
            raise ValueError("duplicate extension " + owner)
        owners.add(owner)
        reports.append(
            {
                "id": owner,
                "sha256": sha(blob),
                "platform": doc["source"]["platform"],
                "coverage": doc["coverage"],
                "diagnostics": doc["diagnostics"],
                "surfaces": doc["surfaces"],
                "sourceHooks": doc["source"]["hooks"],
                "gaps": doc["source"]["notCarried"],
                "files": len(doc["files"]),
                "compatibility": doc["compatibility"],
                **({"assistant": doc["assistant"]} if "assistant" in doc else {}),
            }
        )
        for row in doc["behavior"]:
            r = row["rule"]
            if r["owner"] != owner:
                raise ValueError("owner mismatch")
            by_id[r["id"]] = row["evidence"]
            edit = (edits or {}).get(r["id"], {})
            known_edits.add(r["id"])
            if edit:
                allowed = {"net", "bps", "lead", "required", "weekdays_only", "label", "exclude_topsellers"}
                if not set(edit) <= allowed.intersection(r["emit"]):
                    raise ValueError("unsupported edit")
                r["emit"].update(edit)
                by_id[r["id"]]["edited"] = True
                if by_id[r["id"]].get("provider"):
                    by_id[r["id"]]["status"] = "edited, retest required"
            rules.append(r)
    if set(edits or {}) - known_edits:
        raise ValueError("unknown rule in edits")
    if not rules:
        raise ValueError("no portable decisions; use the existing host or app projection")
    plan = {"schema": "transcend.plan/1", "tenant": tenant, "currency": "EUR", "policy": policy, "rules": rules}
    raw = encode(plan)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d, "plan.json")
        path.write_bytes(raw)
        digest = subprocess.check_output([binary(), "check", path], text=True, timeout=60).strip()
        if digest != sha(raw):
            raise ValueError("runtime plan mismatch")
    groups = {}
    for r in rules:
        if "purpose" in r["emit"]:
            groups.setdefault(r["emit"]["purpose"], []).append(r["id"])
    report = {
        "plan": digest,
        "packages": reports,
        "evidence": by_id,
        "potentialOverlaps": {k: v for k, v in groups.items() if len(v) > 1},
        "reads": sorted({f for r in rules for f, _, _ in r["when"]}),
        "scope": "selected decisions only",
        "policy": policy,
    }
    ui = (
        (HERE / "studio.html")
        .read_text()
        .replace("/*DATA*/null", json.dumps([plan, report]).replace("<", "\\u003c"))
    )
    return {
        "plan.json": raw,
        "report.json": encode(report),
        "Plan.lean": contract(plan),
        "studio.html": ui.encode(),
        **adapter(plan),
    }
