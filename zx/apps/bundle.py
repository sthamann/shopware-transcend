"""One portable app. Never include a tenant's installed grants, state or credentials."""

import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .. import source
from ..ucir import package, verify_release
from .runtime import ID, TYPES, compact, read, require, sha, strict

CORE = ("application.json", "catalog.json", "profile.json", "ZxApplication.zip")


def validate(contract, profile):
    require(
        contract["schema"] == "transcend.contract/1" and set(contract) == {"schema", "actions"},
        "invalid contract",
    )
    for name, spec in contract["actions"].items():
        require(
            ID.fullmatch(name)
            and set(spec) == {"inputs", "output", "events", "stateful"}
            and type(spec["stateful"]) is bool
            and spec["output"] in TYPES
            and all(ID.fullmatch(k) and v in TYPES for k, v in spec["inputs"].items())
            and isinstance(spec["events"], list)
            and set(spec["events"]) <= profile["events"].keys(),
            "invalid public capability",
        )


def negotiate(contract, policy):
    for name, spec in policy.get("actions", {}).items():
        cap = contract["actions"].get(name)
        require(
            cap
            and cap["inputs"] == spec["inputs"]
            and cap["output"] == spec["output"]
            and cap["stateful"] == spec.get("stateful", False)
            and ("provider" in spec or spec["event"] in cap["events"]),
            "implementation violates app contract",
        )


def pack(root, pin, contract, sources=False, key=None, learn=None):
    counts = verify_release.verify(root, pin, key, portable=True)
    require(not counts["failures"] and not counts["schemaErrors"], "incomplete build")
    profile = read(root / "profile.json")
    validate(contract, profile)
    for spec in contract["actions"].values():
        for event in spec["events"]:
            require(
                all(
                    profile["packages"][h["owner"]]["platform"] != "unresolved"
                    for h in profile["events"][event]
                ),
                "an unknown platform needs an original provider or an authored source",
            )
    files = {f: (root / f).read_bytes() for f in CORE}
    if learn is not None:
        from ..ucir.specialize import specialize
        from .offline import Affine

        report, candidate = specialize(root, sha(files["application.json"]), learn, Affine())
        require(report["status"] == "matched_transactions", "local inference failed: " + report["status"])
        files.update(candidate)
        catalog = strict(files["catalog.json"])
        catalog["pin"] = report["pin"]
        catalog["specialization"] = report["entry"]
        files["catalog.json"] = compact(catalog)
        profile["artifacts"] = {k: sha(files[k]) for k in profile["artifacts"]}
        profile["specialization"] = {
            "owner": report["owner"],
            "symbol": report["symbol"],
            "evidence": sha(candidate["evidence.json"]),
        }
        files["profile.json"] = package.encode(profile)
    for owner in profile["packages"]:
        base = root / "extensions" / package.safe(owner)
        files["ui/" + owner + ".json"] = (base / "interface.json").read_bytes()
        if sources:
            files["sources/" + owner + ".ucir"] = (base / "extension.ucir").read_bytes()
    manifest = {
        "schema": "transcend.app/1",
        "release": pin,
        "contract": contract,
        "sources": sources,
        "profile": "profile.json",
        "files": {k: sha(v) for k, v in files.items()},
    }
    files["app.json"] = package.encode(manifest)
    require(sum(map(len, files.values())) <= package.LIMIT, "app size limit")
    return source.zip_bytes(files)


@contextmanager
def open_app(path, pin=None, policy=None):
    if path.is_dir():
        yield path, None
        return
    require(path.stat().st_size <= package.LIMIT, "app size limit")
    data = path.read_bytes()
    fingerprint = sha(data)
    if pin is not None:
        require(pin == fingerprint, "untrusted app")
    files = package.archive(data)
    raw = files.pop("app.json")
    manifest = strict(raw)
    require(
        manifest["schema"] == "transcend.app/1"
        and manifest["profile"] == "profile.json"
        and manifest["files"] == {k: sha(v) for k, v in files.items()},
        "invalid app manifest",
    )
    profile = strict(files["profile.json"])
    validate(manifest["contract"], profile)
    if policy is not None:
        negotiate(manifest["contract"], policy)
    # Copy fixed, known filenames only. UI metadata and sources never become code.
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp)
        for name in CORE:
            (target / name).write_bytes(files[name])
        (target / "release.json").write_bytes(
            package.encode({"schema": "transcend.mounted/1", "digest": fingerprint})
        )
        yield target, manifest


def command(args):
    import json
    import sys
    import subprocess
    import zipfile

    try:
        contract = read(args.contract) if args.contract else {"schema": "transcend.contract/1", "actions": {}}
        data = pack(
            args.release,
            args.sha256,
            contract,
            args.include_source,
            os.getenv("ZX_UCIR_KEY", "").encode() or None,
            read(args.learn) if args.learn else None,
        )
        with args.out.open("xb") as out:
            out.write(data)
        print(json.dumps({"sha256": sha(data), "bytes": len(data), "sources": args.include_source}))
        return 0
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        AttributeError,
        zipfile.BadZipFile,
        subprocess.SubprocessError,
    ) as e:
        print("pack:", e, file=sys.stderr)
        return 2
