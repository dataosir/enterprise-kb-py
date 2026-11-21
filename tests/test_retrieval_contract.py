"""检索结果契约与派生素材接口。"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from langchain_core.documents import Document

import app.main as main_module
from app.deps import TenantContext, get_tenant_context
from app.main import app
from app.models import RetrievedChunk
from app.services import RagEngine
from app.services import rag_engine as rag_engine_module


def _settings(**overrides) -> SimpleNamespace:
    values = {
        "fetch_k": 10,
        "top_k": 4,
        "retrieval_mode": "vector",
        "use_mmr": False,
        "mmr_lambda": 0.5,
        "use_rerank": False,
        "score_threshold": None,
        "snippet_length": 20,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _engine(distance: float, metadata: dict | None = None) -> RagEngine:
    engine = object.__new__(RagEngine)
    engine.settings_store = SimpleNamespace(get=lambda: _settings())
    engine.vectorstore = MagicMock()
    engine.vectorstore.similarity_search_with_score.return_value = [
        (
            Document(
                page_content="这是一段用于检索的正文内容，足够长以验证截断。",
                metadata=metadata
                or {
                    "filename": "policy.pdf",
                    "doc_id": "doc-1",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "modality": "image",
                    "page": 2,
                    "bbox": "1.00,2.00,3.00,4.00",
                    "asset_url": "/api/documents/doc-1/assets/p2_img1.png",
                },
            ),
            distance,
        )
    ]
    engine.es_store = SimpleNamespace(available=False)
    engine.doc_store = SimpleNamespace(
        get=lambda doc_id, tenant_id: SimpleNamespace(status="READY")
    )
    return engine


def test_retrieve_sources_returns_provenance_and_breakdown() -> None:
    engine = _engine(
        distance=1.0,
        metadata={
            "filename": "policy.pdf",
            "doc_id": "doc-1",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "modality": "image",
            "page": 2,
            "bbox": "1.00,2.00,3.00,4.00",
            "asset_url": "/api/documents/doc-1/assets/p2_img1.png",
        },
    )

    chunks = engine.retrieve_sources("考勤制度", "tenant-a")

    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.relevance == 0.5
    assert chunk.score == pytest.approx(0.5 * 1.15, abs=1e-4)
    assert chunk.doc_id == "doc-1"
    assert chunk.modality == "image"
    assert chunk.page == 2
    assert chunk.bbox == "1.00,2.00,3.00,4.00"
    assert chunk.asset_url.endswith("p2_img1.png")
    assert chunk.score_breakdown["fusion"] == "vector"
    assert chunk.score_breakdown["modality"] == "image"
    assert chunk.score_breakdown["page"] == 2
    assert chunk.score_breakdown["baseRelevance"] == 0.5
    assert chunk.score_breakdown["queryStage"] == "primary"
    assert chunk.score_breakdown["retrievalQuery"] == "考勤制度"
    assert chunk.metadata["filename"] == "policy.pdf"
    assert len(chunk.snippet) <= 23
    assert chunk.snippet.endswith("...")


def test_retrieve_sources_applies_relevance_floor() -> None:
    engine = _engine(distance=10.0, metadata={"filename": "weak.md", "doc_id": "doc-2"})

    assert engine.retrieve_sources("无关问题", "tenant-a") == []


def test_mmr_rank_proxy_does_not_trigger_relevance_floor() -> None:
    engine = object.__new__(RagEngine)
    engine.settings_store = SimpleNamespace(get=lambda: _settings(use_mmr=True))
    engine.vectorstore = MagicMock()
    engine.vectorstore.max_marginal_relevance_search.return_value = [
        Document(page_content=f"doc {rank}", metadata={"filename": f"{rank}.md"})
        for rank in range(4)
    ]
    engine.es_store = SimpleNamespace(available=False)
    engine.doc_store = SimpleNamespace(get=lambda doc_id, tenant_id: None)

    chunks = engine.retrieve_sources("问题", "tenant-a")

    assert [chunk.relevance for chunk in chunks] == [1.0, 0.5, pytest.approx(1 / 3), 0.25]
    assert [chunk.score_breakdown["fusion"] for chunk in chunks] == ["mmr"] * 4


def test_retrieve_sources_falls_back_to_compressed_query() -> None:
    engine = _engine(distance=10.0)
    weak = (
        Document(page_content="weak", metadata={"filename": "weak.md", "doc_id": "weak"}),
        10.0,
    )
    strong = (
        Document(
            page_content="strong",
            metadata={"filename": "strong.md", "doc_id": "strong"},
        ),
        1.0,
    )
    engine.vectorstore.similarity_search_with_score.side_effect = [[weak], [strong]]

    chunks = engine.retrieve_sources("请问考勤制度是什么？", "tenant-a")

    assert [chunk.filename for chunk in chunks] == ["strong.md"]
    assert chunks[0].score_breakdown["queryStage"] == "fallback"
    assert chunks[0].score_breakdown["retrievalQuery"] == "考勤制度"
    assert engine.vectorstore.similarity_search_with_score.call_count == 2
    engine.vectorstore.similarity_search_with_score.assert_called_with(
        "考勤制度", k=10, tenant_id="tenant-a"
    )


def test_no_fallback_when_primary_has_results() -> None:
    engine = _engine(distance=1.0)

    chunks = engine.retrieve_sources("请问考勤制度是什么？", "tenant-a")

    assert len(chunks) == 1
    assert chunks[0].score_breakdown["queryStage"] == "primary"
    engine.vectorstore.similarity_search_with_score.assert_called_once()


def test_query_fallback_can_be_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rag_engine_module, "QUERY_FALLBACK_ENABLED", False)
    engine = _engine(distance=10.0)

    assert engine.retrieve_sources("请问考勤制度是什么？", "tenant-a") == []
    engine.vectorstore.similarity_search_with_score.assert_called_once()


def test_no_fallback_when_query_cannot_be_compressed() -> None:
    engine = _engine(distance=10.0)

    assert engine.retrieve_sources("考勤制度？", "tenant-a") == []
    engine.vectorstore.similarity_search_with_score.assert_called_once()


def test_fallback_failure_returns_primary_result() -> None:
    engine = _engine(distance=10.0)
    engine.vectorstore.similarity_search_with_score.side_effect = [
        [],
        RuntimeError("fallback boom"),
    ]

    assert engine.retrieve_sources("请问考勤制度是什么？", "tenant-a") == []
    assert engine.vectorstore.similarity_search_with_score.call_count == 2


def test_source_dict_exposes_camel_case_contract() -> None:
    source = RetrievedChunk(
        filename="a.png",
        content="text",
        snippet="snip",
        score=0.8,
        relevance=0.7,
        doc_id="doc-1",
        modality="image",
        page=3,
        bbox="0,0,1,1",
        asset_url="/api/documents/doc-1/assets/p3_img1.png",
        score_breakdown={"baseRelevance": 0.7},
        metadata={
            "created_at": "2026-01-02T00:00:00+00:00",
            "doc_type": "weekly",
            "doc_status": "READY",
            "source": "folder_upload",
        },
    )

    data = main_module._source_to_dict(source)

    assert data["docId"] == "doc-1"
    assert data["assetUrl"].endswith("p3_img1.png")
    assert data["modality"] == "image"
    assert data["page"] == 3
    assert data["scoreBreakdown"] == {"baseRelevance": 0.7}
    assert data["createdAt"] == "2026-01-02T00:00:00+00:00"
    assert data["docType"] == "weekly"
    assert data["docStatus"] == "READY"
    assert data["source"] == "folder_upload"


@pytest.fixture
def tenant_override():
    app.dependency_overrides[get_tenant_context] = lambda: TenantContext(
        tenant_id="tenant-a", user_id="user-1", roles=["viewer"]
    )
    yield
    app.dependency_overrides.pop(get_tenant_context, None)


def test_document_asset_endpoint_is_tenant_scoped(
    client: TestClient, tenant_override, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = MagicMock()
    store.get.return_value = SimpleNamespace(
        filename="report.pdf", file_path="/storage/report.pdf"
    )
    storage = MagicMock()
    storage.read_bytes.return_value = b"%PDF-1.7"
    storage.get_asset_bytes.return_value = b"\x89PNG"
    monkeypatch.setattr(main_module, "get_document_store", lambda: store)
    monkeypatch.setattr(main_module, "get_object_storage", lambda: storage)

    original = client.get("/api/documents/doc-1/assets/original")
    assert original.status_code == 200
    assert original.content == b"%PDF-1.7"
    assert original.headers["content-type"].startswith("application/pdf")
    assert original.headers["cache-control"] == "private, max-age=3600"
    assert original.headers["x-content-type-options"] == "nosniff"
    store.get.assert_called_with("doc-1", "tenant-a")

    derived = client.get("/api/documents/doc-1/assets/p2_img1.png")
    assert derived.status_code == 200
    assert derived.content == b"\x89PNG"
    assert derived.headers["content-type"] == "image/png"
    storage.get_asset_bytes.assert_called_once_with(
        "tenant-a", "doc-1", "p2_img1", ".png"
    )


def test_document_asset_endpoint_does_not_serve_active_content(
    client: TestClient, tenant_override, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = MagicMock()
    store.get.return_value = SimpleNamespace(
        filename="payload.svg", file_path="/storage/payload.svg"
    )
    storage = MagicMock()
    storage.read_bytes.return_value = b"<svg onload=alert(1)></svg>"
    monkeypatch.setattr(main_module, "get_document_store", lambda: store)
    monkeypatch.setattr(main_module, "get_object_storage", lambda: storage)

    response = client.get("/api/documents/doc-1/assets/original")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"


def test_document_asset_endpoint_rejects_missing_document(
    client: TestClient, tenant_override, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = MagicMock()
    store.get.return_value = None
    monkeypatch.setattr(main_module, "get_document_store", lambda: store)
    monkeypatch.setattr(main_module, "get_object_storage", lambda: MagicMock())

    response = client.get("/api/documents/missing/assets/original")

    assert response.status_code == 404
