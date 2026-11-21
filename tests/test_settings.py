"""RAG 设置 API 冒烟。"""

from __future__ import annotations

import pytest

from app.config import _parse_relevance_threshold
from app.store.rag_settings import RagSettingsStore


def test_get_rag_settings(client) -> None:
    res = client.get("/api/settings/rag")
    assert res.status_code == 200
    data = res.json()
    assert "topK" in data
    assert "chunkSize" in data
    assert "retrievalMode" in data


def test_update_top_k(client) -> None:
    original = client.get("/api/settings/rag").json()
    new_top_k = 5 if original["topK"] != 5 else 6
    res = client.put("/api/settings/rag", json={"topK": new_top_k})
    assert res.status_code == 200
    assert res.json()["topK"] == new_top_k
    # 恢复
    client.put("/api/settings/rag", json={"topK": original["topK"]})


def test_legacy_distance_threshold_is_ignored() -> None:
    assert _parse_relevance_threshold("") is None
    assert _parse_relevance_threshold("bad") is None
    assert _parse_relevance_threshold("1.2") is None
    assert _parse_relevance_threshold("-0.1") is None
    assert _parse_relevance_threshold("0.35") == 0.35


def test_score_threshold_must_be_relevance_range(tmp_path) -> None:
    store = RagSettingsStore(tmp_path / "rag.json")

    assert store.update(score_threshold=0.0).score_threshold == 0.0
    assert store.update(score_threshold=0.6).score_threshold == 0.6
    with pytest.raises(ValueError):
        store.update(score_threshold=1.2)
    with pytest.raises(ValueError):
        store.update(score_threshold=-0.1)
