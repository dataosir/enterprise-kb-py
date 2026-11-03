"""enterprise-kb MCP Server（stdio）。"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from app.mcp.bootstrap import get_mcp_engine
from app.mcp.handlers import (
    kb_ask_json,
    kb_health_json,
    kb_list_documents_json,
    kb_search_json,
)

mcp = MCPServer(
    "enterprise-kb",
    instructions=(
        "企业知识库 RAG：kb_search 仅检索片段；kb_ask 基于库内文档生成答案并附引用。"
        "与 HTTP API /api/chat、/api/chat/sources 语义一致。"
    ),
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
