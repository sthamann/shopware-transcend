"""Stateless HTTP surface for the UCIR compiler. No user PHP or JS is loaded."""

import base64
import functools
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from zx import logic
from zx.ucir import convert, link, package, witness
from zx.ucir.assistant import DEFAULT_MODEL
from zx.ucir.openai_api import ApiFailure, Responses

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "lab/static"
# Remove secrets before launching any parser or runtime subprocess.
KEY = os.environ.pop("OPENAI_API_KEY", "")
MODEL = os.getenv("ZX_OPENAI_MODEL", DEFAULT_MODEL)
MAX_WIRE = 4_000_000
MAX_EXPANDED = 16 << 20
DEMOS = {
    "woo": "ucir/guarded-fee",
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
        "upload": 2_900_000,
        "calls": 4,
    }


def inspect_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = archive.infolist()
        expanded = sum(f.file_size for f in members)
        if not members or len(members) > 2500 or expanded > MAX_EXPANDED:
            raise UserError("Das Archiv ist leer oder überschreitet 2500 Einträge bzw. 16 MiB entpackt.")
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
        return [ROOT / "examples" / DEMOS[name]]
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
        data = base64.b64decode(row["data"], validate=True)
        total += len(data)
        if not data or total > 2_900_000:
            raise UserError("Bitte insgesamt höchstens 2,9 MB auswählen.")
        if not name.lower().endswith(".php"):
            expanded += inspect_zip(data)
        if expanded > MAX_EXPANDED:
            raise UserError("Die entpackten Pakete überschreiten 16 MiB.")
        folder = root / str(i)
        folder.mkdir()
        path = folder / name
        path.write_bytes(data)
        paths.append(path)
    return paths


def run_value(module, entry, args):
    proc = module["procedures"][entry]
    if not proc.get("public") or proc.get("mode") != "local" or not proc.get("body"):
        raise UserError("Kein direkt ausführbares Programm.")
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "value.json"
        path.write_bytes(package.encode({"schema": module["schema"], "procedures": {entry: proc}}))
        wire = json.dumps({"entry": entry, "args": args}).encode()
        raw = subprocess.check_output(
            [link.binary(), "invoke", path], input=wire, timeout=6, stderr=subprocess.DEVNULL
        )
        if len(raw) > 100000:
            raise UserError("Rückgabe zu groß.")
        return json.loads(raw)


def describe(root, row):
    path = root / "extensions" / row["id"]
    module = json.loads((path / "module.json").read_bytes())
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
        methods.append(
            {
                "id": k,
                "name": p["symbol"][:180],
                "mode": p["mode"],
                "kind": kind,
                "language": p.get("language", "php"),
                "params": p["params"][:30],
                "runnable": bool(p["public"] and p["mode"] == "local" and p.get("body")),
                "receiver": '"this"' in json.dumps(p.get("body", [])),
            }
        )
    notes = [str(x.get("why", x.get("reason", x)) if isinstance(x, dict) else x)[:220] for x in row["gaps"][:16]]
    return {
        **{
            k: row[k]
            for k in ("id", "platform", "target", "files", "areas", "capabilities", "portableDecisions", "source")
        },
        "methods": methods[:500],
        "count": len(methods),
        "values": len(value.get("entries", [])),
        "hybrid": len(value.get("hybrid", [])),
        "features": features,
        "decisions": decisions,
        "unvisited": row.get("unvisited", 0),
        "notes": notes,
        "gaps": len(row["gaps"]),
        "errors": len(row.get("schemas", {}).get("errors", [])) + len(row["parseErrors"]),
        "targets": [p.name for p in sorted(path.glob("*.zip"))] + ["extension.ucir", "module.json"],
    }


def simulate(rules, cart):
    if not isinstance(rules, list) or not 1 <= len(rules) <= 100 or not isinstance(cart, dict):
        raise UserError("Bitte einen gültigen Warenkorb und Regeln angeben.")
    if any(r["emit"]["op"] not in ("fee", "discount", "date", "reject") for r in rules):
        raise UserError("Die Simulation unterstützt nur deklarative Regeln.")
    if len(package.encode([rules, cart])) > 128000 or set(cart) - {"items", "checkout"}:
        raise UserError("Bitte nur Positionen und Checkout Daten angeben.")
    return witness.run(rules, [cart])[0]


def compile_request(payload, run=False):
    mode = payload.get("mode", "static")
    if mode not in MODES:
        raise UserError("Unbekannter Modus.")
    with tempfile.TemporaryDirectory(prefix="lab-") as directory:
        root = Path(directory)
        paths = inputs(payload, root)
        out = root / "result"
        if run:
            args = payload["args"]
            if not isinstance(args, dict) or len(json.dumps(args)) > 64000:
                raise UserError("Bitte ein JSON Objekt mit den Parametern angeben.")
            # Regenerate the instructions from the sources, never accept client bytecode.
            index = convert.convert(paths, out)
            owner = payload["owner"]
            if owner not in [r["id"] for r in index["extensions"]]:
                raise UserError("Modul fehlt.")
            module = json.loads((out / "extensions" / owner / "module.json").read_bytes())
            return run_value(module, payload["entry"], args)
        if mode != "static" and not KEY:
            raise UserError("OpenAI ist nicht eingerichtet.")
        client = Responses(KEY, MODEL, 4, timeout=30) if mode != "static" else None
        index = convert.convert(paths, out, client=client, translate=mode == "translate")
        rows = [describe(out, r) for r in index["extensions"]]
        if not rows:
            raise UserError("Keine Erweiterung übersetzbar. Bitte Paketstruktur und Manifest prüfen.")
        files = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
        data = package.source.zip_bytes(files)
        if len(data) > 2_950_000:
            raise UserError(
                "Das fertige Paket ist zu groß für den Webdownload. Kleinere Auswahl oder lokale CLI verwenden."
            )
        result = {
            "rows": rows,
            "failed": [x.get("source", "?") for x in index["failed"]],
            "sha": package.sha(files["release.json"]),
            "bytes": len(data),
            "bundle": index.get("bundle", {}).get("installRoot"),
            "ai": index.get("openai"),
            "rules": json.loads(files.get("rust/plan.json", b"{}")).get("rules", []),
            "archive": base64.b64encode(data).decode(),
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
        return demo("static")
    if method == "POST" and path in ("/api/compile", "/api/run", "/api/simulate"):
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
        if path == "/api/compile" and payload.get("demo") in DEMOS and payload.get("mode") in MODES:
            return demo(payload["mode"], payload["demo"])
        return compile_request(payload, path == "/api/run")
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
        if len(body) > 4_350_000:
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
            ("Content-Length", str(len(body))),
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
    return [body]


if __name__ == "__main__" and sys.argv[1:] == ["--check"]:
    assert all(status()[k] for k in ("compiler", "rust", "ui", "xml"))
    result = demo("static")
    assert result["rows"][0]["values"] > 0
    print("Transcend compiler ready")
