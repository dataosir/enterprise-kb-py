from __future__ import annotations

from unittest.mock import patch

import pytest

from app.integrations.tea.router import execute_tea_tool, route_tea_question
from app.integrations.tea.runner import TeaResult

def test_route_tea_weather():
    match = route_tea_question("今天市场天气怎么样")
    assert match is not None
    assert match.name == "tea_weather"


def test_route_none_for_generic():
    assert route_tea_question("退款政策是什么") is None


def test_execute_tea_tool_mock():
    match = route_tea_question("市场天气")
    assert match
    fake = TeaResult(ok=True, stdout="晴", stderr="", exit_code=0, command=["tea", "weather"])
    with patch("app.integrations.tea.tools.get_tea_transport") as get_transport:
        transport = get_transport.return_value
        transport.execute_tool.return_value = fake
        result = execute_tea_tool(match)
    assert result.ok
    assert "晴" in result.stdout


def test_tea_enabled_for_tenant(monkeypatch):
    from app.config import BASE_DIR
    from app.integrations.tea import config as cfg_mod

    monkeypatch.setattr(
        "app.integrations.tea.router.tea_settings",
        cfg_mod.TeaSettings(
            enabled=True,
            home=BASE_DIR,
            python="python3",
            timeout_sec=30,
            kb_tenant="tea",
            transport="subprocess",
            mcp_command="python3",
            mcp_args=(),
            mcp_timeout_sec=30,
        ),
    )
    from app.integrations.tea.router import tea_enabled_for_tenant as enabled_fn

    assert enabled_fn("tea") is True
    assert enabled_fn("other") is False
