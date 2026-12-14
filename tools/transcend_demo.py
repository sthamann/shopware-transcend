"""One application across the shop, a second host, the original and a learned implementation."""

import argparse
import json
import sys
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from zx.apps import bundle
from zx.apps.cli import compare
from zx.apps.journal import Journal
from zx.apps.runtime import Installation, digest, read, require, run
from zx.apps.surfaces import Surface, server
from zx.ucir import application, convert, package

FIX = ROOT / "examples/apps"
SOURCES = [
    ROOT / "examples/SwagExamplePlugin.roundtrip.zip",
    ROOT / "examples/SwagCompleteApp.roundtrip.zip",
    ROOT / "tests/fixtures/magento/Acme_GiftRule",
    ROOT / "examples/ucir/guarded-fee",
    FIX / "Documents",
]


def build(dest):
    dest.mkdir(parents=True)
    release = dest / "release"
    convert.convert(SOURCES, release, routes=read(FIX / "routes.json"))
    archive = dest / "workspace.tapp"
    archive.write_bytes(bundle.pack(release, digest(release / "release.json"), read(FIX / "contract.json")))
    return archive


def policy(original=False):
    shop = read(FIX / "policy.json")
    docs = read(FIX / "documents.json")
    docs["grants"].update(shop["grants"])
    docs["actions"].update(shop["actions"])
    docs["checkout"] = True
    impl = {"inputs": {"pages": "integer"}, "output": "integer"}
    if original:
        impl["provider"] = str(FIX / "original.php")
        impl["dependencies"] = [str(FIX / "Documents/storage.php")]
    else:
        impl["event"] = "document.storage"
        docs["grants"]["Documents"]["events"].append(impl["event"])
    docs["actions"]["storage_cost"] = impl
    return docs


@contextmanager
def bind(archive, operator):
    pin = digest(archive)
    with bundle.open_app(archive, pin, operator) as (root, manifest):
        yield Installation(root, operator, release=pin, mounted=manifest)


def train(app):
    # The original service is queried only by this trusted demo. The compiler sees
    # a transcript, never a service endpoint. Two independent samples stay blind.
    frames = []
    for n in (3, 7, 23, 41, 97, 181):
        frame = {"tenant": "demo", "steps": [{"event": "document.storage", "payload": {"pages": n}}]}
        call = application.dispatch(app.app, frame)["call"]
        original = app.preview("storage_cost", {"pages": n})["value"]
        # The reviewed caller adds one unit to its dependency's result.
        frame["answers"] = [{"call": call, "result": original - 1}]
        frames.append({"transaction": frame, "holdout": n >= 97})
    return {
        "pin": digest(app.app),
        "owner": call["owner"],
        "symbol": call["symbol"],
        "pure": True,
        "samples": frames,
    }


def node(archive, case, p=FIX / "documents.json"):
    return run(
        [
            "node",
            ROOT / "tools/profile-host.mjs",
            archive,
            digest(archive),
            p,
            digest(p),
            case["action"],
        ],
        case["args"],
    )


def browser_demo(dest, report):
    # Project only the authored example for this standalone offline page.
    image = json.loads(package.archive((dest / "local.tapp").read_bytes())["application.json"])
    subset = {
        "packages": {"Documents": image["packages"]["Documents"]},
        "events": {k: v for k, v in image["events"].items() if k.startswith("document.")},
    }
    data = {
        "image": subset,
        "cases": report["comparison"],
        "digest": report["learned"],
        "quota": policy()["context"]["quota"],
    }
    core = (ROOT / "tools/portable-core.mjs").read_text().replace("export function", "function")
    template = (ROOT / "tools/portable-demo.html").read_text()
    html = template.replace("/*CORE*/", core).replace("/*PAYLOAD*/", json.dumps(data).replace("<", r"\u003c"))
    (dest / "Transcend.html").write_text(html)


def demo(dest):
    archive = build(dest)
    release = dest / "release"
    learned = dest / "local.tapp"
    report = {}
    with bind(archive, policy(True)) as original:
        report["application"] = digest(archive)
        report["packages"] = sorted(original.profile["packages"])
        cases = read(FIX / "document-cases.json")
        report["twoHosts"] = compare(original, cases)
        require(
            report["twoHosts"]["allMatched"] and all(node(archive, c) == c["expected"] for c in cases),
            "hosts disagree",
        )
        report["checkout"] = compare(original, read(FIX / "checkout-cases.json"))
        require(report["checkout"]["allMatched"], "checkout mismatch")
        recording = train(original)
        (dest / "recording.json").write_bytes(package.encode(recording))
        learned.write_bytes(
            bundle.pack(
                release, digest(release / "release.json"), read(FIX / "contract.json"), learn=recording
            )
        )
        with bind(learned, policy()) as local:
            report["learned"] = digest(learned)
            report["learningEvidence"] = json.loads(package.archive(learned.read_bytes())["evidence.json"])
            require(report["learningEvidence"]["replayed"] == 6, "replay mismatch")
            report["comparison"] = []
            (dest / "operator.json").write_bytes(package.encode(local.policy))
            for n in (2, 10, 75, 200):
                values = [a.preview("storage_cost", {"pages": n})["value"] for a in (original, local)]
                js = node(learned, {"action": "storage_cost", "args": {"pages": n}}, dest / "operator.json")
                require(values[0] == values[1] == js["value"], "local implementation differs")
                report["comparison"].append(
                    {"pages": n, "original": values[0], "rust": values[1], "js": js["value"]}
                )
            (dest / "installation.json").write_bytes(
                package.encode({"pin": local.id, "binding": local.binding})
            )
            first = Journal(dest / "first.sqlite", local)
            second = Journal(dest / "second.sqlite", local)
            try:
                first.lifecycle("install")
                request = Surface(local, journal=first).preview("toggle_follow", {})["proposal"]
                require(first.snapshot("default") == (0, {}), "agent mutated the source")
                # Explicit approval in this disposable demonstration only.
                first.apply(**request)
                checkpoint = first.checkpoint()
                second.lifecycle("install")
                second.restore(**checkpoint)
                after = Surface(local, journal=second).preview("toggle_follow", {})
                require(after["value"] is False and after["revision"] == 1, "state was lost")
                report["handoff"] = {
                    "firstDecision": request["plan"]["value"],
                    "nextDecision": after["value"],
                    "revision": after["revision"],
                    "checkpoint": checkpoint["approval"],
                }
            finally:
                first.close()
                second.close()
    (dest / "evidence.json").write_bytes(package.encode(report))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    evidence = demo(args.out)
    print(
        json.dumps({k: evidence[k] for k in ("application", "packages", "comparison", "handoff")}, indent=2)
    )
    print("Both hosts matched all five document cases. All four checkout cases matched.")
    print("Evidence:", args.out / "evidence.json")
    if args.serve:
        with bind(args.out / "local.tapp", policy()) as host:
            store = Journal(args.out / "second.sqlite", host)
            try:
                with server(Surface(host, read(FIX / "cart.json"), store)) as http:
                    print("http://127.0.0.1:" + str(http.server_port), flush=True)
                    http.serve_forever()
            finally:
                store.close()
