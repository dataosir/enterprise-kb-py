"""首轮检索无结果时，用压缩后的关键词 Query 再检索一次。"""

from __future__ import annotations

import re

_MAX_QUERY_CHARS = 120

_POLITE_PREFIX = re.compile(
    r"^(?:请问|麻烦(?:你|您)?|请帮我(?:查一下|查询|看看|看一下)?|帮我(?:查一下|查询|查查|看看|看一下)?|"
    r"帮忙(?:查一下|查询|看看|看一下)?|我想知道|我想了解|想了解|想知道|"
    r"查一下|查询一下|查询|查查|告诉我|介绍一下|解释一下|能不能|能否)\s*[，,、:：]?\s*"
)
_ZH_QUESTION_PREFIX = re.compile(
    r"^(?:什么是|啥是|有什么|如何|怎么|怎样|为什么|为何|哪些|哪个|多少|是否|有没有)\s*"
)
_ZH_QUESTION_SUFFIX = re.compile(
    r"(?:是什么|有哪些|是多少|有什么|怎么样|怎么办|怎么处理|吗|呢|吧|呀|啊)\s*[？?。.!！]*$"
)
_EN_QUESTION_PREFIX = re.compile(
    r"^(?:please\s+|can you\s+|could you\s+|would you\s+|tell me\s+|show me\s+|"
    r"explain\s+|what(?:'s| is| are)\s+|how (?:do|to|can)\s+|"
    r"why\s+|when\s+|where\s+|who\s+|which\s+)+",
    re.IGNORECASE,
)
_PUNCTUATION = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)
_SPACES = re.compile(r"\s+")
_MEANINGFUL_CHARS = re.compile(r"[\W_]+", re.UNICODE)

_EN_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "by", "can", "could",
    "did", "do", "does", "for", "from", "had", "has", "have", "how", "i",
    "in", "is", "it", "me", "my", "of", "on", "or", "our", "please", "should",
    "that", "the", "their", "this", "to", "was", "we", "were", "what", "when",
    "where", "which", "who", "why", "would", "you", "your",
}
_ZH_FILLERS = {
    "请问", "一下", "一些", "怎么", "如何", "怎样", "为什么", "为何", "什么",
    "哪些", "哪个", "多少", "是否", "有没有",
}


def build_fallback_query(question: str) -> str:
    """去掉礼貌语、疑问词和标点；无有效压缩时返回空串。"""
    original = (question or "").strip()
    if not original:
        return ""

    text = _POLITE_PREFIX.sub("", original)
    text = _EN_QUESTION_PREFIX.sub("", text)
    text = _ZH_QUESTION_PREFIX.sub("", text)
    text = _ZH_QUESTION_SUFFIX.sub("", text)
    text = _PUNCTUATION.sub(" ", text)

    tokens = []
    for token in text.split():
        lowered = token.lower()
        if token.isascii() and lowered in _EN_STOPWORDS:
            continue
        if token in _ZH_FILLERS:
            continue
        tokens.append(token)

    fallback = _SPACES.sub(" ", " ".join(tokens)).strip()
    fallback = fallback[:_MAX_QUERY_CHARS].strip()
    if not fallback or _query_key(fallback) == _query_key(original):
        return ""
    return fallback


def _query_key(value: str) -> str:
    return _MEANINGFUL_CHARS.sub("", value).lower()
