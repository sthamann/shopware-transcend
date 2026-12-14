"""One capability inventory for operator review, automation and the browser."""

from .runtime import read


def graph(profile, contract=None, policy=None):
    policy = policy or {}
    capabilities = {}
    for name, cap in (contract or {}).get("actions", {}).items():
        capabilities[name] = {"mode": "blocked", "events": cap["events"], "stateful": cap["stateful"]}
    for name, action in policy.get("actions", {}).items():
        mode = "original" if "provider" in action else "recorded" if action.get("reads") else "local"
        capabilities[name] = {
            "mode": mode,
            "events": [action["event"]] if "event" in action else [],
            "stateful": action.get("stateful", False),
            "delivery": bool(action.get("delivery")),
        }
    if profile["checkout"]["events"]:
        capabilities["preview_checkout"] = {
            "mode": "shopware" if policy.get("checkout") else "blocked",
            "events": profile["checkout"]["events"],
            "stateful": False,
        }
    selected = {e for c in capabilities.values() if c["mode"] != "blocked" for e in c["events"]}
    packages = {}
    for owner, pkg in profile["packages"].items():
        packages[owner] = {
            "platform": pkg["platform"],
            "coverage": pkg["coverage"],
            "imports": len(pkg["imports"]),
            "receiverFields": len(pkg["receiverFields"]),
            "gaps": len(pkg["gaps"]),
            "interface": pkg["interface"],
            "events": [
                e for e, hooks in profile["events"].items() if any(h["owner"] == owner for h in hooks)
            ],
        }
    return {
        "schema": "transcend.graph/1",
        "tenant": profile["tenant"],
        "capabilities": capabilities,
        "packages": packages,
        "unselectedEvents": sorted(set(profile["events"]) - selected),
        "declarations": [
            {k: c.get(k) for k in ("kind", "name", "owner", "status")} for c in profile["candidates"]
        ],
        "specialization": profile.get("specialization"),
    }


def describe(root, manifest):
    return graph(read(root / "profile.json"), manifest["contract"] if manifest else None)
