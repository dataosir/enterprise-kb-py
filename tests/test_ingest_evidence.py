"""入库时把多模态证据转换为带溯源元数据的 chunk Document。"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from app.services import RagEngine
from app.services.multimodal.extractor import Evidence


def test_evidence_to_documents_persists_assets_and_provenance() -> None:
    engine = object.__new__(RagEngine)
    engine.object_storage = MagicMock()
    created_at = datetime(2026, 1, 2, tzinfo=timezone.utc)

    docs = engine._evidence_to_documents(
        [
            Evidence(
                text="扫描页文字",
                metadata={"modality": "page_scan", "page": 1, "bbox": "0,0,1,1"},
                asset_id="p1_page",
                asset_bytes=b"png",
                asset_suffix=".png",
            ),
            Evidence(
                text="原始图片",
                metadata={"modality": "image"},
                asset_id="original",
            ),
            Evidence(text="   "),
        ],
        doc_id="doc-1",
        filename="scan.pdf",
        tenant_id="tenant-a",
        created_at=created_at,
        extra_metadata={"source": "folder_upload"},
    )

    assert len(docs) == 2
    scan, original = docs
    assert scan.metadata["doc_id"] == "doc-1"
    assert scan.metadata["tenant_id"] == "tenant-a"
    assert scan.metadata["created_at"] == created_at.isoformat()
    assert scan.metadata["doc_status"] == "READY"
    assert scan.metadata["modality"] == "page_scan"
    assert scan.metadata["page"] == 1
    assert scan.metadata["asset_url"] == "/api/documents/doc-1/assets/p1_page.png"
    assert scan.metadata["source"] == "folder_upload"
    assert original.metadata["asset_url"] == "/api/documents/doc-1/assets/original"
    assert original.metadata["asset_id"] == "original"

    engine.object_storage.put_asset.assert_called_once_with(
        "tenant-a", "doc-1", "p1_page", b"png", ".png"
    )
