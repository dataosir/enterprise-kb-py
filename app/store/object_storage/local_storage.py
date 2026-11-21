from __future__ import annotations

import re
import shutil
from pathlib import Path

from app.config import UPLOAD_DIR

_ASSET_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SUFFIX_RE = re.compile(r"^\.[A-Za-z0-9]{1,8}$")


def _normalize_asset(asset_id: str, suffix: str) -> tuple[str, str]:
    if not _ASSET_ID_RE.fullmatch(asset_id):
        raise ValueError(f"Invalid asset id: {asset_id}")
    normalized = suffix if suffix.startswith(".") else f".{suffix}"
    if not _SUFFIX_RE.fullmatch(normalized):
        raise ValueError(f"Invalid asset suffix: {suffix}")
    return asset_id, normalized.lower()


class LocalObjectStorage:
  def __init__(self) -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

  @property
  def backend(self) -> str:
    return "local"

  def status(self) -> str:
    return "connected"

  def put_upload(self, tenant_id: str, doc_id: str, filename: str, content: bytes) -> str:
    tenant_dir = UPLOAD_DIR / tenant_id
    tenant_dir.mkdir(parents=True, exist_ok=True)
    saved_path = tenant_dir / f"{doc_id}_{filename}"
    saved_path.write_bytes(content)
    return str(saved_path)

  def read_bytes(self, storage_ref: str) -> bytes:
    return Path(storage_ref).read_bytes()

  def _asset_dir(self, tenant_id: str, doc_id: str) -> Path:
    return UPLOAD_DIR / tenant_id / doc_id / "assets"

  def put_asset(
    self,
    tenant_id: str,
    doc_id: str,
    asset_id: str,
    content: bytes,
    suffix: str = ".png",
  ) -> str:
    asset_id, suffix = _normalize_asset(asset_id, suffix)
    asset_dir = self._asset_dir(tenant_id, doc_id)
    asset_dir.mkdir(parents=True, exist_ok=True)
    path = asset_dir / f"{asset_id}{suffix}"
    path.write_bytes(content)
    return str(path)

  def get_asset_bytes(
    self,
    tenant_id: str,
    doc_id: str,
    asset_id: str,
    suffix: str = ".png",
  ) -> bytes:
    asset_id, suffix = _normalize_asset(asset_id, suffix)
    path = self._asset_dir(tenant_id, doc_id) / f"{asset_id}{suffix}"
    if not path.is_file():
      raise FileNotFoundError(f"Asset not found: {asset_id}{suffix}")
    return path.read_bytes()

  def delete_doc_assets(self, tenant_id: str, doc_id: str) -> None:
    asset_dir = self._asset_dir(tenant_id, doc_id)
    if asset_dir.is_dir():
      shutil.rmtree(asset_dir, ignore_errors=True)

  def resolve_local_path(self, storage_ref: str) -> Path:
    return Path(storage_ref)

  def delete(self, storage_ref: str) -> None:
    path = Path(storage_ref)
    if self.is_managed_upload(storage_ref) and path.exists():
      path.unlink(missing_ok=True)

  def is_managed_upload(self, storage_ref: str) -> bool:
    path = Path(storage_ref)
    try:
      path.resolve().relative_to(UPLOAD_DIR.resolve())
      return True
    except ValueError:
      return False
