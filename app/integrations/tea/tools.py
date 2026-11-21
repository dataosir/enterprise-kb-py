from __future__ import annotations

import re
from dataclasses import dataclass

from app.integrations.tea.runner import TeaResult
from app.integrations.tea.transport import get_tea_transport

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


def execute_tea_tool_by_name(tool_name: str, *, code: str | None = None) -> TeaResult:
    return get_tea_transport().execute_tool(tool_name, code=code)


def tea_tool_result_payload(tool_name: str, *, code: str | None = None) -> dict:
    result = execute_tea_tool_by_name(tool_name, code=code)
    return {
        "tool": tool_name,
        "ok": result.ok,
        "exitCode": result.exit_code,
        "text": result.text,
        "command": result.command,
    }
