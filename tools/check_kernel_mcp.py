"""Optional end-to-end test. Run with a Python environment containing the MCP SDK."""

import asyncio
import sys
import tempfile
import subprocess
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def run():
    with tempfile.TemporaryDirectory() as d:
        path = Path(d)
        for app in ("render", "publisher", "signal"):
            subprocess.run(
                [
                    sys.executable,
                    "-S",
                    "-m",
                    "transcend",
                    "build",
                    f"examples/kernel/{app}.json",
                    "-o",
                    str(path / (app + ".tapp")),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )
        command = StdioServerParameters(
            command=sys.executable,
            args=[
                "-S",
                "-m",
                "transcend",
                "author",
                str(path / "publisher.tapp"),
                "--provider",
                str(path / "render.tapp"),
                "-o",
                str(path / "out"),
            ],
        )
        async with stdio_client(command) as (r, w), ClientSession(r, w) as c:
            await c.initialize()
            print([t.name for t in (await c.list_tools()).tools])

            async def call(name, **kwargs):
                out = await c.call_tool(name, arguments=kwargs)
                assert not out.isError, out
                return out.structuredContent

            base = (await call("catalog"))["base"]["version"]
            [match] = (await call("discover", version=base, port="compose"))["matches"]
            segment = await call("slice", version=match["provider"], action=match["entry"])
            version = (
                await call(
                    "compose",
                    base=base,
                    port="compose",
                    provider=match["provider"],
                    entry=match["entry"],
                    namespace="source",
                )
            )["version"]
            result = await call(
                "simulate", version=version, action="publish", input={"value": "ready"}, answers={}
            )
            assert result["record"]["result"] == "Update ready"
            print("Composed:", version, result["record"]["trace"])
            impl = segment["symbols"]["actions"]["render"]
            impl["return"] = "$in.value"
            report = await call(
                "revise",
                base=version,
                edits=[{"section": "actions", "name": "source__render", "value": impl}],
            )
            result = await call(
                "simulate", version=report["after"], action="publish", input={"value": "ready"}, answers={}
            )
            assert result["record"]["result"] == "ready"
            print("Revised:", report["after"], report["affected"])
        command = StdioServerParameters(
            command=sys.executable,
            args=[
                "-S",
                "-m",
                "transcend",
                "mcp",
                str(path / "signal.tapp"),
                "--policy",
                "examples/kernel/signal.policy.json",
            ],
        )
        async with stdio_client(command) as (r, w), ClientSession(r, w) as c:
            await c.initialize()
            print([t.name for t in (await c.list_tools()).tools])
            toggle = (await c.call_tool("toggle", arguments={})).structuredContent
            current = (await c.call_tool("inspect", arguments={})).structuredContent
            assert toggle["canCommit"] is False
            assert toggle["result"] == {"enabled": True, "revision": 1}
            assert current["result"] == {"enabled": False, "revision": 0}
            print("Preview left the running instance unchanged.")


if __name__ == "__main__":
    asyncio.run(run())
