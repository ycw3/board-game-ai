"""Connects Claude Code to the running table. Claude Code starts this itself (see .mcp.json)."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import aiohttp
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .host_tools import TOOLS
from .room import ROOT

DATA_DIR = Path(os.environ.get("TABLE_DATA", ROOT / "data"))
NOT_RUNNING = "The table isn’t running. Start it with “python -m table” in the project folder, then try again."


async def ask_table(tool: str, arguments: dict) -> tuple[bool, str]:
    """Run a tool on the game server. Returns whether it worked, and its answer."""
    try:
        host = json.loads((DATA_DIR / "host.json").read_text())
        async with aiohttp.ClientSession() as session:
            url = f"http://127.0.0.1:{host['port']}/{tool}"
            async with session.post(url, json=arguments, headers={"X-Host-Token": host["token"]}) as response:
                answer = await response.json()
    except (FileNotFoundError, aiohttp.ClientConnectionError):
        return False, NOT_RUNNING
    if response.status != 200:
        return False, answer["error"]
    return True, json.dumps(answer, indent=1, ensure_ascii=False)


async def list_tools(context, params) -> types.ListToolsResult:
    return types.ListToolsResult(
        tools=[types.Tool(name=t.name, description=t.description, input_schema=t.arguments.model_json_schema()) for t in TOOLS.values()]
    )


async def call_tool(context, params: types.CallToolRequestParams) -> types.CallToolResult:
    worked, text = await ask_table(params.name, params.arguments or {})
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=not worked)


async def main() -> None:
    server = Server("table", on_list_tools=list_tools, on_call_tool=call_tool)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
