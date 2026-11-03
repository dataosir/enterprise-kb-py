"""解析本地 Embedding 模型路径（HuggingFace Hub / ModelScope / 已缓存目录）。"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from app.config import DATA_DIR, EMBEDDING_DOWNLOAD_SOURCE, HF_ENDPOINT, LOCAL_EMBEDDING_MODEL

logger = logging.getLogger(__name__)

# HuggingFace repo id → ModelScope 模型 id（国内网络更稳定）
MODELSCOPE_REPO_MAP: dict[str, str] = {
    "BAAI/bge-small-zh-v1.5": "AI-ModelScope/bge-small-zh-v1.5",
}


def _safe_dir_name(repo_id: str) -> str:
    return repo_id.replace("/", "--")


def _local_model_dir(repo_id: str) -> Path:
    return DATA_DIR / "models" / _safe_dir_name(repo_id)


def _looks_like_local_model(path: Path) -> bool:
    return path.is_dir() and (path / "config.json").is_file()


def _download_via_huggingface(repo_id: str, target: Path) -> Path:
    from huggingface_hub import snapshot_download

    endpoint = (HF_ENDPOINT or "").strip().rstrip("/") or None
    logger.info("Downloading embedding model %s via HuggingFace (%s)...", repo_id, endpoint or "huggingface.co")
    cache = snapshot_download(
        repo_id,
        local_dir=str(target),
        endpoint=endpoint,
    )
    return Path(cache)


def _download_via_modelscope(repo_id: str, target: Path) -> Path:
    from modelscope import snapshot_download

    ms_id = MODELSCOPE_REPO_MAP.get(repo_id, repo_id)
    logger.info("Downloading embedding model %s via ModelScope (%s)...", repo_id, ms_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        shutil.rmtree(target)
    downloaded = snapshot_download(ms_id, local_dir=str(target))
    return Path(downloaded)


def resolve_local_embedding_model(model_id: str | None = None) -> str:
    """
    返回 HuggingFaceEmbeddings 可用的 model_name：本地目录绝对路径或 Hub repo id。

    优先级：已有本地路径/缓存 →（按 EMBEDDING_DOWNLOAD_SOURCE）Hub / ModelScope 下载到 data/models/。
    """
    repo_id = (model_id or LOCAL_EMBEDDING_MODEL).strip()
    if not repo_id:
        raise ValueError("LOCAL_EMBEDDING_MODEL is empty")

    direct = Path(repo_id).expanduser()
    if direct.is_dir() and _looks_like_local_model(direct):
        return str(direct.resolve())

    cached = _local_model_dir(repo_id)
    if _looks_like_local_model(cached):
        return str(cached.resolve())

    source = (EMBEDDING_DOWNLOAD_SOURCE or "auto").lower()
    if source == "auto" and "hf-mirror.com" in (HF_ENDPOINT or ""):
        # hf-mirror 对 resolve 路径常 308 到 huggingface.co，国内直连 Hub 易失败
        source = "modelscope"
    if source == "local_only":
        raise FileNotFoundError(
            f"Embedding model not found locally: {cached}. "
            "Set EMBEDDING_DOWNLOAD_SOURCE=auto|modelscope or run with network once."
        )

    errors: list[str] = []

    if source in {"auto", "huggingface"}:
        try:
            path = _download_via_huggingface(repo_id, cached)
            return str(path.resolve())
        except Exception as exc:
            errors.append(f"HuggingFace: {exc}")
            if source == "huggingface":
                raise

    if source in {"auto", "modelscope"}:
        try:
            path = _download_via_modelscope(repo_id, cached)
            return str(path.resolve())
        except Exception as exc:
            errors.append(f"ModelScope: {exc}")
            raise RuntimeError(
                "Failed to load local embedding model. "
                + "; ".join(errors)
            ) from exc

    raise ValueError(f"Unknown EMBEDDING_DOWNLOAD_SOURCE: {EMBEDDING_DOWNLOAD_SOURCE}")
