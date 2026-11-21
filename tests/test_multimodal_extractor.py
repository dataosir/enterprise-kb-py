"""多模态证据抽取：图片 OCR、PDF 文本页与扫描页。"""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.services.multimodal import extractor
from app.services.multimodal.ocr import OcrResult


def test_text_file_returns_text_evidence(tmp_path) -> None:
    path = tmp_path / "policy.md"
    path.write_text("考勤制度\n每天 9 点上班。", encoding="utf-8")

    evidence = extractor.extract_evidence(path, path.name)

    assert len(evidence) == 1
    assert "考勤制度" in evidence[0].text
    assert evidence[0].metadata["modality"] == "text"


def test_standalone_image_uses_ocr(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "invoice.png"
    path.write_bytes(b"fake-image")
    monkeypatch.setattr(
        extractor,
        "ocr_image_bytes",
        lambda data, **kwargs: OcrResult(text="发票号码 123", confidence=0.9),
    )

    evidence = extractor.extract_evidence(path, path.name)

    assert len(evidence) == 1
    assert evidence[0].text == "发票号码 123"
    assert evidence[0].metadata["modality"] == "image"
    assert evidence[0].metadata["ocr_confidence"] == 0.9
    assert evidence[0].asset_id == "original"
    assert evidence[0].asset_bytes is None


def _png_bytes(size: int = 32) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (size, size), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_pdf_extracts_page_text_and_embedded_image(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fitz = pytest.importorskip("pymupdf")
    path = tmp_path / "report.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Enterprise knowledge base policy " * 3)
    page.insert_image(fitz.Rect(72, 120, 220, 260), stream=_png_bytes())
    doc.save(str(path))
    doc.close()

    monkeypatch.setattr(extractor, "ocr_available", lambda: False)
    monkeypatch.setattr(extractor, "PDF_IMAGE_MIN_BYTES", 0)
    monkeypatch.setattr(
        extractor,
        "ocr_image_bytes",
        lambda data, **kwargs: OcrResult(text="架构示意图", confidence=0.8),
    )

    evidence = extractor.extract_evidence(path, path.name)
    modalities = {item.metadata["modality"] for item in evidence}
    image_items = [item for item in evidence if item.metadata["modality"] == "image"]

    assert "text" in modalities
    assert len(image_items) == 1
    image = image_items[0]
    assert image.text == "架构示意图"
    assert image.metadata["page"] == 1
    assert image.asset_id and image.asset_id.startswith("p1_img")
    assert image.asset_bytes
    text_item = next(item for item in evidence if item.metadata["modality"] == "text")
    assert text_item.metadata["bbox"]
    assert "page" in text_item.metadata


def test_pdf_scanned_page_falls_back_to_ocr(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fitz = pytest.importorskip("pymupdf")
    path = tmp_path / "scan.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(str(path))
    doc.close()

    monkeypatch.setattr(extractor, "ocr_available", lambda: True)
    monkeypatch.setattr(extractor, "OCR_MIN_PAGE_CHARS", 40)
    monkeypatch.setattr(
        extractor,
        "ocr_image_bytes",
        lambda data, **kwargs: OcrResult(text="扫描页内容", confidence=0.7),
    )

    evidence = extractor.extract_evidence(path, path.name)

    assert len(evidence) == 1
    item = evidence[0]
    assert item.metadata["modality"] == "page_scan"
    assert item.metadata["page"] == 1
    assert item.asset_id == "p1_page"
    assert item.asset_bytes and item.asset_bytes.startswith(b"\x89PNG")


def test_multimodal_disabled_still_parses_pdf_text(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fitz = pytest.importorskip("pymupdf")
    path = tmp_path / "plain.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Plain PDF text")
    doc.save(str(path))
    doc.close()

    monkeypatch.setattr(extractor, "MULTIMODAL_ENABLED", False)

    evidence = extractor.extract_evidence(path, path.name)

    assert len(evidence) == 1
    assert "Plain PDF text" in evidence[0].text
