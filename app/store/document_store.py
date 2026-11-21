from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.config import DEFAULT_TENANT
from app.models.domain import DocumentRecord


class DocumentStore:
    """文档元数据持久化 — SQLite 本地存储，无需额外服务。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'READY',
                    created_at TEXT NOT NULL,
                    tenant_id TEXT NOT NULL DEFAULT 'default'
                )
                """
            )
            self._ensure_tenant_column(conn)

    def _ensure_tenant_column(self, conn: sqlite3.Connection) -> None:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(documents)").fetchall()}
        if "tenant_id" not in columns:
            conn.execute(
                f"ALTER TABLE documents ADD COLUMN tenant_id TEXT NOT NULL DEFAULT '{DEFAULT_TENANT}'"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_documents_tenant_created ON documents (tenant_id, created_at DESC)"
        )

    def add(self, record: DocumentRecord) -> None:
        tenant_id = record.tenant_id or DEFAULT_TENANT
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    id, filename, file_path, file_size, chunk_count, status, created_at, tenant_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.filename,
                    record.file_path,
                    record.file_size,
                    record.chunk_count,
                    record.status,
                    record.created_at.isoformat(),
                    tenant_id,
                ),
            )

    def get(self, doc_id: str, tenant_id: str | None = None) -> DocumentRecord | None:
        with self._connect() as conn:
            if tenant_id is None:
                row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM documents WHERE id = ? AND tenant_id = ?",
                    (doc_id, tenant_id),
                ).fetchone()
        return self._row_to_record(row) if row else None

    def list_all(self) -> list[DocumentRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM documents ORDER BY created_at DESC").fetchall()
        return [self._row_to_record(row) for row in rows]

    def list_by_tenant(self, tenant_id: str) -> list[DocumentRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM documents WHERE tenant_id = ? ORDER BY created_at DESC",
                (tenant_id,),
            ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def delete(self, doc_id: str, tenant_id: str | None = None) -> bool:
        with self._connect() as conn:
            if tenant_id is None:
                cursor = conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
            else:
                cursor = conn.execute(
                    "DELETE FROM documents WHERE id = ? AND tenant_id = ?",
                    (doc_id, tenant_id),
                )
            return cursor.rowcount > 0

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM documents").fetchone()
        return int(row["cnt"])

    def count_ready(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM documents WHERE status = 'READY'"
            ).fetchone()
        return int(row["cnt"])

    def count_by_tenant(self, tenant_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM documents WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
        return int(row["cnt"])

    def count_ready_by_tenant(self, tenant_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM documents
                WHERE tenant_id = ? AND status = 'READY'
                """,
                (tenant_id,),
            ).fetchone()
        return int(row["cnt"])

    def status_counts(self, tenant_id: str | None = None) -> dict[str, int]:
        """按 status 聚合文档数；tenant_id 为空时为全库。"""
        with self._connect() as conn:
            if tenant_id is None:
                rows = conn.execute(
                    "SELECT status, COUNT(*) AS cnt FROM documents GROUP BY status"
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT status, COUNT(*) AS cnt FROM documents
                    WHERE tenant_id = ?
                    GROUP BY status
                    """,
                    (tenant_id,),
                ).fetchall()
        return {str(row["status"]): int(row["cnt"]) for row in rows}

    def update_chunk_count(self, doc_id: str, chunk_count: int, status: str = "READY") -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE documents
                SET chunk_count = ?, status = ?
                WHERE id = ?
                """,
                (chunk_count, status, doc_id),
            )
            return cursor.rowcount > 0

    def update_status(self, doc_id: str, status: str, chunk_count: int | None = None) -> bool:
        with self._connect() as conn:
            if chunk_count is not None:
                cursor = conn.execute(
                    "UPDATE documents SET status = ?, chunk_count = ? WHERE id = ?",
                    (status, chunk_count, doc_id),
                )
            else:
                cursor = conn.execute(
                    "UPDATE documents SET status = ? WHERE id = ?",
                    (status, doc_id),
                )
            return cursor.rowcount > 0

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> DocumentRecord:
        keys = row.keys()
        tenant_id = row["tenant_id"] if "tenant_id" in keys else DEFAULT_TENANT
        return DocumentRecord(
            id=row["id"],
            filename=row["filename"],
            file_path=row["file_path"],
            file_size=row["file_size"],
            chunk_count=row["chunk_count"],
            status=row["status"],
            created_at=datetime.fromisoformat(row["created_at"]),
            tenant_id=tenant_id,
        )


_store: DocumentStore | None = None


def get_document_store() -> DocumentStore:
    global _store
    if _store is None:
        from app.config import DB_PATH

        _store = DocumentStore(DB_PATH)
    return _store
