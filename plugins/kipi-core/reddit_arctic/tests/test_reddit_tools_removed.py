"""The Reddit MCP tools are gone; the Arctic Shift transport is the one door."""
from __future__ import annotations

from pathlib import Path

KIPI_CORE = Path(__file__).resolve().parents[2]
SERVER = KIPI_CORE / "kipi-mcp" / "src" / "kipi_mcp" / "server.py"


def test_the_server_registers_no_reddit_mcp_tool():
    source = SERVER.read_text(encoding="utf-8")
    assert "kipi_reddit_listing" not in source
    assert "kipi_reddit_thread" not in source


def test_the_browser_tool_no_longer_points_at_the_removed_tools():
    source = SERVER.read_text(encoding="utf-8")
    assert "Use kipi_reddit_thread and" not in source
    assert "plugins/kipi-core/reddit_arctic" in source