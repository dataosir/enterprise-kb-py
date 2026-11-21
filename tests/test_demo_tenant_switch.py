"""Demo 模式 Web 租户下拉（X-KB-Tenant）。"""

from __future__ import annotations

from app.config import KB_TENANT_HEADER
from app.tenant_options import resolve_demo_tenant_id


def test_resolve_demo_tenant_id_accepts_allowlist() -> None:
    allowed = frozenset({"default", "tea"})
    assert (
        resolve_demo_tenant_id(
            default_tenant="default", header_value="tea", allowed=allowed
        )
        == "tea"
    )
    assert (
        resolve_demo_tenant_id(
            default_tenant="default", header_value="evil", allowed=allowed
        )
        == "default"
    )
    assert (
        resolve_demo_tenant_id(
            default_tenant="default", header_value=None, allowed=allowed
        )
        == "default"
    )


def test_api_me_honors_demo_tenant_header(client) -> None:
    res = client.get("/api/me", headers={KB_TENANT_HEADER: "tea"})
    assert res.status_code == 200
    body = res.json()
    assert body["tenantId"] == "tea"
    assert body["tenantDisplayName"] == "TEA 租户"
    assert body["tenantSwitchEnabled"] is True
    assert any(t["tenantId"] == "tea" for t in body["availableTenants"])


def test_ui_config_lists_demo_tenants(client) -> None:
    res = client.get("/api/ui/config")
    assert res.status_code == 200
    body = res.json()
    assert body["tenantSwitchEnabled"] is True
    ids = [t["tenantId"] for t in body["availableTenants"]]
    assert "default" in ids
    assert "tea" in ids
