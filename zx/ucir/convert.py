"""Whole package conversion. All generated targets are private build artifacts, never auto-installed."""

import getpass
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from .. import host, logic, platforms, shopware, source, woo
from ..decompile import decompile
from . import application, discovery, interface, link, linkage, overview, package
from .assistant import DEFAULT_MODEL
from .openai_api import ApiFailure, Responses
from .package import encode, safe, sha


def register(sub):
    from . import replay, specialize

    specialize.register(sub)

    runtime = sub.add_parser("dispatch", help="run a tenant scoped extension transaction")
    runtime.add_argument("release", type=Path)
    runtime.add_argument("transaction", type=Path)
    runtime.add_argument("--sha256", required=True, help="trusted application pin")
    runtime.set_defaults(fn=application.command)
    check = sub.add_parser("replay", help="rebuild one source and replay source-bound Rust scenarios")
    check.add_argument("extension", type=Path)
    check.add_argument("scenarios", nargs="+", type=Path)
    check.set_defaults(fn=replay.command)
    p = sub.add_parser("convert", help="compile complete extensions or collections into UCIR and Shopware targets")
    p.set_defaults(fn=command)
    p.add_argument("sources", nargs="+", type=Path)
    p.add_argument("-o", "--out", type=Path, required=True)
    p.add_argument(
        "--host-stamp", type=int, help="reuse the hostStamp from release.json for reproducible hosted app versions"
    )
    p.add_argument("--host-base", help="also project plugins to apps and PHP hosts below this URL")
    p.add_argument("--routes", type=Path, help="reviewed event and cross-package import bindings in JSON")
    p.add_argument("--tenant", default="demo")
    p.add_argument("--openai", action="store_true", help="map capabilities using filtered metadata")
    p.add_argument(
        "--preview", action="store_true", help="include the full local metadata catalogue without OpenAI"
    )
    p.add_argument(
        "--translate", action="store_true", help="also use the verified OpenAI pass on eligible masked methods"
    )
    p.add_argument(
        "--observations", type=Path, help="directory with reviewed <id>.json public and held-out examples"
    )
    p.add_argument("--ask-key", action="store_true")
    p.add_argument("--ai-model", default=os.getenv("ZX_OPENAI_MODEL", DEFAULT_MODEL))
    p.add_argument("--ai-calls", type=int, default=12, help="HTTP request budget shared by the batch")
    p.add_argument("--strict", action="store_true", help="return a nonzero status on any review gap")


def root(path):
    if (path / "manifest.xml").is_file() or (path / "ucir.json").is_file():
        return True
    if (path / "registration.php").is_file() and (path / "etc/module.xml").is_file():
        return True
    meta = path / "composer.json"
    if meta.is_file() and not meta.is_symlink() and b"shopware-platform-plugin" in meta.read_bytes():
        return True
    for php in path.glob("*.php"):
        if php.is_file() and not php.is_symlink():
            with php.open("rb") as f:
                if woo.main_file({php.name: f.read(8192)}):
                    return True
    return False


def inputs(path):
    if path.is_symlink():
        raise ValueError("linked source directory")
    if path.is_file() or root(path):
        yield path
        return
    found = False
    for directory, dirs, files in os.walk(path, followlinks=False):
        folder = Path(directory)
        dirs[:] = sorted(d for d in dirs if d not in (".git", "node_modules", "vendor", "target", "zx-out"))
        if folder != path and root(folder):
            found = True
            yield folder
            dirs.clear()
        else:
            for file in sorted(files):
                if file.lower().endswith((".zip", ".ucir")):
                    found = True
                    yield folder / file
    if not found:
        yield path


def normalize(path):
    if path.is_symlink():
        raise ValueError("linked extension")
    if path.is_file() and path.suffix.lower() not in (".zip", ".ucir"):
        if path.stat().st_size > package.LIMIT:
            raise ValueError("input size")
        return path.stem, {safe(path.name): path.read_bytes()}
    return package.inputs(path)


def universal(name, files, key, translate=None):
    if not files:
        raise ValueError("empty extension")
    adapter = platforms.detect(files)
    if adapter or "ucir.json" in files:
        ai = {"client": translate} if translate and adapter and adapter.key != "shopware-app" else None
        return package.from_files(name, files, key=key, assistant=ai)
    # Unknown frameworks retain every file and generic procedures. Never fake an installation target.
    ident = re.sub("[^A-Za-z0-9._-]", "_", name)[:80]
    if not ident or not ident[0].isalnum():
        ident = "extension_" + sha(encode(sorted(files)))[:12]
    descriptor = {
        "id": ident,
        "platform": "unresolved",
        "version": None,
        "title": name,
        "hooks": [],
        "notCarried": [{"why": "No registered framework adapter"}],
    }
    return package.assemble(files, descriptor, [], [], ["Missing Shopware projection"], {}, None, None, None, key)


def output(directory, files):
    for path, data in files.items():
        dest = directory / safe(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as f:
            f.write(data)


def checks(files, prefix):
    results = shopware.check_xsd(files, prefix)
    if results is None:
        return {"checked": 0, "errors": ["xmllint unavailable"]}
    return {"checked": len(results), "errors": [r["file"] for r in results if r["errors"]]}


def hosted(graph, facts, url, stamp=None):
    grants = host.service_privileges(facts["services"]) + host.event_privileges(facts)
    app, worker, placement, info = host.build(graph, url, grants=grants, stamp=stamp)
    name = info["app"]
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*", name):
        raise ValueError("unsafe app name")
    if facts["hooks"] or facts["services"]:
        app["Resources/zx-bus.json"] = encode(
            {"app": name, "url": url, "hooks": facts["hooks"], "services": facts["services"]}
        )
    placement, _ = host.settle(graph, placement, facts, info)
    gaps = [p for p in placement if p["verdict"] in ("partial", "manual", "blocked")]
    return {
        "app.zip": source.zip_bytes(app, name),
        "host.zip": source.zip_bytes(worker, name),
        "placement.json": encode(placement),
    }, {
        "app": name,
        "url": url,
        "gaps": gaps,
        "schemas": checks(app, "Resources/"),
        "diagnostics": info["diagnostics"],
    }


def target(name, files, doc, base, module, stamp=None):
    desc = doc["source"]
    owner = desc["id"]
    platform = desc["platform"]
    gaps = list(desc.get("notCarried", []))
    result = {"gaps": gaps}
    if platform == "unresolved":
        return {}, dict(result, target="unresolved")
    if platform == "ucir":
        return {}, dict(result, target="rust")
    adapter = platforms.detect(files)
    if not adapter or adapter.key != platform:
        raise ValueError("inconsistent source platform")
    sw_name, bridge = adapter.to_shopware(files, name)
    plugin = platform != "shopware-app"
    folder = owner if platform.startswith("shopware") else sw_name
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", folder):
        raise ValueError("invalid Shopware root")
    for path in bridge:
        safe(path)
    result.update(
        target="app" if not plugin else ("plugin" if platform == "shopware-plugin" else "bridge"),
        installRoot=folder,
        schemas=checks(bridge, "src/Resources/" if plugin else "Resources/"),
    )
    artifacts = {"shopware.zip": source.zip_bytes(bridge, folder)}
    if plugin:
        from .virtualize import instrument

        variant = instrument(module, bridge, folder)
        if variant:
            artifacts["virtualized.zip"], result["virtualized"] = variant
        g = decompile(bridge, sw_name, "")
        facts = logic.build(g, bridge)
        artifacts["logic.json"] = encode(facts)
        result["logic"] = logic.summary(facts)
        result["unservedInHost"] = facts["unserved"]
        if base:
            try:
                products, info = hosted(g, facts, base + "/" + owner, stamp)
                if variant:
                    from .virtualize import bind

                    worker = package.archive(products["host.zip"])
                    root = info["app"] + "/"
                    bound = bind(module, {p[len(root) :]: v for p, v in worker.items() if p.startswith(root)})
                    if bound:
                        patched, meta = bound
                        products["virtualized-host.zip"] = source.zip_bytes(patched, info["app"])
                        info["virtualized"] = meta
            except (
                ValueError,
                TypeError,
                RuntimeError,
                KeyError,
                ET.ParseError,
                subprocess.SubprocessError,
            ) as exc:
                result["gaps"].append({"why": "Hosted projection failed", "detail": str(exc)[:240]})
                result["hostFailed"] = True
                return artifacts, result
            artifacts.update({"hosted/" + k: v for k, v in products.items()})
            result["hosted"] = info
    return artifacts, result


def compile_one(path, dest, key, base, client, preview, translate, observations=None, stamp=None):
    if path.is_symlink():
        raise ValueError("linked extension")
    if path.suffix.lower() == ".ucir" and path.is_file():
        blob = path.read_bytes()
        doc, files, artifacts = package.unpack(blob, key)
        name = safe(doc.get("root", doc["source"]["id"]))
    else:
        name, files = normalize(path)
        if client:
            client.check_sources(files)
        blob = universal(name, files, key, client if translate else None)
        doc, restored, artifacts = package.unpack(blob, key)
        if restored != files:
            raise ValueError("source round trip mismatch")
    if client:
        client.check_sources(files)
    owner = doc["source"]["id"]
    if "module.json" not in artifacts:
        # Upgrade earlier source capsules from their authenticated files.
        blob = universal(name, files, key)
        doc, files, artifacts = package.unpack(blob, key)
        owner = doc["source"]["id"]
    module = json.loads(artifacts["module.json"])
    if module["id"] != owner or {n["path"]: n["sha256"] for n in module["files"].values()} != {
        p: sha(data) for p, data in files.items()
    }:
        raise ValueError("module index mismatch")
    if path.suffix.lower() == ".ucir":
        from .module import compile_module

        # Always regenerate code and byte offsets. Never trust a supplied executable projection.
        syntax = {}
        graph = json.loads(artifacts["shopware/graph.json"]) if "shopware/graph.json" in artifacts else None
        compiled = compile_module(files, doc["source"], graph, artifacts=syntax)
        if "languages" not in module:
            # Older capsules retain their authenticated value program. Only upgrade
            # after checking the old projection against the actual source.
            old = {
                k: {n: v for n, v in p.items() if n != "flow"}
                for k, p in compiled["procedures"].items()
                if "language" not in p
            }
            if old == module["procedures"]:
                # Preserve authored settings, evidence, and previously reviewed decisions.
                artifacts.update(syntax)
                artifacts["module.json"] = encode(compiled)
                doc["artifacts"] = {p: sha(b) for p, b in artifacts.items()}
                doc["module"].update(
                    areas=compiled["areas"], modes=compiled["modes"], parseErrors=compiled["parseErrors"]
                )
                blob = package.seal(doc, {"blobs/" + sha(b): b for b in files.values()}, artifacts, key)
                doc, files, artifacts = package.unpack(blob, key)
                module = json.loads(artifacts["module.json"])
        if compiled != module or any(artifacts.get(p) != b for p, b in syntax.items()):
            raise ValueError("stale or modified procedure graph")
    linked, contract = linkage.project(module, artifacts, files)
    products, report = target(name, files, doc, base, linked, stamp)
    products["linked.module.json"] = encode(linked)
    products["contract.json"] = encode(contract)
    report["linkage"] = contract["summary"]
    elements = interface.build(module, artifacts, files, doc)
    products.update(elements)
    report["interface"] = interface.counts(elements)
    if observations and (observations / (owner + ".json")).is_file():
        from .infer import learn

        observed = observations / (owner + ".json")
        if observed.is_symlink() or observed.stat().st_size > 8 << 20:
            raise ValueError("invalid observations file")
        trace = json.loads(observed.read_bytes())
        if not isinstance(trace, dict):
            raise ValueError("expected observation object")
        learned, evidence = learn(module, trace, client)
        products["inference.json"] = encode(evidence)
        report["inferred"] = list(learned["procedures"])
        if report["inferred"]:
            products["inferred.module.json"] = encode(learned)
        for label, item in evidence["entries"].items():
            if item["status"] not in ("matched_cases", "preview"):
                report["gaps"].append({"why": f"Observation {label}: {item['status']}"})
    inspection = {**linked, "contract": contract}
    if preview:
        products["preview.json"] = encode(discovery.catalogue(inspection))
    if client:
        mapped = discovery.discover(inspection, client)
        products["features.json"] = encode(mapped)
        report["features"] = len(mapped["features"])
        report["unvisited"] = mapped["unvisited"]
    products.update({k: v for k, v in artifacts.items() if k.startswith("syntax/")})
    products.update(
        {"module.json": artifacts["module.json"], "extension.ucir": blob, "manifest.json": encode(doc)}
    )
    # Declaration-only inputs stay in the capsule with the full parser diagnostics.
    # Their paths are hints, so strict releases retain the review requirement.
    declarations = [
        x
        for x in module["parseErrors"]
        if set(Path(x["file"]).parts[:-1]) & {"phpstan-stubs", "psalm-stubs"}
        or x["file"].lower().endswith((".d.ts", ".d.mts", ".d.cts"))
    ]
    report.update(
        id=owner,
        platform=doc["source"]["platform"],
        files=len(files),
        source=module["sourceDigest"],
        areas=module["areas"],
        procedures=linked["modes"],
        languages=module["languages"],
        skipped=module["skipped"],
        parseErrors=[e for e in module["parseErrors"] if e not in declarations],
        declarationDiagnostics=declarations,
        bindings=len(module["bindings"]),
        capabilities=len(module["capabilities"]),
        portableDecisions=len(doc["behavior"]),
        coverage=doc["coverage"],
    )
    if report["skipped"]:
        report["gaps"].append({"why": "UI source retained without parsing. Run npm ci in zx/analyzer."})
    if declarations:
        report["gaps"].append(
            {"why": "Review declaration diagnostics", "paths": [x["file"] for x in declarations]}
        )
    if report["parseErrors"]:
        report["gaps"].append({"why": "Source syntax could not be fully analyzed"})
    if report.get("schemas", {}).get("errors"):
        report["gaps"].append({"why": "Shopware XML failed schema checks", "paths": report["schemas"]["errors"]})
    if report["target"] == "bridge":
        report["gaps"].append({"why": "Platform API coverage requires integration testing"})
    if report.get("hosted"):
        report["gaps"].extend(x for x in report.get("unservedInHost", []) if not x.get("servedBy"))
        report["gaps"].extend(report["hosted"]["diagnostics"])
        if report["hosted"]["schemas"]["errors"]:
            report["gaps"].append({"why": "Hosted app XML failed schema checks"})
        report["gaps"].extend(report["hosted"]["gaps"])
    products["report.json"] = encode(report)
    output(dest, products)
    return report, blob


def collection(stage, results, key):
    """Compile a single switchable bridge, sharing one runtime per foreign platform."""
    from .virtualize import bind

    packages, modules = [], []
    for row in results:
        if row["target"] != "bridge":
            continue
        base = stage / "extensions" / row["id"]
        doc, files, _ = package.unpack((base / "extension.ucir").read_bytes(), key)
        packages.append((doc["root"], files))
        modules.append(json.loads((base / "linked.module.json").read_bytes()))
    if len(packages) < 2:
        return None
    name, bridge = platforms.bundle(packages)
    for path in bridge:
        safe(path)
    config = json.loads(bridge["port/ports.json"])
    members = {}
    patched = bridge
    if len(modules) != len(config["extensions"]):
        raise ValueError("unexpected extension count")
    for module, ext in zip(modules, config["extensions"]):
        if module["id"] != ext["id"]:
            raise ValueError("unexpected extension order")
        record = {"configPrefix": ext["configPrefix"], "platform": ext["platform"]}
        variant = bind(module, patched)
        if variant:
            patched, record["virtualized"] = variant
        members[module["id"]] = record
    info = {"installRoot": name, "members": members, "schemas": checks(bridge, "src/Resources/")}
    products = {"shopware.zip": source.zip_bytes(bridge, name), "bundle.json": encode(info)}
    if patched is not bridge:
        products["virtualized.zip"] = source.zip_bytes(patched, name)
    output(stage / "bundle", products)
    return info


def convert(
    paths,
    directory,
    *,
    key=None,
    host_base=None,
    host_stamp=None,
    client=None,
    preview=False,
    tenant="demo",
    routes=None,
    translate=False,
    observations=None,
):
    if observations and (not observations.is_dir() or not (preview or client)):
        raise ValueError("--observations requires a directory and --preview or --openai")
    if directory.exists():
        raise ValueError("use a new output directory")
    if host_stamp is not None and (
        not host_base or type(host_stamp) is not int or not 0 <= host_stamp <= 2147483647
    ):
        raise ValueError("--host-stamp requires --host-base and a nonnegative 32-bit integer")
    if host_base:
        if host_stamp is None:
            host_stamp = host.build_stamp()
        url = urlsplit(host_base)
        if (
            url.scheme not in ("https", "http")
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
            or re.search(r"""[\s<>"'\\]""", host_base)
        ):
            raise ValueError("invalid host base")
        host_base = host_base.rstrip("/")
    selection = []
    for path in paths:
        if path.is_dir() and directory.resolve().is_relative_to(path.resolve()):
            raise ValueError("choose a destination outside the source tree")
        selection.extend(inputs(path))
    directory.parent.mkdir(parents=True, exist_ok=True)
    results, blobs, issues, owners = [], [], [], set()
    with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
        stage = Path(tmp) / "stage"
        stage.mkdir(mode=0o700)
        for i, path in enumerate(selection):
            dest = stage / f"unit{i + 1}"
            try:
                report, blob = compile_one(
                    path, dest, key, host_base, client, preview, translate, observations, host_stamp
                )
                owner = report["id"]
                if owner.casefold() in owners:
                    raise ValueError("duplicate extension id " + owner)
                owners.add(owner.casefold())
                final = stage / "extensions" / owner
                final.parent.mkdir(exist_ok=True)
                dest.rename(final)
                results.append(report)
                if report["portableDecisions"]:
                    blobs.append((owner, blob))
            except ApiFailure:
                raise
            except (
                OSError,
                ValueError,
                TypeError,
                RuntimeError,
                KeyError,
                zipfile.BadZipFile,
                IndexError,
                ET.ParseError,
                subprocess.SubprocessError,
                AttributeError,
            ) as e:
                import shutil

                if dest.exists():
                    shutil.rmtree(dest)
                issues.append({"source": path.name, "error": type(e).__name__, "detail": str(e)[:250]})
        # Directory traversal, CLI argument order and ZIP order must yield one release.
        results.sort(key=lambda r: r["id"])
        blobs = [blob for _, blob in sorted(blobs)]
        if observations:
            unused = {f.stem for f in observations.glob("*.json")} - {r["id"] for r in results if "inferred" in r}
            if unused:
                issues.append({"source": "observations", "detail": "unmatched extension observations"})
        if blobs:
            try:
                output(stage / "rust", link.build(blobs, tenant, "review", key))
            except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
                issues.append({"source": "rust", "detail": str(exc)[:250]})
        if host_base and any(r.get("hosted") for r in results):
            bus = package.inputs(Path(__file__).parents[1] / "buskit/ZxBus")[1]
            output(stage, {"ZxBus.zip": source.zip_bytes(bus, "ZxBus")})
        try:
            bundle = collection(stage, results, key)
        except (ValueError, KeyError, TypeError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            issues.append({"source": "bundle", "detail": str(exc)[:250]})
            bundle = None
        assembled = None
        if results:
            products, assembled = application.assemble(
                stage, results, key, tenant, [] if routes is None else routes
            )
            from ..apps import catalog
            products["profile.json"] = catalog.project(stage, results, key, products)
            output(stage, products)
        output(stage, {"index.html": overview.render(results, issues, bundle)})
        index = {
            "schema": "transcend.release/1",
            "extensions": results,
            "failed": issues,
            "files": {
                f.relative_to(stage).as_posix(): sha(f.read_bytes())
                for f in sorted(stage.rglob("*"))
                if f.is_file()
            },
        }
        if assembled:
            index["application"] = assembled
        if host_base:
            index["hostStamp"] = host_stamp
        if bundle:
            index["bundle"] = bundle
        if client:
            index["openai"] = {"calls": client.calls, "model": client.model, "usage": client.usage}
        output(stage, {"release.json": encode(index)})
        stage.rename(directory)
    return index


def command(a):
    secret = os.environ.pop("OPENAI_API_KEY", None)
    try:
        if a.ask_key and (not a.openai or not sys.stdin.isatty()):
            raise ValueError("use --ask-key with --openai on a terminal")
        if a.translate and not a.openai:
            raise ValueError("--translate requires --openai")
        if a.preview and a.openai:
            raise ValueError("preview is offline")
        if a.ask_key:
            api_key = getpass.getpass("OpenAI API key: ")
        else:
            api_key = secret
        client = Responses(api_key, a.ai_model, a.ai_calls) if a.openai else None
        key = os.getenv("ZX_UCIR_KEY", "").encode()
        if key and len(key) < 32:
            raise ValueError("use at least 32 bytes of signing key material")
        result = convert(
            a.sources,
            a.out,
            key=key or None,
            client=client,
            preview=a.preview,
            tenant=a.tenant,
            routes=json.loads(a.routes.read_bytes()) if a.routes else None,
            translate=a.translate,
            observations=a.observations,
            host_base=a.host_base,
            host_stamp=a.host_stamp,
        )
        for r in result["extensions"]:
            print(
                r["id"],
                r["target"],
                r["files"],
                "files",
                r["procedures"],
                "gaps",
                len(r["gaps"]),
                "schema errors",
                r.get("schemas", {}).get("errors", []),
            )
        for failure in result["failed"]:
            print(failure, file=sys.stderr)
        print("Release SHA256", sha(encode(result)))
        if (
            result["failed"]
            or result.get("bundle", {}).get("schemas", {}).get("errors")
            or any(
                r["target"] == "unresolved"
                or r["parseErrors"]
                or r.get("hostFailed")
                or r.get("schemas", {}).get("errors")
                or r.get("hosted", {}).get("schemas", {}).get("errors")
                for r in result["extensions"]
            )
        ):
            return 2
        if a.strict and any(
            r["gaps"] or r["parseErrors"] or r.get("schemas", {}).get("errors") or r.get("unvisited")
            for r in result["extensions"]
        ):
            return 1
        return 0
    except (ValueError, OSError, RuntimeError) as e:
        print("convert:", e, file=sys.stderr)
        return 2
    finally:
        if secret is not None:
            os.environ["OPENAI_API_KEY"] = secret
