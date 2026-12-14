"""One read-only projection for the CLI, MCP and a loopback browser session."""

import json
import secrets
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .graph import graph
from .runtime import compact, require, strict


class Surface:
    def __init__(self, app, cart=None, journal=None, scope="default"):
        self.app, self.cart, self.journal, self.scope = app, cart, journal, scope

    def snapshot(self):
        if self.journal:
            self.journal.target()
            return self.journal.snapshot(self.scope)
        return 0, {}

    def describe(self):
        self.snapshot()
        return {
            "binding": self.app.id,
            "subject": self.app.policy["subject"],
            "tenant": self.app.tenant,
            "mode": "preview",
            "graph": graph(self.app.profile, self.app.contract, self.app.policy),
            "canCommit": False,
            "actions": {k: v for k, v in self.app.schemas.items() if k != "preview_checkout" or self.cart},
            "scope": self.scope,
            "cartRevision": self.cart["revision"] if self.cart else None,
        }

    def preview(self, action, args):
        revision, state = self.snapshot()
        spec = self.app.policy.get("actions", {}).get(action, {})
        if self.journal and (spec.get("stateful") or spec.get("delivery")):
            proposal, _ = self.journal.proposal(action, args, self.scope)
            plan = proposal["plan"]
            return {
                "binding": self.app.id,
                "action": action,
                "value": plan["value"],
                "revision": plan["revision"],
                "scope": self.scope,
                "canCommit": False,
                "proposedEffects": len(plan["effects"]),
                "proposal": proposal,
            }
        response = self.app.preview(action, args, self.cart, state)
        return {
            "binding": self.app.id,
            "action": action,
            "revision": revision,
            "canCommit": False,
            "scope": self.scope,
            "proposedEffects": len(response["effects"]),
            **{k: response[k] for k in ("value", "cart", "cartDigest") if k in response},
            "events": response.get("scope", [t["owner"] for t in response.get("trace", [])]),
        }


def mcp(surface):
    """JSON-RPC stdio. No guest-provided descriptions, arbitrary frames, mutations or outbound HTTP."""
    for line in sys.stdin.buffer:
        req = {}
        try:
            require(len(line) <= 131072, "request limit")
            raw = strict(line)
            require(isinstance(raw, dict) and raw.get("jsonrpc") == "2.0", "invalid request")
            req = raw
            if "id" not in req:
                continue
            method = req["method"]
            params = req.get("params", {})
            if method == "initialize":
                result = {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "transcend-profiles", "version": "1.0.0"},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {
                    "tools": [
                        {
                            "name": k,
                            "inputSchema": v,
                            "annotations": {
                                "readOnlyHint": True,
                                "destructiveHint": False,
                                "openWorldHint": "provider"
                                in surface.app.policy.get("actions", {}).get(k, {}),
                            },
                            "description": (
                                "Preview net fee proposals and date fields only. Not a final order total."
                                if k == "preview_checkout"
                                else "Simulate the approved action. No commit."
                            ),
                        }
                        for k, v in surface.describe()["actions"].items()
                    ]
                }
            elif method == "tools/call":
                data = surface.preview(params["name"], params.get("arguments", {}))
                result = {
                    "structuredContent": data,
                    "isError": False,
                    "content": [{"type": "text", "text": compact(data).decode()}],
                }
            else:
                print(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": req["id"],
                            "error": {"code": -32601, "message": "Method not found"},
                        }
                    ),
                    flush=True,
                )
                continue
            reply = {"result": result}
        except Exception:
            reply = {"error": {"code": -32602, "message": "Invalid request or unavailable profile"}}
        print(json.dumps({"jsonrpc": "2.0", "id": req.get("id"), **reply}), flush=True)


def server(surface, port=0):
    token = secrets.token_urlsafe(32)
    page = Path(__file__).with_name("client.html").read_bytes().replace(b"__NONCE__", token.encode())

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, code, body=b"", mime="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'nonce-"
                + token
                + "'; connect-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
            )
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path != "/" or self.headers.get("Host") != host:
                return self.respond(403)
            self.respond(200, page, "text/html")

        def do_POST(self):
            if (
                self.path != "/preview"
                or self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or self.headers.get("X-Session") != token
                or self.headers.get("Content-Type") != "application/json"
            ):
                return self.respond(403)
            try:
                size = int(self.headers["Content-Length"])
                require(0 < size <= 131072, "invalid body")
                args = strict(self.rfile.read(size))
                data = surface.describe() if args == {} else surface.preview(args["action"], args["args"])
                self.respond(200, compact(data))
            except Exception:
                self.respond(400, b'{"error":"Preview unavailable. Check fields, policy and release."}')

    http = HTTPServer(("127.0.0.1", port), Handler)
    host = "127.0.0.1:" + str(http.server_port)
    return http
