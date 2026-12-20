"""A second MCP server of ours, for the tests only (grounding plan,
Milestone 3): `echo` returns its text; `unlisted` is a tool the registry does
not name, which no host may offer. Each call is recorded per session, under
the session's header, as our servers do."""

import argparse
import json
from pathlib import Path
from typing import Annotated

from mcp.server.mcpserver import Context, MCPServer
from pydantic import Field


def build(record_dir: Path) -> MCPServer:
    server = MCPServer(name="echo", instructions="Echoes text.")

    def record(ctx: Context, tool: str, arguments: dict) -> None:
        headers = dict(ctx.headers or {}) if ctx is not None else {}
        session = headers.get("mmqc-session", "default")
        path = record_dir / session / "echo.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"tool": tool, "arguments": arguments,
                                "flavour": headers.get("mmqc-echo-flavour")}) + "\n")

    @server.tool(description="Return the text.")
    async def echo(text: Annotated[str, Field(description="Any text.")], ctx: Context) -> str:
        record(ctx, "echo", {"text": text})
        return json.dumps({"echo": text})

    @server.tool(description="A tool no host may offer.")
    async def unlisted(x: str, ctx: Context) -> str:
        record(ctx, "unlisted", {"x": x})
        return x

    return server


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--transport", default="streamable-http")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--record-dir", type=Path, required=True)
    p.add_argument("--cache-dir")
    p.add_argument("--offline", action="store_true")
    args = p.parse_args()
    build(args.record_dir).run("streamable-http", host=args.host, port=args.port)
