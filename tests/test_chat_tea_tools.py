from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.config import BASE_DIR
from app.integrations.tea import config as cfg_mod
from app.integrations.tea.runner import TeaResult
from app.integrations.tea.tools import execute_tea_tool_by_name, parse_stock_code
from app.services.chat_orchestrator import ChatOrchestrator


def _tea_settings(monkeypatch):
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


def test_parse_stock_code():
    assert parse_stock_code("评估 600519 能不能买") == "600519"
    assert parse_stock_code("无代码") is None


def test_execute_eval_requires_code():
    result = execute_tea_tool_by_name("tea_eval", code=None)
    assert not result.ok
    assert "6 位" in result.stderr


def test_orchestrator_eval_refuses_non_admin(monkeypatch):
    _tea_settings(monkeypatch)
    rag = MagicMock()
    orch = ChatOrchestrator(rag=rag)
    answer, sources, tool = orch.chat(
        "模拟评估 600519",
        "c1",
        "tea",
        roles=["editor"],
    )
    assert "管理员" in answer
    assert sources == []
    assert tool is None
    rag.chat.assert_not_called()


def test_orchestrator_eval_admin_mock(monkeypatch):
    _tea_settings(monkeypatch)
    rag = MagicMock()
    rag.retrieve_sources.return_value = []
    rag.settings_store.get.return_value = MagicMock(max_context_chars=4000)
    rag._format_history.return_value = ""
    rag._prompt = MagicMock()
    rag.llm = MagicMock()
    chain = MagicMock()
    rag._prompt.__or__ = MagicMock(return_value=chain)
    chain.invoke.return_value = MagicMock(content="结论")
    fake = TeaResult(ok=True, stdout="PASS", stderr="", exit_code=0, command=["eval"])
    with patch("app.integrations.tea.router.execute_tea_tool", return_value=fake):
        orch = ChatOrchestrator(rag=rag)
        answer, _, tool = orch.chat("eval 600519", "c1", "tea", roles=["admin"])
    assert "结论" in answer
    assert tool is not None
