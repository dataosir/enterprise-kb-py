"""MCP Tool handlers 单元测试（mock RagEngine，不安装 mcp 也可跑）。"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.mcp.handlers import (
    chunk_to_dict,
    kb_ask_payload,
    kb_health_payload,
    kb_list_documents_payload,
    kb_search_payload,
)
from app.config import DEFAULT_TENANT
from app.models import RetrievedChunk


def _sample_chunk(**kwargs) -> RetrievedChunk:
    defaults = {
        "filename": "a.md",
        "content": "full text",
        "snippet": "hi",
        "score": 0.9,
    }
    defaults.update(kwargs)
    return RetrievedChunk(**defaults)


def test_chunk_to_dict() -> None:
    d = chunk_to_dict(
        _sample_chunk(
            metadata={
                "created_at": "2026-01-02T00:00:00+00:00",
                "doc_type": "policy",
                "doc_status": "READY",
                "source": "tea",
            }
        )
    )
    assert d["filename"] == "a.md"
    assert d["snippet"] == "hi"
    assert d["score"] == 0.9
    assert d["modality"] == "text"
    assert "scoreBreakdown" in d
    assert d["createdAt"] == "2026-01-02T00:00:00+00:00"
    assert d["docType"] == "policy"
    assert d["docStatus"] == "READY"
    assert d["source"] == "tea"


def test_kb_health_payload_shape() -> None:
    fake = MagicMock()
    fake.model_dump.return_value = {
        "status": "UP",
        "documents": 1,
        "retrievalMode": "vector",
    }
    with patch("app.mcp.handlers.build_health_response", return_value=fake):
        data = kb_health_payload()
    assert data["status"] == "UP"
    assert data["documents"] == 1
    assert data["retrievalMode"] == "vector"


def test_kb_search_payload_uses_engine() -> None:
    engine = MagicMock()
    engine.retrieve_sources.return_value = [
        _sample_chunk(filename="policy.md", snippet="考勤", score=0.5),
    ]
    out = kb_search_payload(engine, "考勤")
    assert out[0]["filename"] == "policy.md"
    engine.retrieve_sources.assert_called_once_with("考勤", DEFAULT_TENANT)


def test_kb_ask_payload_includes_conversation_id() -> None:
    engine = MagicMock()
    engine.chat.return_value = ("答案", [])
    out = kb_ask_payload(engine, "问题", conversation_id="fixed-id")
    assert out["answer"] == "答案"
    assert out["conversationId"] == "fixed-id"
    engine.chat.assert_called_once_with("问题", "fixed-id", DEFAULT_TENANT)


def test_kb_list_documents_payload_is_list() -> None:
    docs = kb_list_documents_payload()
    assert isinstance(docs, list)
