from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from app.config import BASE_DIR, DATA_DIR
from app.integrations.tea.config import tea_settings

logger = logging.getLogger(__name__)

MD_SUFFIXES = {".md", ".markdown"}
CUSTOM_IMPORT_ROOTS_FILE = DATA_DIR / "import_roots_custom.json"


def _load_custom_import_root_strings() -> list[str]:
    if not CUSTOM_IMPORT_ROOTS_FILE.is_file():
        return []
    try:
        raw = json.loads(CUSTOM_IMPORT_ROOTS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("load custom import roots failed: %s", exc)
        return []
    if not isinstance(raw, list):
        return []
    return [str(p).strip() for p in raw if str(p).strip()]


def _save_custom_import_root_strings(paths: list[str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    unique: list[str] = []
    seen: set[str] = set()
    for p in paths:
        key = str(Path(p).expanduser().resolve())
        if key not in seen:
            seen.add(key)
            unique.append(key)
    CUSTOM_IMPORT_ROOTS_FILE.write_text(
        json.dumps(unique, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def custom_import_roots() -> list[Path]:
    roots: list[Path] = []
    for raw in _load_custom_import_root_strings():
        p = Path(raw).expanduser()
        if p.is_dir():
            roots.append(p.resolve())
    return roots


def add_custom_import_root(folder_path: str) -> Path:
    target = Path(folder_path).expanduser().resolve()
    if not target.is_dir():
        raise ValueError(f"不是有效目录: {folder_path}")
    existing = {str(r) for r in custom_import_roots()}
    key = str(target)
    if key not in existing:
        _save_custom_import_root_strings(_load_custom_import_root_strings() + [key])
    return target


def list_import_roots_meta() -> list[dict]:
    from app.config import DOCUMENT_IMPORT_ROOTS

    entries: list[dict] = []
    seen: set[str] = set()

    def add(path: Path, source: str) -> None:
        if not path.is_dir():
            return
        key = str(path.resolve())
        if key in seen:
            return
        seen.add(key)
        entries.append({"path": key, "source": source})

    add(DATA_DIR.resolve(), "data")
    add(BASE_DIR.resolve(), "project")
    if tea_settings.home.is_dir():
        add(tea_settings.home.resolve(), "tea")
    for raw in DOCUMENT_IMPORT_ROOTS:
        add(Path(raw).expanduser(), "env")
    for path in custom_import_roots():
        add(path, "custom")
    return entries


def allowed_import_roots() -> list[Path]:
    from app.config import DOCUMENT_IMPORT_ROOTS

    roots: list[Path] = [DATA_DIR.resolve(), BASE_DIR.resolve()]
    if tea_settings.home.is_dir():
        roots.append(tea_settings.home.resolve())
    for raw in DOCUMENT_IMPORT_ROOTS:
        p = Path(raw).expanduser()
        if p.is_dir():
            roots.append(p.resolve())
    roots.extend(custom_import_roots())
    # 去重保序
    seen: set[str] = set()
    unique: list[Path] = []
    for r in roots:
        key = str(r)
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def resolve_import_folder(folder_path: str) -> Path:
    target = Path(folder_path).expanduser().resolve()
    if not target.is_dir():
        raise ValueError(f"不是有效目录: {folder_path}")
    for root in allowed_import_roots():
        try:
            target.relative_to(root)
            return target
        except ValueError:
            continue
    roots_display = ", ".join(str(r) for r in allowed_import_roots())
    raise ValueError(f"目录不在允许范围内。允许根: {roots_display}")


def _containing_root(path: Path) -> Path | None:
    resolved = path.resolve()
    for root in allowed_import_roots():
        try:
            resolved.relative_to(root)
            return root
        except ValueError:
            continue
    return None


def browse_import_folder(path: str | None) -> dict:
    """列出允许导入的根目录或某路径下的子目录（供 UI 点选，无需手输路径）。"""
    if path is None or not str(path).strip():
        entries = []
        for root in allowed_import_roots():
            label = root.name or str(root)
            entries.append(
                {
                    "name": label,
                    "path": str(root),
                    "kind": "root",
                    "markdownCount": None,
                }
            )
        return {
            "path": None,
            "parentPath": None,
            "markdownCount": 0,
            "entries": entries,
        }

    folder = resolve_import_folder(path.strip())
    root = _containing_root(folder)
    if root is None:
        raise ValueError("目录不在允许范围内")

    entries: list[dict] = []
    try:
        for child in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            if _containing_root(child) is None:
                continue
            md_here = len(collect_markdown_files(child, recursive=False))
            entries.append(
                {
                    "name": child.name,
                    "path": str(child.resolve()),
                    "kind": "directory",
                    "markdownCount": md_here,
                }
            )
    except OSError as exc:
        logger.warning("browse_import_folder list failed: %s", exc)

    md_recursive = len(collect_markdown_files(folder, recursive=True))
    parent_path: str | None
    if folder.resolve() == root.resolve():
        parent_path = ""
    else:
        parent = folder.parent.resolve()
        if _containing_root(parent) is not None:
            parent_path = str(parent)
        else:
            parent_path = ""

    return {
        "path": str(folder.resolve()),
        "parentPath": parent_path,
        "markdownCount": md_recursive,
        "entries": entries,
    }


def collect_markdown_files(folder: Path, *, recursive: bool = True) -> list[Path]:
    pattern = "**/*" if recursive else "*"
    files: list[Path] = []
    for path in folder.glob(pattern):
        if path.is_file() and path.suffix.lower() in MD_SUFFIXES:
            files.append(path)
    return sorted(files)


def stable_doc_id_for_path(file_path: Path, tenant_id: str) -> str:
    digest = hashlib.sha256(f"{tenant_id}:{file_path}".encode()).hexdigest()[:24]
    return f"md-{digest}"


def filter_tea_report_files(files: list[Path]) -> tuple[list[Path], int]:
    """同一交易日只保留 mtime 最新的一份 SEED 报告。"""
    skipped = 0
    seed_by_date: dict[str, Path] = {}
    seed_mtime: dict[str, float] = {}
    others: list[Path] = []
    for path in files:
        name = path.name
        if name.startswith("SEED_") and name.endswith(".md"):
            parts = name.replace(".md", "").split("_")
            if len(parts) >= 2 and parts[1].isdigit():
                trade_date = parts[1]
                mtime = path.stat().st_mtime
                prev = seed_by_date.get(trade_date)
                if prev is None or mtime > seed_mtime[trade_date]:
                    if prev is not None:
                        skipped += 1
                    seed_by_date[trade_date] = path
                    seed_mtime[trade_date] = mtime
                else:
                    skipped += 1
                continue
        others.append(path)
    merged = others + list(seed_by_date.values())
    return sorted(merged), skipped


def tea_doc_id_for_report(file_path: Path) -> str | None:
    name = file_path.name
    if name.startswith("SEED_") and name.endswith(".md"):
        # SEED_20261104_143051.md → tea-seed-20261104
        parts = name.replace(".md", "").split("_")
        if len(parts) >= 2 and parts[1].isdigit():
            return f"tea-seed-{parts[1]}"
    if name.startswith("WEEKLY_") and name.endswith(".md"):
        stem = name.replace(".md", "").replace("WEEKLY_", "")
        return f"tea-weekly-{stem}"
    if name.startswith("retrospective_"):
        h = hashlib.sha256(name.encode()).hexdigest()[:12]
        return f"tea-retro-{h}"
    return None
