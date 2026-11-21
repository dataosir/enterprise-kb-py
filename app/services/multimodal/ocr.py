from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from functools import lru_cache

from app.config import OCR_ENABLED, OCR_LANG

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OcrResult:
    text: str
    confidence: float | None


@lru_cache(maxsize=1)
def _ocr_deps():
    try:
        import pytesseract
        from PIL import Image

        return pytesseract, Image
    except Exception as exc:  # noqa: BLE001 — 可选依赖，缺失时降级
        logger.info("OCR 依赖不可用，图片文本提取已关闭: %s", exc)
        return None


def ocr_available() -> bool:
    if OCR_ENABLED in {"false", "0", "no", "off"}:
        return False
    return _ocr_deps() is not None


def ocr_image_bytes(data: bytes, *, lang: str | None = None) -> OcrResult:
    if not data or not ocr_available():
        return OcrResult(text="", confidence=None)

    deps = _ocr_deps()
    if deps is None:
        return OcrResult(text="", confidence=None)
    pytesseract, Image = deps

    try:
        image = Image.open(io.BytesIO(data))
        if image.mode not in {"RGB", "L"}:
            image = image.convert("RGB")
        selected_lang = lang or OCR_LANG
        try:
            payload = pytesseract.image_to_data(
                image,
                lang=selected_lang,
                output_type=pytesseract.Output.DICT,
            )
        except Exception:
            if "+" not in selected_lang:
                raise
            # 未安装中文语言包时退回英文，避免整篇文档因 OCR 语言缺失失败
            logger.warning("OCR 语言包不可用（%s），尝试使用 eng", selected_lang)
            payload = pytesseract.image_to_data(
                image,
                lang="eng",
                output_type=pytesseract.Output.DICT,
            )
    except Exception as exc:  # noqa: BLE001 — OCR 失败不应阻断整篇文档
        logger.warning("OCR 失败，已跳过该图片: %s", exc)
        return OcrResult(text="", confidence=None)

    words: list[str] = []
    confidences: list[float] = []
    for text, conf in zip(payload.get("text", []), payload.get("conf", []), strict=False):
        clean = str(text or "").strip()
        if not clean:
            continue
        words.append(clean)
        try:
            value = float(conf)
        except (TypeError, ValueError):
            continue
        if value >= 0:
            confidences.append(value / 100.0)

    if not words:
        return OcrResult(text="", confidence=None)
    confidence = sum(confidences) / len(confidences) if confidences else None
    return OcrResult(text=" ".join(words), confidence=confidence)
