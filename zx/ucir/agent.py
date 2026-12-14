"""Read-only MCP stdio endpoint for the linked checkout contract. No order writes."""

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from .link import binary
from .package import sha


def main():
    directory = Path(sys.argv[1])
    path = directory / "plan.json"
    raw = path.read_bytes()
    plan = json.loads(raw)
    tool = json.loads((directory / "checkout.tool.json").read_bytes())
    tool["description"] = "Partial rule plan only. Use zx app mcp for the installed checkout preview."
    # Freeze the tenant and cart at launch. A caller supplies only the checkout values.
    cart = json.loads(Path(sys.argv[2]).read_bytes())
    if cart["tenant"] != plan["tenant"] or cart["currency"] != plan["currency"]:
        raise ValueError("cart belongs to another profile")
    if subprocess.check_output([binary(), "check", path], text=True).strip() != sha(raw):
        raise ValueError("plan changed")
    for line in sys.stdin:
        ident = None
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                raise ValueError("invalid request")
            if "id" not in request:
                continue
            ident = request["id"]
            method = request["method"]
            params = request.get("params", {})
            if method == "initialize":
                result = {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "transcend", "version": "0.1.0"},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": [tool]}
            elif method == "tools/call" and params["name"] == tool["name"]:
                args = params.get("arguments", {})
                if not isinstance(args, dict) or set(args) - set(tool["inputSchema"]["properties"]):
                    raise ValueError("unknown field")
                if path.read_bytes() != raw:
                    raise ValueError("relaunch after relinking")
                data = dict(
                    cart, checkout={"today": datetime.now(timezone.utc).date().isoformat(), "fields": args}
                )
                out = json.loads(
                    subprocess.check_output([binary(), "run", path], input=json.dumps(data).encode(), timeout=10)
                )
                if out["plan"] != sha(raw):
                    raise ValueError("plan changed during evaluation")
                out["scope"] = "partial-plan"
                out["canCommit"] = False
                result = {"content": [{"type": "text", "text": json.dumps(out)}], "isError": bool(out["errors"])}
            else:
                print(
                    json.dumps(
                        {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "Method not found"}}
                    ),
                    flush=True,
                )
                continue
            reply = {"result": result}
        except (ValueError, KeyError, TypeError, subprocess.SubprocessError, OSError):
            reply = {"error": {"code": -32602, "message": "Invalid request or unavailable decision"}}
        print(json.dumps({"jsonrpc": "2.0", "id": ident, **reply}), flush=True)


if __name__ == "__main__":
    main()
