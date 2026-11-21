"""enterprise-kb MCP Server（stdio）。"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from app.config import KB_MCP_EMBED_TEA, TEA_ENABLED
from app.mcp.bootstrap import get_mcp_engine
from app.mcp.handlers import (
    kb_ask_json,
    kb_health_json,
    kb_list_documents_json,
    kb_search_json,
)
from app.mcp import tea_handlers as tea_mcp

def tea_tools_embedded_in_kb_mcp() -> bool:
    from app.config import KB_MCP_EMBED_TEA as embed
    from app.config import TEA_ENABLED as enabled

    return enabled and embed


_mcp_instructions = (
    "企业知识库 RAG：kb_search 仅检索片段；kb_ask 基于库内文档生成答案并附引用。"
    "与 HTTP API /api/chat、/api/chat/sources 语义一致。"
)
if tea_tools_embedded_in_kb_mcp():
    _mcp_instructions += (
        " TEA 整合已启用：本 Server 含 tea_* 工具（只读/受控 eval），需 TEA_HOME。"
    )
elif TEA_ENABLED:
    _mcp_instructions += (
        " TEA 已启用但本 Server 不含 tea_*；请在 MCP 客户端另配 tea 独立 Server。"
    )

mcp = MCPServer(
    "enterprise-kb",
    instructions=_mcp_instructions,
)


@mcp.tool(
    description="检查知识库是否就绪：文档数、向量库、检索模式等（同 GET /api/health）。",
)
def kb_health() -> str:
    return kb_health_json()


@mcp.tool(
    description="列出已入库文档元数据（同 GET /api/documents）。",
)
def kb_list_documents() -> str:
    return kb_list_documents_json()


@mcp.tool(
    description="按问题检索知识库片段，不调用大模型（同 GET /api/chat/sources）。",
)
def kb_search(question: str) -> str:
    return kb_search_json(get_mcp_engine(), question)


@mcp.tool(
    description=(
        "基于知识库 RAG 问答，返回答案与引用来源（同 POST /api/chat，非流式）。"
        "可选 conversation_id 延续多轮会话。"
    ),
)
def kb_ask(question: str, conversation_id: str | None = None) -> str:
    return kb_ask_json(get_mcp_engine(), question, conversation_id)


if tea_tools_embedded_in_kb_mcp():

    @mcp.tool(description="检查 TEA 整合状态（TEA_HOME、weather 探测）。")
    def tea_health() -> str:
        return tea_mcp.tea_health_json()

    @mcp.tool(description="列出可用的 tea_* MCP 工具说明。")
    def tea_tools_catalog() -> str:
        return tea_mcp.tea_tools_catalog_json()

    @mcp.tool(description="市场天气（`tea weather`）。")
    def tea_weather() -> str:
        return tea_mcp.tea_tool_json("tea_weather")

    @mcp.tool(description="最新 SEED 报告摘要。")
    def tea_seed_show() -> str:
        return tea_mcp.tea_tool_json("tea_seed_show")

    @mcp.tool(description="今日交易状态与门禁（`tea status --weather`）。")
    def tea_status() -> str:
        return tea_mcp.tea_tool_json("tea_status")

    @mcp.tool(description="跟涨/缺口看板（`tea followthrough`）。")
    def tea_followthrough() -> str:
        return tea_mcp.tea_tool_json("tea_followthrough")

    @mcp.tool(description="观察池条数与代码列表。")
    def tea_watch_summary() -> str:
        return tea_mcp.tea_tool_json("tea_watch")

    @mcp.tool(description="单票模拟评估，只算不买（`tea eval <code>`）。需要 6 位 A 股代码。")
    def tea_eval(code: str) -> str:
        return tea_mcp.tea_tool_json("tea_eval", code=code)
