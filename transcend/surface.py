"""A single presentation contract shared by interactive forms and machine callers."""

import sys
import json
from .model import encode, decode, check


class Surface:
    def __init__(self, machine, instance=None):
        self.machine = machine
        self.instance = instance
        check(not instance or instance.machine.id == machine.id, "different instance")

    def tools(self):
        return self.machine.tools()

    def preview(self, name, args):
        result = (self.instance or self.machine).preview(name, args)
        if result["status"] == "suspended":
            return {"status": "suspended", "port": result["request"]["port"]}
        record = result["record"]
        return {
            "action": name,
            "result": record["result"],
            "binding": record["binding"],
            "approval": result["approval"],
            "effects": [e["port"] for e in record["effects"]],
            "canCommit": False,
        }


def mcp(surface):
    for line in sys.stdin.buffer:
        obj = {}
        try:
            check(len(line) <= 1 << 20, "input limit")
            raw = decode(line)
            check(isinstance(raw, dict) and raw.get("jsonrpc") == "2.0", "invalid envelope")
            obj = raw
            if "id" not in obj:
                continue
            method = obj["method"]
            if method == "initialize":
                result = {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "transcend", "version": "2.0.0-draft"},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": surface.tools()}
            elif method == "tools/call":
                params = obj["params"]
                data = surface.preview(params["name"], params.get("arguments", {}))
                result = {
                    "content": [{"type": "text", "text": encode(data).decode()}],
                    "structuredContent": data,
                    "isError": False,
                }
            else:
                print(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": obj["id"],
                            "error": {"code": -32601, "message": "Unknown method"},
                        }
                    ),
                    flush=True,
                )
                continue
            response = {"result": result}
        except Exception as e:
            response = {
                "error": {
                    "code": -32602,
                    "message": str(e)[:200] if isinstance(e, ValueError) else "Invalid request",
                }
            }
        print(json.dumps({"jsonrpc": "2.0", "id": obj.get("id"), **response}), flush=True)


def form(surface):
    tools = surface.tools()
    for i, tool in enumerate(tools):
        print(i, tool["name"])
    name = tools[int(input("Select action > "))]

    def collect(s, path):
        if s["type"] == "object":
            return {k: collect(v, path + k + ".") for k, v in s["properties"].items()}
        value = input(path[:-1] + " (" + s["type"] + ") > ")
        return value if s["type"] == "string" else decode(value)

    return surface.preview(name["name"], collect(name["inputSchema"], ""))
