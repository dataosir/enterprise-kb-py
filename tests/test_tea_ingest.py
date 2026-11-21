from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.services.document_import import ingest_tea_reports


def test_ingest_tea_reports_seed_dedup(tmp_path, monkeypatch):
    from app.integrations.tea import config as cfg_mod

    settings = cfg_mod.TeaSettings(
        enabled=True,
        home=tmp_path,
        python="python3",
        timeout_sec=30,
        kb_tenant="tea",
        transport="subprocess",
        mcp_command="python3",
        mcp_args=(),
        mcp_timeout_sec=30,
    )
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "SEED_20260101_120000.md").write_text("# a", encoding="utf-8")
    (reports / "SEED_20260101_130000.md").write_text("# b", encoding="utf-8")

    monkeypatch.setattr("app.integrations.tea.config.tea_settings", settings)

    engine = MagicMock()
    engine.ingest_file.return_value = 1
    with patch("app.services.document_import.get_rag_engine", return_value=engine):
        summary = ingest_tea_reports(only_glob="SEED_20260101*.md", tenant_id="tea")

    assert summary.imported == 1
    assert summary.skipped == 1
    assert engine.ingest_file.call_count == 1


def test_ingest_tea_reports_glob(tmp_path, monkeypatch):
    from app.integrations.tea import config as cfg_mod

    settings = cfg_mod.TeaSettings(
        enabled=True,
        home=tmp_path,
        python="python3",
        timeout_sec=30,
        kb_tenant="tea",
        transport="subprocess",
        mcp_command="python3",
        mcp_args=(),
        mcp_timeout_sec=30,
    )
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "SEED_20260101_120000.md").write_text("# SEED\nhello", encoding="utf-8")

    monkeypatch.setattr("app.integrations.tea.config.tea_settings", settings)

    engine = MagicMock()
    engine.ingest_file.return_value = 2
    with patch("app.services.document_import.get_rag_engine", return_value=engine):
        summary = ingest_tea_reports(only_glob="SEED_*.md", tenant_id="tea")

    assert summary.imported == 1
    assert summary.failed == 0
    engine.ingest_file.assert_called_once()
    call_kw = engine.ingest_file.call_args.kwargs
    assert call_kw["tenant_id"] == "tea"
    assert call_kw["extra_metadata"]["source"] == "tea"
