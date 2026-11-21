from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langchain_community.document_loaders import Docx2txtLoader, TextLoader
from langchain_core.documents import Document

from app.config import (
    MULTIMODAL_ENABLED,
    OCR_MIN_PAGE_CHARS,
    PDF_IMAGE_MIN_BYTES,
)
from app.services.multimodal.ocr import ocr_available, ocr_image_bytes

logger = logging.getLogger(__name__)

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".html", ".htm", ".csv", ".log"}
DOCX_SUFFIXES = {".doc", ".docx"}


@dataclass
class Evidence:
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)
    asset_id: str | None = None
    asset_bytes: bytes | None = None
    asset_suffix: str = ".png"


def extract_evidence(file_path: Path, filename: str) -> list[Evidence]:
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        if not MULTIMODAL_ENABLED:
            return _extract_pdf_with_pypdf(file_path)
        return _extract_pdf(file_path)
    if suffix in IMAGE_SUFFIXES:
        return _extract_image(file_path) if MULTIMODAL_ENABLED else []
    if suffix in DOCX_SUFFIXES:
        return _text_loader_evidence(file_path, Docx2txtLoader)
    if suffix in TEXT_SUFFIXES:
        return _text_loader_evidence(file_path, TextLoader)
    return _text_loader_evidence(file_path)


def _text_loader_evidence(file_path: Path, loader_cls=None) -> list[Evidence]:
    if loader_cls is TextLoader:
        loader = TextLoader(str(file_path), encoding="utf-8")
    elif loader_cls is Docx2txtLoader:
        loader = Docx2txtLoader(str(file_path))
    else:
        loader = TextLoader(str(file_path), encoding="utf-8")
    docs: list[Document] = loader.load()
    return [
        Evidence(
            text=str(doc.page_content or ""),
            metadata={"modality": "text", **dict(doc.metadata)},
        )
        for doc in docs
        if str(doc.page_content or "").strip()
    ]


def _extract_pdf(file_path: Path) -> list[Evidence]:
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz  # type: ignore[no-redef]

        return _extract_pdf_with_fitz(file_path, fitz)
    except ImportError:
        logger.info("PyMuPDF 未安装，PDF 降级为纯文本解析")
    except Exception as exc:  # noqa: BLE001 — 单篇解析失败时退回 pypdf
        logger.warning("PyMuPDF 解析失败，降级为纯文本: %s", exc)
    return _extract_pdf_with_pypdf(file_path)


def _extract_pdf_with_fitz(file_path: Path, fitz) -> list[Evidence]:
    evidence: list[Evidence] = []
    seen_xrefs: set[int] = set()
    with fitz.open(str(file_path)) as doc:
        for page_index, page in enumerate(doc):
            page_no = page_index + 1
            page_text = str(page.get_text("text") or "").strip()
            page_ocr_text = ""

            if len(page_text) < OCR_MIN_PAGE_CHARS and ocr_available():
                pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                png = pixmap.tobytes("png")
                ocr = ocr_image_bytes(png)
                if ocr.text.strip():
                    page_ocr_text = ocr.text.strip()
                    rect = page.rect
                    evidence.append(
                        Evidence(
                            text=page_ocr_text,
                            metadata={
                                "modality": "page_scan",
                                "page": page_no,
                                "bbox": _format_bbox(
                                    [rect.x0, rect.y0, rect.x1, rect.y1]
                                ),
                                "ocr_confidence": ocr.confidence,
                            },
                            asset_id=f"p{page_no}_page",
                            asset_bytes=png,
                            asset_suffix=".png",
                        )
                    )

            if page_text:
                evidence.append(
                    Evidence(
                        text=page_text,
                        metadata={
                            "modality": "text",
                            "page": page_no,
                            "bbox": _format_bbox(
                                [page.rect.x0, page.rect.y0, page.rect.x1, page.rect.y1]
                            ),
                        },
                    )
                )

            if page_ocr_text:
                continue

            for image_index, image in enumerate(page.get_images(full=True), start=1):
                xref = int(image[0])
                if xref in seen_xrefs:
                    continue
                seen_xrefs.add(xref)
                try:
                    info = doc.extract_image(xref)
                except Exception:  # noqa: BLE001 — 损坏图片跳过
                    continue
                data = info.get("image") or b""
                if len(data) < PDF_IMAGE_MIN_BYTES:
                    continue
                ocr = ocr_image_bytes(data)
                if not ocr.text.strip():
                    continue
                bbox = ""
                try:
                    rect = page.get_image_bbox(image)
                    bbox = _format_bbox([rect.x0, rect.y0, rect.x1, rect.y1])
                except Exception:  # noqa: BLE001
                    bbox = ""
                suffix = str(info.get("ext") or "png").lower()
                evidence.append(
                    Evidence(
                        text=ocr.text.strip(),
                        metadata={
                            "modality": "image",
                            "page": page_no,
                            "bbox": bbox,
                            "ocr_confidence": ocr.confidence,
                        },
                        asset_id=f"p{page_no}_img{image_index}",
                        asset_bytes=data,
                        asset_suffix=f".{suffix}",
                    )
                )
    return evidence


def _extract_pdf_with_pypdf(file_path: Path) -> list[Evidence]:
    from pypdf import PdfReader

    reader = PdfReader(str(file_path))
    evidence: list[Evidence] = []
    for page_index, page in enumerate(reader.pages):
        text = str(page.extract_text() or "").strip()
        if not text:
            continue
        evidence.append(
            Evidence(
                text=text,
                metadata={"modality": "text", "page": page_index + 1},
            )
        )
    return evidence


def _extract_image(file_path: Path) -> list[Evidence]:
    data = file_path.read_bytes()
    ocr = ocr_image_bytes(data)
    text = ocr.text.strip()
    if not text:
        return []
    return [
        Evidence(
            text=text,
            metadata={
                "modality": "image",
                "ocr_confidence": ocr.confidence,
            },
            asset_id="original",
        )
    ]


def _format_bbox(values: list[float]) -> str:
    return ",".join(f"{float(value):.2f}" for value in values)
