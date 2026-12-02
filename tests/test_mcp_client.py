"""MCP protocol test: spawn the real server over stdio and list/call tools.

The shortener service is NOT running here, so health_check must report
unreachable gracefully (ok=False) rather than raise — that is the behaviour
the orchestrator depends on.
"""

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "orchestrator"))

from orchestrator.mcp_client import ShortenerMCP  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_list_tools_and_graceful_health_failure():
    async def _run():
        mcp = ShortenerMCP(
            ShortenerMCP.default_server_path(str(REPO_ROOT)),
            shortener_base_url="http://localhost:59999",  # nothing listening
            shortener_dir=str(REPO_ROOT / "shortener"))
        async with mcp:
            tools = await mcp.list_tools()
            assert set(tools) == {"create_short_url", "resolve_url",
                                  "get_analytics", "health_check", "run_tests"}
            health = await mcp.call("health_check", {})
            assert health["ok"] is False

    asyncio.run(_run())
