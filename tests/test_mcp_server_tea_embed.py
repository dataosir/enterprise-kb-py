"""KB MCP 是否内嵌 tea_* 与 KB_MCP_EMBED_TEA 联动。"""

from __future__ import annotations

import asyncio
import importlib


def test_tea_tools_embedded_gate(monkeypatch):
    monkeypatch.setattr("app.config.TEA_ENABLED", True)
    monkeypatch.setattr("app.config.KB_MCP_EMBED_TEA", True)
    from app.mcp.server import tea_tools_embedded_in_kb_mcp

    assert tea_tools_embedded_in_kb_mcp() is True

    monkeypatch.setattr("app.config.KB_MCP_EMBED_TEA", False)
    assert tea_tools_embedded_in_kb_mcp() is False

    monkeypatch.setattr("app.config.TEA_ENABLED", False)
    monkeypatch.setattr("app.config.KB_MCP_EMBED_TEA", True)
    assert tea_tools_embedded_in_kb_mcp() is False


def test_list_tools_respects_embed_flag(monkeypatch):
    monkeypatch.setattr("app.config.TEA_ENABLED", True)
    monkeypatch.setattr("app.config.KB_MCP_EMBED_TEA", False)

    import app.mcp.server as srv

    importlib.reload(srv)
    names = {t.name for t in asyncio.run(srv.mcp.list_tools())}
    assert "kb_ask" in names
    assert "tea_weather" not in names

    monkeypatch.setattr("app.config.KB_MCP_EMBED_TEA", True)
    importlib.reload(srv)
    names_embed = {t.name for t in asyncio.run(srv.mcp.list_tools())}
    assert "tea_weather" in names_embed
