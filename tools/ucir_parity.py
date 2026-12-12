"""Recompute the PHP references and compare the automatically lowered Rust plan."""

import json
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from zx.ucir import link, package


def run(*cmd, stdin="", cwd=None):
    return subprocess.run(cmd, input=stdin, text=True, stdout=subprocess.PIPE, check=True, cwd=cwd).stdout


def lines(carts):
    return "".join(json.dumps(c) + "\n" for c in carts)


def probe(zx):
    prices = sorted(
        set(
            [
                1,
                100,
                999,
                1999,
                3000,
                4000,
                4998,
                4999,
                5000,
                5001,
                5002,
                5499,
                5500,
                5501,
                5948,
                5949,
                5950,
                5951,
                5952,
                6000,
                9998,
                9999,
                10000,
                10001,
                10002,
                11998,
                12000,
                50001,
            ]
            + list(range(123, 15000, 373))
        )
    )
    carts = [
        {"currency": "EUR", "goods_gross": g, "base_subtotal_net": (g * 100 + 59) // 119, "eligible_count": k}
        for g in prices
        for k in (0, 1)
    ]
    sw = list(
        map(json.loads, run("php", ROOT / "tests/ucir/shopware_probe.php", zx, stdin=lines(carts)).splitlines())
    )
    assert len(sw) == len(carts)
    cases = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        run(
            sys.executable,
            "-B",
            "-m",
            "zx",
            "bundle",
            "tests/fixtures/woocommerce/wc-smart-fees",
            "tests/fixtures/magento/Acme_MinimumOrder",
            "-o",
            tmp,
            "--name",
            "LabCart",
            cwd=zx,
        )
        settings = tmp / "settings.json"
        settings.write_text(
            json.dumps(
                {
                    "x1Active": True,
                    "x2Active": True,
                    "x2Mode": "surcharge",
                    "x2Amount": 50,
                    "x2Fee": 4.95,
                    "x2Enabled": True,
                }
            )
        )
        for c, d in zip(carts, sw):
            g, n = c["goods_gross"] / 100, c["base_subtotal_net"] / 100
            t = round(g - n, 2)
            overlay = tmp / "overlay.json"
            overlay.write_text(
                json.dumps(
                    {
                        "items": [
                            {"price": n, "priceInclTax": g, "rowTotal": n, "rowTotalInclTax": g, "taxAmount": t}
                        ],
                        "totals": {
                            "subtotal": n,
                            "subtotalInclTax": g,
                            "grand": round(g + 4.99, 2),
                            "tax": round(t + 0.8, 2),
                            "taxes": {"19": t},
                        },
                    }
                )
            )
            port = json.loads(run("php", zx / "zx/portkit/tests/ports.php", tmp / "LabCart", settings, overlay))[
                "small"
            ]
            proposals = []
            for item in port["lines"]:
                amount = int(Decimal(str(item["amount"])) * 100)
                if amount:  # Bridge.php skips zero lines
                    proposals.append({"owner": item["port"], "op": "fee", "net": amount, "tax": item["tax"]})
            if d:
                assert d["items"] == ["p1"]
                proposals.append({"owner": "ZxCartRule", "op": "discount", "bps": d["bps"], "items": ["p1"]})
            cases.append(
                {
                    "cart": c,
                    "expected": proposals,
                    "woo_order_meta": port["order"]["wc-smart-fees"]["data"]["_wcsf_fee_paid"],
                }
            )
    return {"commit": run("git", "rev-parse", "HEAD", cwd=zx).strip(), "cases": cases}


def main():
    if not __debug__:
        raise RuntimeError("run without -O")
    blobs = [
        package.capsule(ROOT / "tests/fixtures" / name)
        for name in ("woocommerce/wc-smart-fees", "magento/Acme_MinimumOrder", "ZxCartRule")
    ]
    dist = link.build(blobs, "lab", "stack")
    cases = probe(ROOT)["cases"]
    requests = [
        {
            "currency": "EUR",
            "tenant": "lab",
            "revision": str(i),
            "items": [
                {
                    "id": "p1",
                    "gross": c["cart"]["goods_gross"],
                    "net": c["cart"]["base_subtotal_net"],
                    "qty": 1,
                    "topseller": not c["cart"]["eligible_count"],
                }
            ],
        }
        for i, c in enumerate(cases)
    ]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "plan.json")
        path.write_bytes(dist["plan.json"])
        actual = list(map(json.loads, run(link.binary(), "run", path, stdin=lines(requests)).splitlines()))
    assert len(actual) == len(cases) == 136
    for a, c in zip(actual, cases):
        projection = [{k: v for k, v in x.items() if k not in ("id", "label")} for x in a["proposals"]]
        assert not a["errors"] and projection == c["expected"], (a, c)
        assert bool(a["review"]) == (len(projection) > 1)
    print(
        json.dumps(
            {
                "matches": len(cases),
                "overlaps": sum(bool(a["review"]) for a in actual),
                "plan": package.sha(dist["plan.json"]),
            }
        )
    )


if __name__ == "__main__":
    main()
