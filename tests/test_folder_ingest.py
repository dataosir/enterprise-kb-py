from __future__ import annotations

from pathlib import Path

import pytest

from app.services.folder_ingest import (
    add_custom_import_root,
    browse_import_folder,
    collect_markdown_files,
    list_import_roots_meta,
    resolve_import_folder,
    stable_doc_id_for_path,
    tea_doc_id_for_report,
)


def test_collect_markdown_files(tmp_path: Path):
    (tmp_path / "a.md").write_text("# hi", encoding="utf-8")
    (tmp_path / "b.txt").write_text("x", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "c.md").write_text("# nested", encoding="utf-8")
    flat = collect_markdown_files(tmp_path, recursive=False)
    assert len(flat) == 1
    deep = collect_markdown_files(tmp_path, recursive=True)
    assert len(deep) == 2


def test_resolve_import_folder_allows_data_dir(tmp_path: Path, monkeypatch):
    import app.services.folder_ingest as fi

    monkeypatch.setattr(fi, "DATA_DIR", tmp_path)
    sub = tmp_path / "docs"
    sub.mkdir()
    resolved = resolve_import_folder(str(sub))
    assert resolved == sub.resolve()


def test_tea_doc_id_seed():
    assert tea_doc_id_for_report(Path("SEED_20261104_143051.md")) == "tea-seed-20261104"


def test_stable_doc_id():
    p = Path("/tmp/x.md")
    a = stable_doc_id_for_path(p, "default")
    b = stable_doc_id_for_path(p, "default")
    assert a == b
    assert a.startswith("md-")


def test_browse_import_folder_roots_and_children(tmp_path: Path, monkeypatch):
    import app.services.folder_ingest as fi

    monkeypatch.setattr(fi, "DATA_DIR", tmp_path)
    monkeypatch.setattr(fi, "CUSTOM_IMPORT_ROOTS_FILE", tmp_path / "import_roots_custom.json")
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "a.md").write_text("# a", encoding="utf-8")
    sub = reports / "weekly"
    sub.mkdir()
    (sub / "b.md").write_text("# b", encoding="utf-8")

    roots_view = browse_import_folder(None)
    assert roots_view["path"] is None
    assert any(e["path"] == str(tmp_path.resolve()) for e in roots_view["entries"])

    inside = browse_import_folder(str(reports))
    assert inside["path"] == str(reports.resolve())
    assert inside["markdownCount"] == 2
    names = {e["name"] for e in inside["entries"]}
    assert "weekly" in names


def test_add_custom_import_root_allows_nested_browse(tmp_path: Path, monkeypatch):
    import app.services.folder_ingest as fi

    app_root = tmp_path / "app_root"
    app_root.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(fi, "BASE_DIR", app_root)
    monkeypatch.setattr(fi, "DATA_DIR", data)
    monkeypatch.setattr(fi, "CUSTOM_IMPORT_ROOTS_FILE", data / "import_roots_custom.json")
    external = tmp_path / "external"
    external.mkdir()
    docs = external / "notes"
    docs.mkdir()
    (docs / "x.md").write_text("# x", encoding="utf-8")

    with pytest.raises(ValueError):
        resolve_import_folder(str(docs))

    add_custom_import_root(str(external))
    resolved = resolve_import_folder(str(docs))
    assert resolved == docs.resolve()

    meta = list_import_roots_meta()
    assert any(m["path"] == str(external.resolve()) and m["source"] == "custom" for m in meta)
