from __future__ import annotations

from types import SimpleNamespace

from app.services.chat_capabilities import (
    get_capability,
    invoke_capability,
    list_capabilities,
    match_capabilities_by_trigger,
)


def test_list_capabilities_includes_kb_and_ui():
    items = list_capabilities(tenant_id="default", roles=["admin"])
    ids = {i["id"] for i in items}
    assert "kb_ask" in ids
    assert "ui_sources" in ids
    assert "ui_help" in ids
    assert "ui_eval_dashboard" in ids


def test_tea_capabilities_unavailable_wrong_tenant(monkeypatch):
    monkeypatch.setattr("app.services.chat_capabilities.TEA_ENABLED", True)
    monkeypatch.setattr(
        "app.services.chat_capabilities.tea_settings",
        SimpleNamespace(home=__import__("pathlib").Path(".")),
    )
    monkeypatch.setattr(
        "app.services.chat_capabilities.tea_enabled_for_tenant",
        lambda tenant_id: tenant_id == "tea",
    )
    items = list_capabilities(tenant_id="other-corp", roles=["admin"])
    tea = next(i for i in items if i["id"] == "tea_weather")
    assert tea["available"] is False
    assert tea["unavailableReason"]


def test_invoke_kb_ask_returns_chat_question():
    payload = invoke_capability(
        "kb_ask", tenant_id="default", roles=["viewer"], query="年假制度"
    )
    assert payload["ok"] is True
    assert payload["invokeMode"] == "chat"
    assert "年假" in (payload.get("chatQuestion") or "")


def test_invoke_unknown():
    payload = invoke_capability("no_such", tenant_id="default", roles=["admin"])
    assert payload["ok"] is False


def test_match_slash_weather_prefix(monkeypatch, tmp_path):
    monkeypatch.setattr("app.services.chat_capabilities.TEA_ENABLED", True)
    monkeypatch.setattr(
        "app.services.chat_capabilities.tea_settings",
        SimpleNamespace(home=tmp_path),
    )
    monkeypatch.setattr(
        "app.services.chat_capabilities.tea_enabled_for_tenant",
        lambda tenant_id: True,
    )
    matched = match_capabilities_by_trigger(
        "wea", tenant_id="tea", roles=["admin"], prefix="/"
    )
    assert any(m["id"] == "tea_weather" for m in matched)


def test_get_capability():
    assert get_capability("ui_new_chat") is not None
    assert get_capability("missing") is None
