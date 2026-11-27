"""中间件不可用时的降级行为。"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from langchain_core.documents import Document

from app.services import RagEngine
from app.services.retrieval import es_store as es_store_module


def _settings(**overrides) -> SimpleNamespace:
    values = {
        "fetch_k": 10,
        "top_k": 4,
        "retrieval_mode": "vector",
        "use_mmr": False,
        "mmr_lambda": 0.5,
        "use_rerank": False,
        "score_threshold": None,
        "snippet_length": 200,
        "hybrid_alpha": 0.5,
        "rrf_k": 60,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_es_store_fails_fast_and_swallows_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    store = es_store_module.ElasticsearchStore(
        "http://127.0.0.1:1",
        "test",
        request_timeout=0.1,
        retry_cooldown=60,
    )

    class BrokenClient:
        def ping(self, **_kwargs):
            raise RuntimeError("es down")

    monkeypatch.setattr(store, "_get_client", lambda: BrokenClient())

    assert store.available is False
    assert store.status() == "unavailable"
    assert store.search("q", size=3) == []
    assert store.count() == 0
    assert (
        store.index_chunks([Document(page_content="x", metadata={"chunk_id": "c1"})])
        == 0
    )


def test_hybrid_falls_back_to_vector_when_bm25_empty() -> None:
    engine = object.__new__(RagEngine)
    engine.settings_store = SimpleNamespace(get=lambda: _settings(retrieval_mode="hybrid"))
    engine.vectorstore = MagicMock()
    engine.vectorstore.similarity_search_with_score.return_value = [
        (Document(page_content="正文", metadata={"filename": "a.md", "doc_id": "d1"}), 1.0)
    ]
    engine.es_store = SimpleNamespace(
        available=True, count=lambda: 1, search=lambda *_a, **_k: []
    )
    engine.doc_store = SimpleNamespace(
        get=lambda _doc_id, _tenant_id: SimpleNamespace(status="READY")
    )

    chunks = engine.retrieve_sources("问题", "tenant-a")

    assert len(chunks) == 1
    assert chunks[0].score_breakdown["fusion"] == "vector"


def test_redis_conversation_store_falls_back_to_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.store import conversation_store as conversation_module

    monkeypatch.setattr(conversation_module, "get_redis", lambda: None)
    store = conversation_module.RedisConversationStore()

    store.append_turn("conv-1", "q", "a", "tenant-a")

    assert store.get_turns("conv-1", "tenant-a") == [("q", "a")]
    assert store.clear("conv-1", "tenant-a") is True
    assert store.get_turns("conv-1", "tenant-a") == []


def test_redis_conversation_store_degrades_on_runtime_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.store import conversation_store as conversation_module

    class FailingClient:
        def lrange(self, *_args):
            raise RuntimeError("lost")

        def pipeline(self):
            raise RuntimeError("lost")

    monkeypatch.setattr(conversation_module, "get_redis", lambda: FailingClient())
    monkeypatch.setattr(
        conversation_module, "mark_redis_unavailable", lambda _exc=None: None
    )
    store = conversation_module.RedisConversationStore()

    assert store.get_turns("conv-2", "tenant-a") == []
    store.append_turn("conv-2", "q", "a", "tenant-a")

    assert store.get_turns("conv-2", "tenant-a") == [("q", "a")]
