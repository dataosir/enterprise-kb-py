"""两段式 Query 回退：首轮无结果时压缩为关键词 Query 再检索。"""

from __future__ import annotations

from app.services.retrieval.query_fallback import build_fallback_query


def test_chinese_question_is_compressed_to_keywords() -> None:
    assert build_fallback_query("请问公司2026年的考勤制度是什么？") == "公司2026年的考勤制度"
    assert build_fallback_query("如何办理差旅费报销？") == "办理差旅费报销"
    assert build_fallback_query("帮我查一下 VPN 账号怎么申请") == "VPN 账号怎么申请"
    assert build_fallback_query("有什么考勤制度") == "考勤制度"
    assert build_fallback_query("考勤制度有什么？") == "考勤制度"


def test_english_question_removes_polite_and_stopwords() -> None:
    assert (
        build_fallback_query("What is the reimbursement policy for business trips?")
        == "reimbursement policy business trips"
    )


def test_query_without_meaningful_compression_is_skipped() -> None:
    assert build_fallback_query("") == ""
    assert build_fallback_query("考勤制度") == ""
    assert build_fallback_query("考勤制度？") == ""
    assert build_fallback_query("请问一下") == ""
    assert build_fallback_query("？？？") == ""


def test_fallback_query_is_length_limited() -> None:
    query = ("expense report " * 30).strip()
    fallback = build_fallback_query(query)
    assert 0 < len(fallback) <= 120
