"""Stateless HTTP surface for the UCIR compiler. No user PHP or JS is loaded."""

import base64
import functools
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from zx import logic
from zx.ucir import (
    application,
    convert,
    explore,
    infer,
    link,
    package,
    replay,
    specialize,
    witness,
)
from zx.ucir.assistant import DEFAULT_MODEL
from zx.ucir.openai_api import ApiFailure, Responses

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "lab/static"
# Remove secrets before launching any parser or runtime subprocess.
KEY = os.environ.pop("OPENAI_API_KEY", "")
MODEL = os.getenv("ZX_OPENAI_MODEL", DEFAULT_MODEL)
MAX_WIRE = 4_000_000
MAX_UPLOAD = 32 << 20
MAX_EXPANDED = 96 << 20
MAX_RESULT = 128 << 20
DEMOS = {
    "woo": "ucir/guarded-fee",
    "magento": ROOT / "tests/fixtures/magento/Acme_GiftRule",
    "all": None,
    "shopware": "SwagExamplePlugin.roundtrip.zip",
    "app": "SwagCompleteApp.roundtrip.zip",
}
STATIC_TYPES = {
    "/": "text/html",
    "/lab.css": "text/css",
    "/lab.js": "text/javascript",
    "/mark.svg": "image/svg+xml",
}
MODES = ("static", "discover", "translate")


class UserError(ValueError):
    pass


def status():
    return {
        "compiler": logic.analyzer_ready(),
        "rust": link.binary().is_file(),
        "ui": bool(shutil.which("node") and (ROOT / "zx/analyzer/node_modules/typescript").is_dir()),
        "xml": bool(shutil.which("xmllint")),
        "openai": bool(KEY),
        "model": MODEL,
        "upload": MAX_UPLOAD,
        "stream": 1,
        "linkage": 2,
        "state": True,
        "application": application.SCHEMA,
        "providers": True,
        "fragments": True,
        "specialize": bool(KEY),
        "learn": bool(KEY),
        "calls": 4,
    }


def inspect_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = archive.infolist()
        expanded = sum(f.file_size for f in members)
        if not members or len(members) > 12000 or expanded > MAX_EXPANDED:
            raise UserError("Das Archiv ist leer oder überschreitet 12000 Einträge bzw. 96 MiB entpackt.")
        for f in members:
            if f.flag_bits & 1:
                raise UserError("Verschlüsselte Archive werden nicht unterstützt.")
            parts = Path(f.filename).parts
            if any(
                k.lower() in (".git", ".env", "auth.json", "id_rsa")
                or k.lower().startswith(".env.")
                or k.lower().endswith((".pem", ".p12", ".key"))
                for k in parts
            ):
                raise UserError("Bitte Zugangsdaten und lokale Konfiguration aus dem Paket entfernen.")
        package.archive(data)
    return expanded


def inputs(payload, root):
    if payload.get("demo"):
        name = payload["demo"]
        if name not in DEMOS:
            raise UserError("Unbekanntes Beispiel.")
        selection = ("shopware", "app", "woo", "magento") if name == "all" else (name,)
        return [ROOT / "examples" / DEMOS[key] for key in selection]
    rows = payload.get("files")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 6:
        raise UserError("Bitte ein bis sechs Pakete auswählen.")
    total = expanded = 0
    paths = []
    for i, row in enumerate(rows):
        name = row["name"]
        if not isinstance(name, str) or not re.fullmatch(
            r"[^/\\:\x00-\x1f]{1,140}\.(zip|ucir|php)", name, re.IGNORECASE
        ):
            raise UserError("Zulässig sind ZIP, UCIR und PHP.")
        data = row["data"] if isinstance(row["data"], bytes) else base64.b64decode(row["data"], validate=True)
        total += len(data)
        if not data or total > MAX_UPLOAD:
            raise UserError("Bitte insgesamt höchstens 32 MiB auswählen.")
        if not name.lower().endswith(".php"):
            expanded += inspect_zip(data)
        if expanded > MAX_EXPANDED:
            raise UserError("Die entpackten Pakete überschreiten 96 MiB.")
        folder = root / str(i)
        folder.mkdir()
        path = folder / name
        path.write_bytes(data)
        paths.append(path)
    return paths


def infer_behavior(module, payload):
    if not KEY:
        raise UserError("OpenAI ist nicht eingerichtet.")
    if payload.get("source") != module["sourceDigest"]:
        raise UserError("Die Quellen haben sich geändert.")
    cases = payload["cases"]
    try:
        infer.prepare(cases)
        if not isinstance(payload.get("probe"), dict) or set(payload["probe"]) != set(cases[0]["args"]):
            raise UserError("Die zusätzliche Eingabe muss die gleichen Parameternamen haben.")
    except UserError:
        raise
    except ValueError as exc:
        raise UserError(
            "Mindestens vier verschiedene Eingaben und je zwei unterschiedliche Ergebnisse für Lernen und Blindtest angeben."
        ) from exc
    client = Responses(KEY, MODEL, 3, timeout=30)
    trace = {"schema": "transcend.observations/1", "source": payload["source"], "entries": {"behavior": cases}}
    learned, report = infer.learn(module, trace, client)
    result = {"report": report, "calls": client.calls, "model": MODEL}
    if learned["procedures"]:
        result["module"] = learned
        result["probe"] = replay.invoke(learned, "behavior", payload["probe"], [])
    return result


def describe(root, row):
    path = root / "extensions" / row["id"]
    module = json.loads((path / "linked.module.json").read_bytes())
    contract = json.loads((path / "contract.json").read_bytes())
    view = json.loads((path / "interface.json").read_bytes())
    fragments = []
    for template in view["templates"]:
        if "entry" not in template:
            continue
        fragment = {k: template[k] for k in ("entry", "path", "sample", "translations", "omitted", "slots")}
        if len(package.encode(fragment)) < 12000:
            fragments.append(fragment)
        if len(fragments) >= 24:
            break
    sites = {}
    for site in contract["sites"]:
        label = site.get("receiverType", "")
        hint = (label + " · " if label else "") + site["symbol"]
        sites.setdefault(site["from"], {})[hint] = True
    value = row.get("virtualized", {})
    features = []
    if (path / "features.json").exists():
        features = json.loads((path / "features.json").read_bytes())["features"][:20]
    manifest = json.loads((path / "manifest.json").read_bytes())
    decisions = [
        {
            "status": v["status"],
            "entry": v["entry"],
            "cases": v.get("cases", 0),
            "attempts": [{"verdict": a.get("outcome"), "reason": a.get("reason")} for a in v.get("attempts", [])],
        }
        for v in manifest.get("assistant", {}).get("entries", [])
    ]
    methods = []
    for k, p in module["procedures"].items():
        kind = "rust" if k in value.get("entries", []) else "hybrid" if k in value.get("hybrid", []) else "host"
        if k in value.get("calls", []):
            kind = "service"
        scope = p["symbol"].rpartition("::")[0]
        methods.append(
            {
                "id": k,
                "scope": package.sha(package.encode([p["file"], scope]))[:20] if scope else None,
                "writes": contract["methods"][k]["writes"],
                "handles": contract["methods"][k]["handles"],
                "reason": p.get("hostReason", "")[:128],
                "name": p["symbol"][:180],
                "mode": p["mode"],
                "kind": kind,
                "language": p.get("language", "php"),
                "params": p["params"][:30],
                "runnable": bool(p["public"] and p.get("body") and len(p["params"]) <= 30),
                "fields": contract["methods"][k]["receiverFields"][:48],
                "receiver": contract["methods"][k]["state"],
                "needs": contract["methods"][k]["host"][:40],
                "links": contract["methods"][k]["calls"],
                "sites": list(sites.get(k, {}))[:20],
            }
        )
    notes = [str(x.get("why", x.get("reason", x)) if isinstance(x, dict) else x)[:220] for x in row["gaps"][:16]]
    return {
        **{
            k: row[k]
            for k in ("id", "platform", "target", "files", "areas", "capabilities", "portableDecisions", "source")
        },
        "methods": methods,
        "interface": {
            **{k: view[k][:100] for k in ("fields", "screens", "events")},
            "fragments": fragments,
            "counts": row["interface"],
        },
        "linkage": contract["summary"],
        "count": len(methods),
        "values": len(value.get("entries", [])),
        "hybrid": len(value.get("hybrid", [])),
        "calls": len(value.get("calls", [])),
        "diagnostics": [
            {"area": label, "file": x["file"], "message": x["message"][:200]}
            for key, label in (("parseErrors", "Quellcode"), ("declarationDiagnostics", "Typdefinition"))
            for x in row.get(key, [])[:30]
        ],
        "features": features,
        "decisions": decisions,
        "unvisited": row.get("unvisited", 0),
        "notes": notes,
        "gaps": len(row["gaps"]),
        "errors": len(row.get("schemas", {}).get("errors", [])) + len(row["parseErrors"]),
        "targets": [p.name for p in sorted(path.glob("*.zip"))]
        + [
            "extension.ucir",
            "module.json",
            "linked.module.json",
            "contract.json",
            "interface.json",
            "interface.module.json",
        ],
    }


def simulate(rules, cart):
    if not isinstance(rules, list) or not 1 <= len(rules) <= 100 or not isinstance(cart, dict):
        raise UserError("Bitte einen gültigen Warenkorb und Regeln angeben.")
    if any(r["emit"]["op"] not in ("fee", "discount", "date", "reject") for r in rules):
        raise UserError("Die Simulation unterstützt nur deklarative Regeln.")
    if len(package.encode([rules, cart])) > 128000 or set(cart) - {"items", "checkout"}:
        raise UserError("Bitte nur Positionen und Checkout Daten angeben.")
    return witness.run(rules, [cart])[0]


@functools.lru_cache(maxsize=12)
def sample_program(sample, owner, program):
    # Only the bundled public examples can be cached.
    release = package.archive(base64.b64decode(demo("static", sample)["archive"]))
    if not any(r["id"] == owner for r in demo("static", sample)["rows"]):
        raise UserError("Modul fehlt.")
    return json.loads(release["extensions/" + owner + "/" + program])


def dispatch_request(payload, paths, out, run, binary):
    frame = payload.get("transaction", {})
    if not isinstance(frame, dict) or len(application.compact(frame)) > 384000:
        raise UserError("Bitte eine gültige Transaktion unter 384 KB eingeben.")
    if payload.get("demo") and not payload.get("routes"):
        sample = demo("static", payload["demo"])
        bundle = package.archive(base64.b64decode(sample["archive"]))
        image = bundle["application.json"]
        out.mkdir()
        (out / "catalog.json").write_bytes(bundle["catalog.json"])
        if "rust/plan.json" in bundle:
            (out / "rust").mkdir()
            (out / "rust/plan.json").write_bytes(bundle["rust/plan.json"])
        path = out / "application.json"
        path.write_bytes(image)
    else:
        convert.convert(paths, out, routes=payload.get("routes"))
        path = out / "application.json"
        image = path.read_bytes()
    if package.sha(image) != payload.get("pin"):
        raise UserError("Diese Transaktion gehört zu einem anderen Build.")
    if run == "specialize":
        if not KEY:
            raise UserError("OpenAI ist nicht eingerichtet.")
        try:
            report, artifacts = specialize.specialize(
                out, payload["pin"], payload["recordings"], Responses(KEY, MODEL, 3, timeout=30)
            )
        except (ValueError, TypeError, KeyError) as exc:
            raise UserError(
                "Bitte vier bis 32 gültige Transaktionen mit jeweils genau einem passenden Aufruf und unterschiedlichen Ergebnissen für beide Gruppen auswählen."
            ) from exc
        archive = package.source.zip_bytes(artifacts) if artifacts else b""
        if len(archive) > MAX_RESULT:
            raise UserError("Bitte für große Kandidaten die CLI verwenden.")
        return {"report": report, "archive": archive if binary else base64.b64encode(archive).decode()}
    if run == "explore":
        if not KEY:
            raise UserError("OpenAI ist nicht eingerichtet.")
        return explore.plan(out, Responses(KEY, MODEL, 3, timeout=30))
    return application.dispatch(path, frame)


def compile_request(payload, run=False, *, binary=False):
    mode = payload.get("mode", "static")
    if mode not in MODES:
        raise UserError("Unbekannter Modus.")
    routes = payload.get("routes", [])
    if not isinstance(routes, list) or len(routes) > 256 or len(application.compact(routes)) > 64000:
        raise UserError("Bitte höchstens 256 Verbindungen als JSON Liste übergeben.")
    with tempfile.TemporaryDirectory(prefix="lab-") as directory:
        root = Path(directory)
        paths = inputs(payload, root)
        out = root / "result"
        if run in ("dispatch", "explore", "specialize"):
            return dispatch_request(payload, paths, out, run, binary)
        if run:
            args = payload.get("args", {})
            if not isinstance(args, dict) or len(json.dumps(args)) > 64000:
                raise UserError("Bitte ein JSON Objekt mit den Parametern angeben.")
            # Regenerate the instructions from the sources, never accept client bytecode.
            owner = payload["owner"]
            program = "interface.module.json" if payload.get("interface") else "linked.module.json"
            if payload.get("demo"):
                module = sample_program(payload["demo"], owner, program)
            else:
                index = convert.convert(paths, out)
                if owner not in [r["id"] for r in index["extensions"]]:
                    raise UserError("Modul fehlt.")
                module = json.loads((out / "extensions" / owner / program).read_bytes())
            if payload.get("session") is not None and run != "learn":
                try:
                    replay.check(module, payload["session"])
                    return {"verified": True}
                except (KeyError, ValueError, TypeError) as exc:
                    raise UserError(
                        "Der Test passt nicht zu dieser Quelle oder die Ausführung weicht ab."
                    ) from exc
            if run == "learn":
                return infer_behavior(module, payload)
            if payload.get("source", module["sourceDigest"]) != module["sourceDigest"]:
                raise UserError("Der Test gehört zu einer anderen Quelle.")
            try:
                return replay.invoke(module, payload["entry"], args, payload.get("answers", []))
            except ValueError as exc:
                raise UserError("Ungültige Testeingabe oder Methode.") from exc
        if mode != "static" and not KEY:
            raise UserError("OpenAI ist nicht eingerichtet.")
        client = Responses(KEY, MODEL, 4, timeout=30) if mode != "static" else None
        index = convert.convert(paths, out, client=client, translate=mode == "translate", routes=routes)
        rows = [describe(out, r) for r in index["extensions"]]
        if not rows:
            raise UserError("Keine Erweiterung übersetzbar. Bitte Paketstruktur und Manifest prüfen.")
        files = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
        data = package.source.zip_bytes(files)
        if len(data) > MAX_RESULT:
            raise UserError(
                "Das fertige Paket ist zu groß für den Webdownload. Kleinere Auswahl oder lokale CLI verwenden."
            )
        result = {
            "rows": rows,
            "failed": [x.get("source", "?") for x in index["failed"]],
            "sha": package.sha(files["release.json"]),
            "bytes": len(data),
            "bundle": index.get("bundle", {}).get("installRoot"),
            "application": {**index["application"], "bindings": json.loads(files["catalog.json"])["bindings"]},
            "ai": index.get("openai"),
            "rules": json.loads(files.get("rust/plan.json", b"{}")).get("rules", []),
            "archive": data if binary else base64.b64encode(data).decode(),
        }
        return result


@functools.lru_cache(maxsize=6)
def demo(mode, name="shopware"):
    # Fixed public sample only. Uploads and their results are never cached.
    return compile_request({"demo": name, "mode": mode})


def route(env):
    method, path = env["REQUEST_METHOD"], env["PATH_INFO"]
    if method == "GET" and path in STATIC_TYPES:
        asset = "index.html" if path == "/" else path[1:]
        return STATIC_TYPES[path], (STATIC / asset).read_bytes()
    if method == "GET" and path == "/api/status":
        return status()
    if method == "GET" and path == "/api/example":
        if env.get("QUERY_STRING") == "demo=all":
            return {k: v for k, v in demo("static", "all").items() if k != "archive"}
        return demo("static")
    if method == "POST" and path in (
        "/api/compile",
        "/api/run",
        "/api/simulate",
        "/api/learn",
        "/api/dispatch",
        "/api/explore",
        "/api/specialize",
    ):
        origin = env.get("HTTP_ORIGIN")
        if (
            origin
            and urlsplit(origin).netloc != env.get("HTTP_HOST")
            and env.get("HTTP_SEC_FETCH_SITE") != "same-origin"
        ):
            raise UserError("Die Anfrage gehört nicht zu diesem Host.")
        if env.get("CONTENT_TYPE", "").split(";")[0] != "application/json" or env.get("HTTP_X_TRANSCEND") != "1":
            raise UserError("Ungültige Anfrage.")
        size = int(env.get("CONTENT_LENGTH") or "0")
        if not 1 <= size <= MAX_WIRE:
            raise UserError("Die Anfrage ist zu groß oder leer.")
        payload = json.loads(env["wsgi.input"].read(size))
        if not isinstance(payload, dict):
            raise UserError("Ungültige Daten.")
        if path == "/api/simulate":
            return simulate(payload["rules"], payload["cart"])
        if (
            path == "/api/compile"
            and not payload.get("routes")
            and payload.get("demo") in DEMOS
            and payload.get("mode") in MODES
        ):
            return demo(payload["mode"], payload["demo"])
        return compile_request(
            payload,
            {
                "/api/learn": "learn",
                "/api/run": "run",
                "/api/dispatch": "dispatch",
                "/api/explore": "explore",
                "/api/specialize": "specialize",
            }.get(path),
        )
    raise UserError("Unbekannter Pfad.")


def app(env, start_response):
    status_line = "200 OK"
    mime = "application/json"
    try:
        response = route(env)
        if isinstance(response, tuple):
            mime, body = response
        else:
            body = json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode()
        if len(body) > 4_350_000 and env["PATH_INFO"] != "/api/compile":
            raise UserError("Ergebnis zu groß. Bitte weniger Pakete auswählen.")
    except ApiFailure as exc:
        status_line = "502 Bad Gateway"
        body = json.dumps(
            {
                "error": str(exc)
                if str(exc).startswith("OpenAI ")
                else "OpenAI konnte die Anfrage nicht bearbeiten."
            }
        ).encode()
    except UserError as exc:
        status_line = "400 Bad Request"
        body = json.dumps({"error": str(exc)}).encode()
    except Exception:  # noqa: BLE001  Keep source, paths and provider data out of HTTP errors.
        status_line = "422 Unprocessable Entity"
        body = b'{"error":"Paket oder Eingabe ungueltig. Bitte Originaldatei und Dateiformat pruefen."}'
    start_response(
        status_line,
        [
            ("Content-Type", mime + "; charset=utf-8"),
            *([("Content-Length", str(len(body)))] if len(body) < 4_000_000 else []),
            ("Cache-Control", "private, no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "no-referrer"),
            (
                "Content-Security-Policy",
                "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'none'",
            ),
        ],
    )
    return (body[i : i + 131072] for i in range(0, len(body), 131072))


if __name__ == "__main__" and sys.argv[1:] == ["--check"]:
    assert all(status()[k] for k in ("compiler", "rust", "ui", "xml"))
    result = demo("static")
    assert result["rows"][0]["values"] > 0
    print("Transcend compiler ready")


# Single transfer per socket. No client upload IDs, shared storage or worker affinity.
CHUNK = 256 << 10
SLOTS = threading.BoundedSemaphore(2)


async def receive_files(receive):
    import asyncio

    first = await asyncio.wait_for(receive(), 12)
    header = first.get("text", "")
    if not 0 < len(header) <= 256000:
        raise UserError("Ungültige Paketbeschreibung.")
    payload = json.loads(header)
    files = payload["files"]
    if (
        payload.get("demo")
        or not 1 <= len(files) <= 6
        or payload["action"] not in ("compile", "run", "learn", "dispatch", "explore", "specialize")
    ):
        raise UserError("Ungültige Übertragung.")
    if (
        any(type(f.get("size")) is not int or f["size"] <= 0 for f in files)
        or sum(f["size"] for f in files) > MAX_UPLOAD
    ):
        raise UserError("Höchstens 32 MiB übertragen.")
    for f in files:
        buf = bytearray()
        while len(buf) < f["size"]:
            part = (await asyncio.wait_for(receive(), 15)).get("bytes")
            if not part or len(part) != min(CHUNK, f["size"] - len(buf)):
                raise UserError("Datenblock fehlt oder hat eine falsche Länge.")
            buf.extend(part)
        f["data"] = bytes(buf)
    return payload


async def stream(scope, receive, send):
    import asyncio

    headers = dict(scope["headers"])
    origin = urlsplit(headers.get(b"origin", b"").decode("ascii"))
    if (
        scope["path"] != "/api/stream"
        or not origin.netloc
        or origin.netloc != headers.get(b"host", b"").decode("ascii")
        or origin.scheme != "https"
        and origin.hostname not in ("localhost", "127.0.0.1")
        or "transcend.v1" not in scope.get("subprotocols", [])
    ):
        await send({"type": "websocket.close", "code": 1008})
        return
    if (await receive())["type"] != "websocket.connect":
        return
    await send({"type": "websocket.accept", "subprotocol": "transcend.v1"})
    try:
        payload = await asyncio.wait_for(receive_files(receive), 60)
        await send({"type": "websocket.send", "text": '{"accepted":true}'})
        if not SLOTS.acquire(blocking=False):
            raise UserError("Alle Compiler sind belegt. Bitte kurz warten.")
        try:
            result = await asyncio.to_thread(
                compile_request,
                payload,
                payload["action"] if payload["action"] != "compile" else None,
                binary=True,
            )
        finally:
            SLOTS.release()
        archive = result.pop("archive", b"")
        meta = json.dumps(
            {"size": len(archive), "digest": package.sha(archive), "result": result}, separators=(",", ":")
        ).encode()
        if len(meta) > 8 << 20:
            raise UserError("Die Methodenliste ist zu groß.")
        await send({"type": "websocket.send", "text": json.dumps({"metadata": len(meta)})})
        for data in (meta, archive):
            for i in range(0, len(data), CHUNK):
                await send({"type": "websocket.send", "bytes": data[i : i + CHUNK]})
    except Exception as exc:  # noqa: BLE001
        message = str(exc) if isinstance(exc, UserError) else "Übertragung oder Übersetzung fehlgeschlagen."
        await send({"type": "websocket.send", "text": json.dumps({"error": message})})
    await send({"type": "websocket.close", "code": 1000})


async def asgi(scope, receive, send):

    if scope["type"] == "websocket":
        return await stream(scope, receive, send)
    if scope["type"] == "http":
        await http_handler()(scope, receive, send)


@functools.lru_cache(maxsize=1)
def http_handler():
    from uvicorn.middleware.wsgi import WSGIMiddleware

    return WSGIMiddleware(app, workers=2)
