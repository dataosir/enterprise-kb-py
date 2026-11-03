"""MCP 进程内 RagEngine 懒加载，与 Web lifespan 行为一致。"""

from __future__ import annotations

from app.services import RagEngine, get_rag_engine

_engine: RagEngine | None = None


def get_mcp_engine() -> RagEngine:
    global _engine
    if _engine is None:
        _engine = get_rag_engine()
    return _engine
