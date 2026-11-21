from __future__ import annotations

import re
from dataclasses import dataclass

from app.integrations.tea.config import tea_settings
from app.integrations.tea.runner import TeaResult
from app.integrations.tea.tools import execute_tea_tool_by_name, parse_stock_code
from app.integrations.tea.transport import get_tea_transport


@dataclass(frozen=True)
class TeaToolMatch:
    name: str
    label: str
    stock_code: str | None = None


_TEA_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("tea_weather", "市场天气", re.compile(r"(市场天气|天气怎么样|情绪分|周期姿态|tea\s*weather)", re.I)),
    ("tea_seed_show", "最新 SEED", re.compile(r"(seed|种子报告|种子扫描|最新\s*seed|裁决结果)", re.I)),
    ("tea_status", "今日状态", re.compile(r"(今日状态|门禁|交易计划|tea\s*status|能不能买)", re.I)),
    ("tea_followthrough", "跟涨看板", re.compile(r"(跟涨|followthrough|缺口看板)", re.I)),
    ("tea_watch", "观察池", re.compile(r"(观察池|watch\s*pool|watch池)", re.I)),
    (
        "tea_eval",
        "单票评估",
        re.compile(r"(eval|单票评估|模拟评估|只算不买|快评)", re.I),
    ),
]


def tea_enabled_for_tenant(tenant_id: str) -> bool:
    if not tea_settings.available():
        return False
    return tenant_id == tea_settings.kb_tenant


def route_tea_question(question: str) -> TeaToolMatch | None:
    text = question.strip()
    if not text:
        return None
    for name, label, pattern in _TEA_PATTERNS:
        if pattern.search(text):
            code = parse_stock_code(text) if name == "tea_eval" else None
            return TeaToolMatch(name=name, label=label, stock_code=code)
    # 纯 6 位代码 + 评估语境
    if parse_stock_code(text) and re.search(r"(评|算|看|eval)", text, re.I):
        code = parse_stock_code(text)
        return TeaToolMatch(name="tea_eval", label="单票评估", stock_code=code)
    return None


_TEA_SOFT_HINT = re.compile(
    r"(tea|交易纪律|准入|seed|种子|观察池|跟涨|门禁|trade_plan|市场周期)",
    re.I,
)


def _rag_confidence_low(sources: list) -> bool:
    if not sources:
        return True

    def confidence(source) -> float:
        relevance = getattr(source, "relevance", None)
        if relevance is not None:
            return float(relevance)
        return float(getattr(source, "score", 0.0) or 0.0)

    best = max(confidence(source) for source in sources)
    from app.config import RAG_RELEVANCE_FLOOR, SCORE_THRESHOLD

    threshold = SCORE_THRESHOLD if SCORE_THRESHOLD is not None else RAG_RELEVANCE_FLOOR
    return best < threshold


def route_tea_hybrid(question: str, rag_sources: list) -> TeaToolMatch | None:
    """B3：强匹配优先；否则在 TEA 语境词 + RAG 低置信时再路由。"""
    direct = route_tea_question(question)
    if direct:
        return direct
    from app.config import TEA_HYBRID_RAG

    if not TEA_HYBRID_RAG:
        return None
    text = question.strip()
    if not text or not _TEA_SOFT_HINT.search(text):
        return None
    if not _rag_confidence_low(rag_sources):
        return None
    # 软路由：按关键词选默认只读工具
    if re.search(r"(天气|情绪|周期)", text, re.I):
        return TeaToolMatch(name="tea_weather", label="市场天气")
    if re.search(r"(观察池|watch)", text, re.I):
        return TeaToolMatch(name="tea_watch", label="观察池")
    if re.search(r"(跟涨|followthrough|缺口)", text, re.I):
        return TeaToolMatch(name="tea_followthrough", label="跟涨看板")
    if re.search(r"(状态|门禁|计划|能不能买)", text, re.I):
        return TeaToolMatch(name="tea_status", label="今日状态")
    if re.search(r"(seed|种子|裁决|扫描)", text, re.I):
        return TeaToolMatch(name="tea_seed_show", label="最新 SEED")
    return TeaToolMatch(name="tea_status", label="今日状态")


def execute_tea_tool(match: TeaToolMatch) -> TeaResult:
    return execute_tea_tool_by_name(match.name, code=match.stock_code)


def tea_health_probe() -> dict:
    return get_tea_transport().health_probe()
