from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from app.services.folder_ingest import (
    collect_markdown_files,
    filter_tea_report_files,
    resolve_import_folder,
    stable_doc_id_for_path,
    tea_doc_id_for_report,
)
from app.services.rag_engine import RagEngine, get_rag_engine

logger = logging.getLogger(__name__)


@dataclass
class FolderIngestItem:
    doc_id: str
    filename: str
    chunk_count: int
    status: str
    message: str


@dataclass
class FolderIngestSummary:
    imported: int
    failed: int
    skipped: int
    items: list[FolderIngestItem]


def ingest_markdown_folder(
    folder_path: str,
    tenant_id: str,
    *,
    recursive: bool = True,
    source: str = "folder",
    rag: RagEngine | None = None,
) -> FolderIngestSummary:
    engine = rag or get_rag_engine()
    folder = resolve_import_folder(folder_path)
    files = collect_markdown_files(folder, recursive=recursive)
    if source == "tea":
        files, dedup_skipped = filter_tea_report_files(files)
    else:
        dedup_skipped = 0
    items: list[FolderIngestItem] = []
    imported = failed = skipped = dedup_skipped

    for file_path in files:
        filename = file_path.name
        doc_id = tea_doc_id_for_report(file_path) if source == "tea" else stable_doc_id_for_path(
            file_path, tenant_id
        )

        try:
            engine.delete_document(doc_id, tenant_id)
        except Exception:
            logger.debug("No prior doc to delete: %s", doc_id)

        try:
            extra_meta = {"source": source}
            if source == "tea":
                extra_meta["doc_type"] = _tea_doc_type(filename)
            count = engine.ingest_file(
                file_path,
                filename,
                doc_id,
                file_size=file_path.stat().st_size,
                tenant_id=tenant_id,
                extra_metadata=extra_meta,
            )
            imported += 1
            items.append(
                FolderIngestItem(
                    doc_id=doc_id,
                    filename=filename,
                    chunk_count=count,
                    status="READY" if count else "FAILED",
                    message=f"{count} chunks",
                )
            )
        except Exception as exc:
            failed += 1
            logger.exception("Ingest failed %s", file_path)
            items.append(
                FolderIngestItem(
                    doc_id=doc_id or str(uuid4()),
                    filename=filename,
                    chunk_count=0,
                    status="FAILED",
                    message=str(exc)[:200],
                )
            )

    return FolderIngestSummary(imported=imported, failed=failed, skipped=skipped, items=items)


def _tea_doc_type(filename: str) -> str:
    if filename.startswith("SEED_"):
        return "seed"
    if filename.startswith("WEEKLY_"):
        return "weekly"
    if filename.startswith("retrospective_"):
        return "retrospective"
    return "md"


def ingest_tea_reports(
    *,
    only_glob: str | None = None,
    include_docs: bool = False,
    tenant_id: str | None = None,
) -> FolderIngestSummary:
    from app.integrations.tea.config import tea_settings

    if not tea_settings.available():
        raise ValueError("TEA 未启用或 TEA_HOME 不可用")
    tenant = tenant_id or tea_settings.kb_tenant
    reports = tea_settings.home / "reports"
    if only_glob:
        files = sorted(reports.glob(only_glob))
        files = [f for f in files if f.is_file() and f.suffix.lower() in {".md", ".markdown"}]
        files, dedup_skipped = filter_tea_report_files(files)
        if not files:
            return FolderIngestSummary(imported=0, failed=0, skipped=dedup_skipped, items=[])
        # 单文件 batch：临时目录逻辑 — ingest each
        engine = get_rag_engine()
        items: list[FolderIngestItem] = []
        imported = failed = 0
        skipped = dedup_skipped
        for file_path in files:
            doc_id = tea_doc_id_for_report(file_path) or stable_doc_id_for_path(file_path, tenant)
            try:
                engine.delete_document(doc_id, tenant)
            except Exception:
                pass
            try:
                count = engine.ingest_file(
                    file_path,
                    file_path.name,
                    doc_id,
                    file_size=file_path.stat().st_size,
                    tenant_id=tenant,
                    extra_metadata={"source": "tea", "doc_type": _tea_doc_type(file_path.name)},
                )
                imported += 1
                items.append(
                    FolderIngestItem(
                        doc_id=doc_id,
                        filename=file_path.name,
                        chunk_count=count,
                        status="READY",
                        message=f"{count} chunks",
                    )
                )
            except Exception as exc:
                failed += 1
                items.append(
                    FolderIngestItem(
                        doc_id=doc_id,
                        filename=file_path.name,
                        chunk_count=0,
                        status="FAILED",
                        message=str(exc)[:200],
                    )
                )
        return FolderIngestSummary(imported=imported, failed=failed, skipped=skipped, items=items)

    summary = ingest_markdown_folder(str(reports), tenant, recursive=False, source="tea")
    if include_docs:
        docs_dir = tea_settings.home / "docs"
        if docs_dir.is_dir():
            doc_sum = ingest_markdown_folder(str(docs_dir), tenant, recursive=True, source="tea")
            summary = FolderIngestSummary(
                imported=summary.imported + doc_sum.imported,
                failed=summary.failed + doc_sum.failed,
                skipped=summary.skipped + doc_sum.skipped,
                items=summary.items + doc_sum.items,
            )
    return summary
