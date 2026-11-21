"""检索分数归一化与业务排序策略。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services.retrieval import scoring
from app.services.retrieval.scoring import (
    apply_ranking,
    distance_to_relevance,
    rank_to_relevance,
    rerank_to_relevance,
    rrf_to_relevance,
    source_weight_for,
    status_factor_for,
    time_factor_for,
)


def test_distance_is_converted_to_higher_is_better() -> None:
    assert distance_to_relevance(0.0) == 1.0
    assert distance_to_relevance(1.0) == 0.5
    assert distance_to_relevance(9.0) == 0.1
    assert distance_to_relevance(-3.0) == 1.0
    assert distance_to_relevance("bad") == 0.0


def test_rrf_and_rerank_are_normalized() -> None:
    assert rrf_to_relevance(1 / 61, rrf_k=60) == 1.0
    assert rrf_to_relevance(1.0, rrf_k=60) == 1.0
    assert rrf_to_relevance(0.0, rrf_k=60) == 0.0
    assert rerank_to_relevance(0.0) == 0.5
    assert rerank_to_relevance(10.0) > 0.99
    assert rerank_to_relevance(-10.0) < 0.01
    assert rank_to_relevance(0) == 1.0
    assert rank_to_relevance(1) == 0.5


def test_relevance_floor_drops_weak_chunks() -> None:
    assert apply_ranking({}, 0.34, floor=0.35) is None
    result = apply_ranking({}, 0.35, floor=0.35)
    assert result is not None
    assert result.relevance == 0.35


def test_source_status_and_time_factors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scoring, "RAG_RANKING_POLICY_ENABLED", True)
    now = datetime(2026, 1, 31, tzinfo=timezone.utc)

    assert source_weight_for({"doc_type": "weekly"}) == 1.2
    assert source_weight_for({"doc_type": "chat"}) == 0.6
    assert source_weight_for({"source": "folder"}) == 0.9
    assert source_weight_for({}) == 1.0

    assert status_factor_for({}, "closed") == 0.7
    assert status_factor_for({}, "archived") == 0.1
    assert status_factor_for({"doc_status": "READY"}) == 1.0

    created_10d = (now - timedelta(days=10)).isoformat()
    assert time_factor_for(
        {"doc_type": "daily"}, created_at=created_10d, now=now
    ) == pytest.approx(0.5)
    assert time_factor_for(
        {"doc_type": "daily"}, created_at=created_10d, question="历史复盘", now=now
    ) == pytest.approx(1.1)
    assert time_factor_for(
        {"doc_type": "daily"},
        created_at=(now - timedelta(days=100)).isoformat(),
        now=now,
    ) == pytest.approx(0.35)
    assert time_factor_for({"doc_type": "policy"}, created_at=created_10d, now=now) == pytest.approx(1.1)
    assert time_factor_for({"doc_type": "policy"}, created_at=None, now=now) == 1.0


def test_apply_ranking_breakdown() -> None:
    result = apply_ranking(
        {"doc_type": "note"},
        0.8,
        doc_status="archived",
        created_at="2026-01-20T00:00:00+00:00",
        floor=0.35,
    )
    assert result is not None
    assert result.breakdown["baseRelevance"] == 0.8
    assert result.breakdown["sourceWeight"] == 0.9
    assert result.breakdown["statusFactor"] == 0.1
    assert result.breakdown["finalScore"] == pytest.approx(result.final_score)
    assert result.final_score < 0.1
