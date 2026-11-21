from __future__ import annotations

from typing import Protocol

from app.integrations.tea.config import tea_settings
from app.integrations.tea.runner import TeaResult

# KB 内部 tool 名 → tea 独立 MCP Server 上的注册名
MCP_TOOL_NAME: dict[str, str] = {
    "tea_weather": "tea_weather",
    "tea_seed_show": "tea_seed_show",
    "tea_status": "tea_status",
    "tea_followthrough": "tea_followthrough",
    "tea_watch": "tea_watch_summary",
}


class TeaTransport(Protocol):
    def execute_tool(self, tool_name: str, *, code: str | None = None) -> TeaResult: ...

    def health_probe(self) -> dict: ...


def get_tea_transport() -> TeaTransport:
    if tea_settings.uses_mcp():
        from app.integrations.tea.mcp_transport import McpTeaTransport

        return McpTeaTransport()
    from app.integrations.tea.subprocess_transport import SubprocessTeaTransport

    return SubprocessTeaTransport()
