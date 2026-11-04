from __future__ import annotations

from dataclasses import dataclass

from app.integrations.tea.router import (
    TeaToolMatch,
    execute_tea_tool,
    route_tea_hybrid,
    tea_enabled_for_tenant,
)
from app.integrations.tea.runner import TeaResult
from app.integrations.tea.tools import CONTROLLED_TOOL_NAMES


@dataclass(frozen=True)
class TeaChatToolOutcome:
    """Web / MCP 共用的 TEA 工具执行结果。"""

    match: TeaToolMatch | None
    result: TeaResult | None
    refusal: str | None
    tool_name: str | None
    tool_label: str | None


def _tenant_is_admin(roles: list[str]) -> bool:
    return "admin" in roles


def resolve_tea_tool_for_question(
    question: str,
    tenant_id: str,
    roles: list[str],
    *,
    rag_sources: list | None = None,
) -> TeaChatToolOutcome:
    if not tea_enabled_for_tenant(tenant_id):
        return TeaChatToolOutcome(None, None, None, None, None)

    match = route_tea_hybrid(question, rag_sources or [])
    if not match:
        return TeaChatToolOutcome(None, None, None, None, None)

    if match.name in CONTROLLED_TOOL_NAMES:
        if not _tenant_is_admin(roles):
            return TeaChatToolOutcome(
                match,
                None,
                "单票模拟评估仅管理员可用。请在「高级 → TEA 模拟评估」确认后执行，或联系管理员。",
                None,
                None,
            )
        if not match.stock_code:
            return TeaChatToolOutcome(
                match,
                None,
                "请在问题中包含 6 位股票代码，或使用侧栏「TEA 模拟评估」输入代码并勾选确认。",
                None,
                None,
            )

    result = execute_tea_tool(match)
    return TeaChatToolOutcome(
        match,
        result,
        None,
        match.name,
        match.label,
    )
