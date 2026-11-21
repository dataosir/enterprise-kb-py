"""对象存储派生素材的写入、读取与清理。"""

from __future__ import annotations

import pytest

from app.store.object_storage import local_storage


def test_local_asset_roundtrip(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_storage, "UPLOAD_DIR", tmp_path)
    storage = local_storage.LocalObjectStorage()

    upload_ref = storage.put_upload("tenant-a", "doc-1", "a.pdf", b"%PDF")
    assert storage.read_bytes(upload_ref) == b"%PDF"

    storage.put_asset("tenant-a", "doc-1", "p1_img1", b"image", "PNG")
    assert storage.get_asset_bytes("tenant-a", "doc-1", "p1_img1", ".png") == b"image"

    with pytest.raises(FileNotFoundError):
        storage.get_asset_bytes("tenant-b", "doc-1", "p1_img1", ".png")

    storage.delete_doc_assets("tenant-a", "doc-1")
    with pytest.raises(FileNotFoundError):
        storage.get_asset_bytes("tenant-a", "doc-1", "p1_img1", ".png")

    assert (tmp_path / "tenant-a" / "doc-1" / "assets").exists() is False


@pytest.mark.parametrize("asset_id", ["../escape", "a/b", "", "x" * 65])
def test_local_asset_rejects_invalid_id(
    tmp_path, monkeypatch: pytest.MonkeyPatch, asset_id: str
) -> None:
    monkeypatch.setattr(local_storage, "UPLOAD_DIR", tmp_path)
    storage = local_storage.LocalObjectStorage()

    with pytest.raises(ValueError):
        storage.put_asset("tenant-a", "doc-1", asset_id, b"data")


def test_local_asset_rejects_invalid_suffix(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(local_storage, "UPLOAD_DIR", tmp_path)
    storage = local_storage.LocalObjectStorage()

    with pytest.raises(ValueError):
        storage.put_asset("tenant-a", "doc-1", "p1", b"data", "../x")
