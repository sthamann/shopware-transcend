"""Install a reviewed, immutable execution profile. Only the operator supplies bindings."""

import base64
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ..ucir import application, link, package, verify_release

HERE = Path(__file__).parent
SHOP = HERE.parent / "ucir/shop"
compact = application.compact
sha = package.sha
ID = re.compile(r"[a-zA-Z][a-zA-Z0-9._-]{0,62}")
TYPES = {"integer": int, "boolean": bool, "string": str, "object": dict, "array": list, "date": str}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def strict(data):
    def pairs(items):
        obj = dict(items)
        require(len(obj) == len(items), "duplicate JSON key")
        return obj

    obj = json.loads(data, object_pairs_hook=pairs)
    compact(obj)  # disallow non-finite numbers
    return obj


def read(path):
    return strict(Path(path).read_bytes())


def execution_pin(image, manifest, library, grants):
    return sha(
        "\n".join(
            [
                "transcend.execution/1",
                image,
                digest(SHOP / "Dispatcher.php"),
                digest(SHOP / "Client.php"),
                sha(manifest),
                digest(library),
                sha(grants),
            ]
        ).encode()
    )


def run(command, payload, env=None, timeout=15):
    out = subprocess.run(
        command,
        input=compact(payload) + b"\n",
        capture_output=True,
        env={"PATH": os.environ["PATH"], **(env or {})},
        timeout=timeout,
    )
    require(out.returncode == 0 and len(out.stdout) <= 1 << 20, "local adapter failed")
    return strict(out.stdout)


def validate_cart(cart, tenant):
    require(
        set(cart) == {"tenant", "revision", "currency", "items"}
        and cart["tenant"] == tenant
        and cart["currency"] == "EUR"
        and isinstance(cart["revision"], str)
        and cart["revision"]
        and isinstance(cart["items"], list)
        and 1 <= len(cart["items"]) <= 1000,
        "invalid cart profile",
    )
    ids = set()
    for item in cart["items"]:
        require(
            isinstance(item, dict)
            and set(item) == {"id", "net", "gross", "qty", "topseller"}
            and isinstance(item["id"], str)
            and item["id"]
            and item["id"] not in ids
            and all(type(item[k]) is int for k in ("net", "gross", "qty"))
            and 0 <= item["net"] <= item["gross"] <= 10**12
            and 1 <= item["qty"] <= 10**6
            and type(item["topseller"]) is bool,
            "invalid line item",
        )
        ids.add(item["id"])


def validate_args(args, spec):
    require(
        isinstance(args, dict)
        and set(spec["required"]) <= set(args) <= set(spec["properties"])
        and len(compact(args)) <= 65536,
        "arguments do not match approved contract",
    )
    for k, v in args.items():
        field = spec["properties"][k]
        require(type(v) is TYPES[field["type"]], "invalid argument type")
        if field.get("format") == "date":
            require(datetime.date.fromisoformat(v).isoformat() == v, "invalid date")
        if field["type"] == "integer":
            require(-(2**53) < v < 2**53, "integer outside portable range")


def tools(profile, policy):
    require(
        set(policy) <= {"tenant", "subject", "grants", "actions", "checkout", "context"}
        and type(policy.get("checkout", False)) is bool
        and isinstance(policy.get("context", {}), dict)
        and profile["tenant"] == policy["tenant"]
        and ID.fullmatch(policy["subject"]),
        "invalid operator policy",
    )
    grants = policy["grants"]
    require(isinstance(grants, dict) and grants.keys() <= profile["packages"].keys(), "unknown package grant")
    for grant in grants.values():
        require(
            set(grant) <= {"events", "maxFeeCents", "dateFields", "config"}
            and isinstance(grant["events"], list)
            and set(grant["events"]) <= profile["events"].keys()
            and isinstance(grant.get("config", {}), dict)
            and isinstance(grant.get("dateFields", []), list)
            and all(isinstance(k, str) for k in grant.get("dateFields", []))
            and type(grant.get("maxFeeCents", 0)) is int
            and 0 <= grant.get("maxFeeCents", 0) <= 10**10,
            "invalid grant",
        )
    result = {}
    if policy.get("checkout") is True:
        checkout = profile["checkout"]
        require(checkout["events"], "no compiled checkout events")
        for topic in checkout["events"]:
            require(
                all(topic in grants.get(h["owner"], {}).get("events", []) for h in profile["events"][topic]),
                "checkout listener not granted",
            )
        require(
            not any(
                g.get("event") in ("cart.fees", "checkout.order.before")
                for p in profile["packages"].values()
                for g in p["gaps"]
                if isinstance(g, dict)
            ),
            "unresolved checkout listener",
        )
        fields = checkout["fields"]
        allowed = {
            k
            for g in grants.values()
            if "checkout.order.before" in g["events"]
            for k in g.get("dateFields", [])
        }
        require(set(fields["properties"]) == allowed, "checkout fields and grants disagree")
        result["preview_checkout"] = fields
    for name, a in policy.get("actions", {}).items():
        require(
            ID.fullmatch(name)
            and name not in ("preview_checkout", "discover", "inspect", "verify")
            and set(a)
            <= {
                "event",
                "inputs",
                "effects",
                "delivery",
                "stateful",
                "provider",
                "output",
                "context",
                "reads",
                "dependencies",
            }
            and isinstance(a.get("inputs"), dict)
            and type(a.get("stateful", False)) is bool,
            "invalid action contract",
        )
        require(("event" in a) != ("provider" in a), "select exactly one implementation")
        require(a.get("output") in TYPES, "declare the result type")
        require(
            isinstance(a.get("context", []), list)
            and set(a.get("context", [])) <= policy.get("context", {}).keys()
            and not (set(a.get("context", [])) & a["inputs"].keys()),
            "unknown or overlapping host input",
        )
        require(
            isinstance(a.get("dependencies", []), list)
            and (not a.get("dependencies") or "delivery" in a or "provider" in a),
            "invalid adapter dependencies",
        )
        if "event" in a:
            event = a["event"]
            require(
                event in profile["events"]
                and all(
                    event in grants.get(h["owner"], {}).get("events", []) for h in profile["events"][event]
                ),
                "incomplete event grant",
            )
            require(
                not any(
                    g.get("event") == event
                    for p in profile["packages"].values()
                    for g in p["gaps"]
                    if isinstance(g, dict)
                ),
                "unresolved listener",
            )
        else:
            require(
                not any(k in a for k in ("effects", "delivery", "stateful", "reads")),
                "provider must be read only",
            )
        require(
            isinstance(a.get("reads", []), list) and len(a.get("reads", [])) <= 64, "invalid read bindings"
        )
        seen = set()
        for rule in a.get("reads", []):
            require(
                set(rule) == {"call", "result"} and set(rule["call"]) == {"owner", "entry", "symbol", "args"},
                "a read must pin the exact call",
            )
            call = rule["call"]
            owner = call["owner"]
            require(
                a["event"] in grants.get(owner, {}).get("events", [])
                and call["symbol"] in profile["packages"][owner]["imports"]
                and isinstance(call["args"], list)
                and isinstance(call["entry"], str)
                and compact(call) not in seen,
                "unknown or ambiguous read binding",
            )
            seen.add(compact(call))
        require(
            isinstance(a.get("effects", []), list)
            and all(isinstance(v, str) and v for v in a.get("effects", [])),
            "invalid effect grants",
        )
        require(not a.get("effects") or a.get("delivery"), "effects require a delivery binding")
        require(all(ID.fullmatch(k) and v in TYPES for k, v in a["inputs"].items()), "invalid inputs")
        result[name] = {
            "type": "object",
            "additionalProperties": False,
            "required": sorted(a["inputs"]),
            "properties": {
                k: {"type": "string", "format": "date"} if v == "date" else {"type": v}
                for k, v in a["inputs"].items()
            },
        }
    require(result, "no executable capabilities")
    return result


class Installation:
    """A trusted operator pins this complete binding outside of the guest release."""

    def __init__(self, root, policy, *, release=None, expected=None, key=None, mounted=None):
        self.root = Path(root)
        self.policy = policy
        self.pin = digest(self.root / "release.json")
        self.contract = mounted["contract"] if mounted else None
        if mounted:
            require(release is not None or expected, "trusted app or installation pin required")
            if release is not None:
                require(read(self.root / "release.json")["digest"] == release, "app pin mismatch")
        elif release is not None:
            require(self.pin == release, "untrusted release")
            counts = verify_release.verify(self.root, release, key)
            require(not counts["failures"] and not counts["schemaErrors"], "release has failures")
        else:
            require(expected, "a trusted binding is required")
        self.profile = read(self.root / "profile.json")
        require(self.profile["schema"] == "transcend.profile/1", "unknown profile")
        self.tenant = self.profile["tenant"]
        self.schemas = tools(self.profile, policy)
        self.grants = compact(policy["grants"])
        self.members = package.archive((self.root / "ZxApplication.zip").read_bytes())
        self.manifest = self.members["ZxApplication/src/Resources/manifest.json"]
        for file in ("Client.php", "Dispatcher.php"):
            require(
                self.members["ZxApplication/src/" + file] == (SHOP / file).read_bytes(),
                "adapter code changed",
            )
        self.app = self.root / "application.json"
        self.binary = link.binary().resolve()
        self.library = self.binary.with_name(
            "libtranscend." + ("dylib" if sys.platform == "darwin" else "so")
        )
        self.php = Path(shutil.which("php")).resolve() if policy.get("checkout") else None
        self.binding = self.measure()
        self.id = sha(compact(self.binding))
        if expected is not None:
            require(self.id == expected, "execution profile changed")

    def measure(self):
        providers = {}
        for a in self.policy.get("actions", {}).values():
            for path in a.get("dependencies", []):
                require(Path(path).is_absolute() and Path(path).is_file(), "adapter file required")
                providers[path] = digest(path)
            for kind in ("provider", "delivery"):
                if kind in a:
                    target = Path(a[kind])
                    require(
                        target.is_absolute() and target.is_file() and os.access(target, os.X_OK),
                        "operator adapter must be an absolute executable",
                    )
                    providers[str(target)] = digest(target)
        actual = {k: digest(self.root / k) for k in ("application.json", "catalog.json", "ZxApplication.zip")}
        require(actual == self.profile["artifacts"], "profile artifact mismatch")
        return {
            "schema": "transcend.installation/1",
            "release": digest(self.root / "release.json"),
            "tenant": self.tenant,
            "subject": self.policy["subject"],
            "policy": sha(compact(self.policy)),
            "profile": digest(self.root / "profile.json"),
            "artifacts": actual,
            "providers": providers,
            "runtime": digest(self.binary),
            "library": digest(self.library) if self.php else None,
            "php": digest(self.php) if self.php else None,
            "ui": digest(HERE / "client.html"),
            "host": {f.name: digest(f) for f in HERE.glob("*.py")},
            "bridge": digest(HERE / "bridge.php"),
            "execution": execution_pin(actual["application.json"], self.manifest, self.library, self.grants)
            if self.php
            else None,
        }

    def preview(self, action, args, cart=None, state=None, clock=None):
        require(self.measure() == self.binding, "runtime changed, rebind")
        require(action in self.schemas, "action not authorized")
        validate_args(args, self.schemas[action])
        if action == "preview_checkout":
            validate_cart(cart, self.tenant)
            return self.checkout(cart, args)
        spec = self.policy["actions"][action]
        data = {**args, **{k: self.policy["context"][k] for k in spec.get("context", [])}}
        if "provider" in spec:
            raw = run(
                [spec["provider"]],
                {
                    "operation": "read",
                    "action": action,
                    "tenant": self.tenant,
                    "subject": self.policy["subject"],
                    "input": data,
                },
            )
            require(set(raw) == {"value"}, "provider must return a value only")
            reply = {"value": raw["value"], "state": state or {}, "effects": []}
        else:
            reply = self.event(spec, data, state or {}, clock)
        require(type(reply["value"]) is TYPES[spec["output"]], "unexpected action result")
        return reply

    def checkout(self, cart, fields):
        with tempfile.TemporaryDirectory() as tmp:
            for name in strict(self.manifest)["adapterFiles"]:
                path = Path(tmp).resolve() / "ZxApplication" / name
                require(path.resolve().is_relative_to(Path(tmp).resolve()), "unsafe adapter path")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(self.members["ZxApplication/" + name])
            src = Path(tmp) / "ZxApplication/src"
            (src / "Resources").mkdir(exist_ok=True)
            for f in ("Dispatcher.php", "Client.php"):
                shutil.copyfile(SHOP / f, src / f)
            (src / "Resources/manifest.json").write_bytes(self.manifest)
            shutil.copyfile(self.app, src / "Resources/application.json")
            env = {
                "ZX_UCIR_LIB": str(self.library),
                "ZX_UCIR_APPLICATION": self.binding["artifacts"]["application.json"],
                "ZX_UCIR_EXECUTION": self.binding["execution"],
            }
            result = run(
                [self.php, "-n", "-d", "ffi.enable=1", HERE / "bridge.php", src],
                {"cart": cart, "fields": fields, "grants": base64.b64encode(self.grants).decode()},
                env,
            )
            return {
                "value": result,
                "effects": [],
                "state": {},
                "cart": cart["revision"],
                "cartDigest": sha(compact(cart)),
                "scope": self.profile["checkout"]["events"],
            }

    def event(self, spec, data, state, clock):
        event = spec["event"]
        grants = {k: v for k, v in self.policy["grants"].items() if event in v["events"]}
        now = clock or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        frame = {
            "tenant": self.tenant,
            "steps": [{"event": event, "payload": data}],
            "active": sorted(grants),
            "config": {k: g.get("config", {}) for k, g in grants.items()},
            "state": state,
            "today": now[:10],
            "now": now,
        }
        reads = {compact(rule["call"]): rule["result"] for rule in spec.get("reads", [])}
        frame["answers"] = []
        for i in range(65):
            reply = run([self.binary, "dispatch", self.app], frame)
            if reply["status"] != "import":
                break
            call = reply["call"]
            key = compact({k: v for k, v in call.items() if k != "seq"})
            if key not in reads or call["seq"] != i or i >= 64:
                raise ValueError("unresolved dependency: " + call["owner"] + " / " + call["symbol"])
            frame["answers"].append({"call": call, "result": reads[key]})
        require(reply["status"] == "committed", "event failed: " + reply["status"])
        for effect in reply["effects"]:
            require(
                effect["owner"] in grants
                and effect["owner"] + "/" + effect["kind"] in spec.get("effects", []),
                "unapproved effect",
            )
        require(spec.get("stateful") or compact(reply["state"]) == compact(state), "unapproved state change")
        result = reply["values"][0]["results"]
        return {
            "value": result[0] if len(result) == 1 else result,
            "effects": reply["effects"],
            "state": reply["state"] if spec.get("stateful") else state,
            "trace": reply["trace"],
            "reads": sha(compact(frame["answers"])),
        }
