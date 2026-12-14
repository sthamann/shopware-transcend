"""Optional end-to-end consumer. Run with the Python MCP SDK after the demo."""

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check(dest):
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "zx",
            "app",
            "mcp",
            str(dest / "local.tapp"),
            "--policy",
            str(dest / "operator.json"),
            "--sha256",
            json.loads((dest / "installation.json").read_text())["pin"],
            "--journal",
            str(dest / "second.sqlite"),
            "--cart",
            "examples/apps/cart.json",
        ],
    )
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
        await client.initialize()
        tools = {t.name for t in (await client.list_tools()).tools}
        assert tools == {"can_publish", "storage_cost", "toggle_follow", "preview_checkout"}
        for action, args, expected in [
            ("can_publish", {"pages": 7, "reviewed": True}, True),
            ("storage_cost", {"pages": 20}, 41),
            ("toggle_follow", {}, False),
            ("preview_checkout", {}, 250),
        ]:
            reply = await client.call_tool(action, arguments=args)
            data = reply.structuredContent
            assert not reply.isError and not data["canCommit"]
            value = data["value"]
            assert (value["fees"][0]["net"] if action == "preview_checkout" else value) == expected
            print(action, expected)


if __name__ == "__main__":
    asyncio.run(check(Path(sys.argv[1])))
