"""MCP client for the shortener tools.

Spawns ``mcp-server/server.py`` as a stdio subprocess and speaks the MCP
protocol with the official ``mcp`` SDK. The orchestrator reaches the
shortener service ONLY through this client — never via direct HTTP and
never via the database.
"""

import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class ShortenerMCP:
    def __init__(self, server_path: str, shortener_base_url: str,
                 shortener_dir: str) -> None:
        self._server_path = server_path
        env = dict(os.environ)
        env["SHORTENER_BASE_URL"] = shortener_base_url
        env["SHORTENER_DIR"] = shortener_dir
        self._env = env
        self._stdio_cm = None
        self._session_cm = None
        self.session: ClientSession | None = None

    async def __aenter__(self) -> "ShortenerMCP":
        params = StdioServerParameters(
            command=sys.executable, args=[self._server_path], env=self._env)
        self._stdio_cm = stdio_client(params)
        read, write = await self._stdio_cm.__aenter__()
        self._session_cm = ClientSession(read, write)
        self.session = await self._session_cm.__aenter__()
        await self.session.initialize()
        return self

    async def __aexit__(self, *exc) -> None:
        if self._session_cm is not None:
            await self._session_cm.__aexit__(*exc)
        if self._stdio_cm is not None:
            await self._stdio_cm.__aexit__(*exc)

    async def list_tools(self) -> list[str]:
        result = await self.session.list_tools()
        return [t.name for t in result.tools]

    async def call(self, tool: str, arguments: dict | None = None) -> dict:
        """Call one MCP tool. Returns the parsed JSON payload (or an error
        dict). Every call is a tool invocation the orchestrator can audit.

        Bounded: a hung server must not stall a run forever. A timeout is
        surfaced as an error payload (the caller treats it as a failed
        verification attempt, which the replan loop can retry).
        """
        try:
            result = await asyncio.wait_for(
                self.session.call_tool(tool, arguments or {}), timeout=120)
        except asyncio.TimeoutError:
            return {"ok": False, "error": f"mcp call to {tool} timed out after 120s"}
        text = ""
        for block in result.content:
            if block.type == "text":
                text += block.text
        try:
            return json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return {"ok": False, "raw": text}

    @staticmethod
    def default_server_path(repo_root: str) -> str:
        return str(Path(repo_root) / "mcp-server" / "server.py")
