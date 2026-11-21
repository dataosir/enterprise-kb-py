from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.integrations.tea.mcp_transport import McpTeaTransport, _parse_tool_json
from app.integrations.tea.transport import MCP_TOOL_NAME


def test_mcp_tool_name_mapping_watch():
    assert MCP_TOOL_NAME["tea_watch"] == "tea_watch_summary"


def test_parse_tool_json_ok():
    raw = json.dumps(
        {"tool": "tea_weather", "ok": True, "exitCode": 0, "text": "晴", "command": ["weather"]},
        ensure_ascii=False,
    )
    result = _parse_tool_json(raw)
    assert result.ok
    assert result.stdout == "晴"


def test_mcp_transport_execute_maps_tool(monkeypatch):
    from app.config import BASE_DIR
    from app.integrations.tea import config as cfg_mod

    monkeypatch.setattr(
        cfg_mod,
        "tea_settings",
        cfg_mod.TeaSettings(
            enabled=True,
            home=BASE_DIR,
            python="python3",
            timeout_sec=30,
            kb_tenant="tea",
            transport="mcp",
            mcp_command="python3",
            mcp_args=("/tmp/mcp_tea_server.py",),
            mcp_timeout_sec=30,
        ),
    )
    import app.integrations.tea.mcp_transport as mt_mod

    monkeypatch.setattr(mt_mod, "tea_settings", cfg_mod.tea_settings)

    payload = json.dumps(
        {"tool": "tea_watch", "ok": True, "exitCode": 0, "text": "观察池 1 只", "command": ["read"]},
        ensure_ascii=False,
    )

    with patch(
        "app.integrations.tea.mcp_transport._run_async",
        return_value=payload,
    ) as run_async:
        result = McpTeaTransport().execute_tool("tea_watch")

    assert result.ok
    assert "观察池" in result.stdout
    run_async.assert_called_once()


def test_call_mcp_tool_uses_stdio_params(monkeypatch):
    from app.config import BASE_DIR
    from app.integrations.tea import config as cfg_mod
    from app.integrations.tea import mcp_transport as mt

    monkeypatch.setattr(
        cfg_mod,
        "tea_settings",
        cfg_mod.TeaSettings(
            enabled=True,
            home=BASE_DIR,
            python="python3",
            timeout_sec=30,
            kb_tenant="tea",
            transport="mcp",
            mcp_command="/bin/python",
            mcp_args=("/scripts/mcp_tea_server.py",),
            mcp_timeout_sec=5,
        ),
    )

    mock_session = AsyncMock()
    mock_session.initialize = AsyncMock()
    block = MagicMock()
    block.text = '{"status":"ok"}'
    mock_result = MagicMock()
    mock_result.content = [block]
    mock_session.call_tool = AsyncMock(return_value=mock_result)

    mock_cm_session = AsyncMock()
    mock_cm_session.__aenter__.return_value = mock_session
    mock_cm_session.__aexit__.return_value = None

    mock_read_write = (MagicMock(), MagicMock())
    mock_cm_stdio = AsyncMock()
    mock_cm_stdio.__aenter__.return_value = mock_read_write
    mock_cm_stdio.__aexit__.return_value = None

    with patch.object(mt, "stdio_client", return_value=mock_cm_stdio), patch.object(
        mt, "ClientSession", return_value=mock_cm_session
    ):
        raw = asyncio.run(mt._call_mcp_tool("tea_health"))

    assert raw == '{"status":"ok"}'
    mock_session.call_tool.assert_awaited_once_with("tea_health", {})
