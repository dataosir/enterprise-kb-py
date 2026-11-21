from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class RetrievedChunk:
    filename: str
    content: str
    snippet: str
    score: float = 0.0
    relevance: float | None = None
    doc_id: str = ""
    modality: str = "text"
    page: int | None = None
    bbox: str | None = None
    asset_url: str | None = None
    score_breakdown: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class DocumentRecord:
    id: str
    filename: str
    file_path: str
    file_size: int
    chunk_count: int
    status: str
    created_at: datetime
    tenant_id: str = "default"

    def to_api_dict(self) -> dict:
        return {
            "id": self.id,
            "filename": self.filename,
            "fileSize": self.file_size,
            "chunkCount": self.chunk_count,
            "status": self.status,
            "createdAt": self.created_at.isoformat(),
        }
