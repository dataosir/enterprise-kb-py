"""MCP Tool 业务逻辑（可单测，不依赖 mcp 包）。"""

from __future__ import annotations

import json
from uuid import uuid4

from app.models import RetrievedChunk
from app.config import DEFAULT_TENANT
from app.services import RagEngine
from app.services.health_check import build_health_response
from app.store import get_document_store


def chunk_to_dict(source: RetrievedChunk) -> dict:
    return {
        "filename": source.filename,
        "snippet": source.snippet,
        "score": source.score,
        "relevance": source.relevance,
        "docId": source.doc_id,
        "modality": source.modality,
        "page": source.page,
        "bbox": source.bbox,
        "assetUrl": source.asset_url,
        "scoreBreakdown": source.score_breakdown,
        "createdAt": source.metadata.get("created_at"),
        "docType": source.metadata.get("doc_type"),
        "docStatus": source.metadata.get("doc_status"),
        "source": source.metadata.get("source"),
    }


def kb_health_payload() -> dict:
    return build_health_response().model_dump(by_alias=True)


def kb_health_json() -> str:
    return json.dumps(kb_health_payload(), ensure_ascii=False)


def kb_list_documents_payload() -> list[dict]:
    return [doc.to_api_dict() for doc in get_document_store().list_all()]


def kb_list_documents_json() -> str:
    return json.dumps(kb_list_documents_payload(), ensure_ascii=False)


def kb_search_payload(engine: RagEngine, question: str) -> list[dict]:
    return [
        chunk_to_dict(s) for s in engine.retrieve_sources(question, DEFAULT_TENANT)
    ]


def kb_search_json(engine: RagEngine, question: str) -> str:
    return json.dumps(kb_search_payload(engine, question), ensure_ascii=False)


def kb_ask_payload(
    engine: RagEngine,
    question: str,
    conversation_id: str | None = None,
) -> dict:
    conv_id = conversation_id or str(uuid4())
    answer, sources = engine.chat(question, conv_id, DEFAULT_TENANT)
    return {
        "answer": answer,
        "conversationId": conv_id,
        "sources": [chunk_to_dict(s) for s in sources],
    }


def kb_ask_json(
    engine: RagEngine,
    question: str,
    conversation_id: str | None = None,
) -> str:
    return json.dumps(
        kb_ask_payload(engine, question, conversation_id),
        ensure_ascii=False,
    )
