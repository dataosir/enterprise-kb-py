from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from app.integrations.tea.config import tea_settings
from app.integrations.tea.runner import TeaResult, run_tea_cli
from app.integrations.tea.sanitize import strip_ansi, truncate

_STOCK_CODE_RE = re.compile(r"\b(\d{6})\b")

READONLY_TOOL_NAMES = frozenset(
    {
        "tea_weather",
        "tea_seed_show",
        "tea_status",
        "tea_followthrough",
        "tea_watch",
    }
)
CONTROLLED_TOOL_NAMES = frozenset({"tea_eval"})


@dataclass(frozen=True)
class TeaToolSpec:
    name: str
    label: str
    description: str


TOOL_CATALOG: list[TeaToolSpec] = [
    TeaToolSpec("tea_weather", "市场天气", "等价 `tea weather`，返回市场周期与情绪摘要"),
    TeaToolSpec("tea_seed_show", "最新 SEED", "读最新 SEED 报告或 `tea seed-show`"),
    TeaToolSpec("tea_status", "今日状态", "等价 `tea status --weather`"),
    TeaToolSpec("tea_followthrough", "跟涨看板", "等价 `tea followthrough`"),
    TeaToolSpec("tea_watch", "观察池", "读取 watch_pool.json 摘要"),
    TeaToolSpec(
        "tea_eval",
        "单票模拟评估",
        "等价 `tea eval <code>`，只算不买，不写交易计划",
    ),
]


def parse_stock_code(text: str) -> str | None:
    match = _STOCK_CODE_RE.search(text.strip())
    if not match:
        return None
    return match.group(1)


def _latest_seed_markdown() -> TeaResult:
    reports = Path(tea_settings.home) / "reports"
    if not reports.is_dir():
        return TeaResult(
            ok=False,
            stdout="",
            stderr=f"reports 目录不存在: {reports}",
            exit_code=1,
            command=[],
        )
    files = sorted(reports.glob("SEED_*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return run_tea_cli(["seed-show"])
    latest = files[0]
    try:
        body = latest.read_text(encoding="utf-8")
    except OSError as exc:
        return TeaResult(ok=False, stdout="", stderr=str(exc), exit_code=1, command=[])
    header = f"文件: {latest.name}\n\n"
    return TeaResult(ok=True, stdout=header + body, stderr="", exit_code=0, command=["read", str(latest)])


def _watch_pool_summary() -> TeaResult:
    path = Path(tea_settings.home) / "data" / "watch_pool.json"
    if not path.is_file():
        return TeaResult(ok=False, stdout="", stderr="watch_pool.json 不存在", exit_code=1, command=[])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return TeaResult(ok=False, stdout="", stderr=str(exc), exit_code=1, command=[])
    if isinstance(data, list):
        codes = [str(x.get("code", x)) if isinstance(x, dict) else str(x) for x in data]
        text = f"观察池 {len(codes)} 只: {', '.join(codes[:30])}"
        if len(codes) > 30:
            text += " …"
        return TeaResult(ok=True, stdout=text, stderr="", exit_code=0, command=["read", str(path)])
    return TeaResult(ok=True, stdout=str(data)[:4000], stderr="", exit_code=0, command=["read", str(path)])


def _normalize_result(result: TeaResult) -> TeaResult:
    stdout = truncate(strip_ansi(result.stdout))
    stderr = strip_ansi(result.stderr)
    return TeaResult(
        ok=result.ok,
        stdout=stdout,
        stderr=stderr,
        exit_code=result.exit_code,
        command=result.command,
    )


def execute_tea_tool_by_name(tool_name: str, *, code: str | None = None) -> TeaResult:
    name = tool_name.strip()
    if name == "tea_weather":
        return _normalize_result(run_tea_cli(["weather"]))
    if name == "tea_seed_show":
        cli = run_tea_cli(["seed-show"])
        if cli.ok and cli.stdout.strip():
            return _normalize_result(cli)
        return _normalize_result(_latest_seed_markdown())
    if name == "tea_status":
        return _normalize_result(run_tea_cli(["status", "--weather"]))
    if name == "tea_followthrough":
        return _normalize_result(run_tea_cli(["followthrough"]))
    if name == "tea_watch":
        return _normalize_result(_watch_pool_summary())
    if name == "tea_eval":
        if not code or not re.fullmatch(r"\d{6}", code):
            return TeaResult(
                ok=False,
                stdout="",
                stderr="需要 6 位股票代码",
                exit_code=1,
                command=[],
            )
        return _normalize_result(run_tea_cli(["eval", code]))
    return TeaResult(ok=False, stdout="", stderr=f"未知工具: {name}", exit_code=1, command=[])


def tea_tool_result_payload(tool_name: str, *, code: str | None = None) -> dict:
    result = execute_tea_tool_by_name(tool_name, code=code)
    return {
        "tool": tool_name,
        "ok": result.ok,
        "exitCode": result.exit_code,
        "text": result.text,
        "command": result.command,
    }
