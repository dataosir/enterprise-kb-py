from __future__ import annotations

from pathlib import Path

from app.integrations.tea.router import route_tea_hybrid
from app.services.folder_ingest import filter_tea_report_files


class _Chunk:
    def __init__(self, score: float, relevance: float | None = None) -> None:
        self.score = score
        self.relevance = relevance


def test_filter_tea_report_files_keeps_latest_per_day(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    old = reports / "SEED_20260101_120000.md"
    new = reports / "SEED_20260101_143000.md"
    old.write_text("old", encoding="utf-8")
    new.write_text("new", encoding="utf-8")
    weekly = reports / "WEEKLY_2026W01.md"
    weekly.write_text("w", encoding="utf-8")

    selected, skipped = filter_tea_report_files([old, new, weekly])
    names = {p.name for p in selected}
    assert "SEED_20260101_143000.md" in names
    assert "SEED_20260101_120000.md" not in names
    assert "WEEKLY_2026W01.md" in names
    assert skipped == 1


def test_route_tea_hybrid_soft_match_when_rag_weak(monkeypatch):
    monkeypatch.setattr("app.config.TEA_HYBRID_RAG", True)
    match = route_tea_hybrid("TEA 系统今天整体纪律环境怎样", [])
    assert match is not None
    assert match.name == "tea_status"


def test_route_tea_hybrid_skips_when_rag_strong(monkeypatch):
    monkeypatch.setattr("app.config.TEA_HYBRID_RAG", True)
    strong = [_Chunk(0.8)]
    match = route_tea_hybrid("TEA 系统今天整体纪律环境怎样", strong)
    assert match is None


def test_route_tea_hybrid_uses_relevance_not_final_score(monkeypatch):
    monkeypatch.setattr("app.config.TEA_HYBRID_RAG", True)
    strong = [_Chunk(score=0.2, relevance=0.8)]
    match = route_tea_hybrid("TEA 系统今天整体纪律环境怎样", strong)
    assert match is None
