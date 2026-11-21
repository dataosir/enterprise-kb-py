from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.config import RAG_RANKING_POLICY_ENABLED, RAG_RELEVANCE_FLOOR

_TEMPORAL_DOC_TYPES = {"daily", "weekly", "minute", "meeting", "seed"}
_HISTORICAL_HINTS = ("历史", "复盘", "回顾", "以前", "当时", "旧版", "retro", "history")


@dataclass(frozen=True)
class RankingResult:
    relevance: float
    final_score: float
    breakdown: dict[str, Any]


def distance_to_relevance(distance: float) -> float:
    """Chroma/pgvector 返回距离，统一转换为越大越相关的 [0,1] 分数。"""
    try:
        value = max(0.0, float(distance))
    except (TypeError, ValueError):
        return 0.0
    return 1.0 / (1.0 + value)


def rrf_to_relevance(score: float, *, rrf_k: int) -> float:
    """把加权 RRF 分数映射到 [0,1]；理论最大值为单路 rank=1 的权重 1。"""
    try:
        value = max(0.0, float(score))
    except (TypeError, ValueError):
        return 0.0
    max_score = 1.0 / (max(1, rrf_k) + 1)
    return min(1.0, value / max_score)


def rerank_to_relevance(logit: float) -> float:
    """Cross-Encoder 输出 logit，使用 sigmoid 转为 [0,1]。"""
    try:
        value = float(logit)
    except (TypeError, ValueError):
        return 0.0
    if value >= 0:
        z = math.exp(-value)
        return 1.0 / (1.0 + z)
    z = math.exp(value)
    return z / (1.0 + z)


def rank_to_relevance(rank: int) -> float:
    return 1.0 / (1.0 + max(0, int(rank)))


def apply_ranking(
    metadata: dict[str, Any],
    base_relevance: float,
    *,
    question: str = "",
    doc_status: str | None = None,
    created_at: str | datetime | None = None,
    floor: float | None = None,
) -> RankingResult | None:
    """先做相关性熔断，再套用来源/状态/时间因子。返回 None 表示应丢弃。"""
    relevance = max(0.0, min(1.0, float(base_relevance)))
    threshold = RAG_RELEVANCE_FLOOR if floor is None else float(floor)
    if relevance < threshold:
        return None

    source_weight = source_weight_for(metadata) if RAG_RANKING_POLICY_ENABLED else 1.0
    status_factor = (
        status_factor_for(metadata, doc_status) if RAG_RANKING_POLICY_ENABLED else 1.0
    )
    time_factor = time_factor_for(
        metadata,
        question=question,
        created_at=created_at,
    )
    final_score = relevance * source_weight * status_factor * time_factor
    return RankingResult(
        relevance=relevance,
        final_score=final_score,
        breakdown={
            "baseRelevance": round(relevance, 6),
            "sourceWeight": round(source_weight, 6),
            "statusFactor": round(status_factor, 6),
            "timeFactor": round(time_factor, 6),
            "finalScore": round(final_score, 6),
            "relevanceFloor": round(threshold, 6),
            "rankingPolicyEnabled": RAG_RANKING_POLICY_ENABLED,
        },
    )


def source_weight_for(metadata: dict[str, Any]) -> float:
    doc_type = str(metadata.get("doc_type") or "").strip().lower()
    source = str(metadata.get("source") or "").strip().lower()
    if doc_type in {"weekly", "formal", "spec", "policy", "architecture"}:
        return 1.2
    if doc_type in {"daily", "report", "summary"}:
        return 1.0
    if doc_type in {"chat", "transcript", "conversation"} or source in {
        "chat",
        "transcript",
        "conversation",
    }:
        return 0.6
    if doc_type in {"note", "md"} or source in {"folder", "note"}:
        return 0.9
    return 1.0


def status_factor_for(metadata: dict[str, Any], doc_status: str | None = None) -> float:
    status = str(doc_status or metadata.get("doc_status") or "active").strip().lower()
    if status in {"closed", "resolved"}:
        return 0.7
    if status in {"archived", "deprecated", "deleted"}:
        return 0.1
    return 1.0


def time_factor_for(
    metadata: dict[str, Any],
    *,
    question: str = "",
    created_at: str | datetime | None = None,
    now: datetime | None = None,
) -> float:
    if not RAG_RANKING_POLICY_ENABLED:
        return 1.0
    timestamp = _parse_datetime(created_at or metadata.get("created_at"))
    if timestamp is None:
        return 1.0
    current = now or datetime.now(timezone.utc)
    age_days = max(0.0, (current - timestamp).total_seconds() / 86400.0)
    doc_type = str(metadata.get("doc_type") or "").strip().lower()
    historical = any(hint in (question or "").lower() for hint in _HISTORICAL_HINTS)

    if doc_type in _TEMPORAL_DOC_TYPES and not historical:
        return max(0.35, 0.5 ** (age_days / 10.0))
    if age_days <= 30:
        return 1.0 + 0.15 * (1.0 - age_days / 30.0)
    return 1.0


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)
