"""Demo 模式租户列表与展示名（Web 下拉切换）。"""

from __future__ import annotations

import os

from app.config import AUTH_ENABLED, DEFAULT_TENANT, KB_TENANT_HEADER, TEA_KB_TENANT

_BUILTIN_LABELS: dict[str, str] = {
    "default": "演示租户",
}


def _labels_from_env() -> dict[str, str]:
    raw = (os.getenv("DEMO_TENANT_LABELS") or "").strip()
    out: dict[str, str] = {}
    for part in raw.split(","):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        if not key:
            continue
        out[key] = value.strip() or key
    return out


def demo_tenant_ids() -> list[str]:
    """未开启鉴权时可切换的租户 ID 列表（有序、去重）。"""
    raw = (os.getenv("DEMO_TENANT_OPTIONS") or "").strip()
    if raw:
        parts = [p.strip() for p in raw.split(",") if p.strip()]
    else:
        parts = [DEFAULT_TENANT]
        if TEA_KB_TENANT and TEA_KB_TENANT not in parts:
            parts.append(TEA_KB_TENANT)

    seen: set[str] = set()
    ordered: list[str] = []
    for tid in parts:
        if tid in seen:
            continue
        seen.add(tid)
        ordered.append(tid)

    if DEFAULT_TENANT not in seen:
        ordered.insert(0, DEFAULT_TENANT)
    return ordered


def demo_tenant_display_name(tenant_id: str) -> str:
    labels = _labels_from_env()
    if tenant_id in labels:
        return labels[tenant_id]
    if tenant_id in _BUILTIN_LABELS:
        return _BUILTIN_LABELS[tenant_id]
    if tenant_id == TEA_KB_TENANT:
        return "TEA 租户"
    return tenant_id


def resolve_demo_tenant_id(
    *,
    default_tenant: str,
    header_value: str | None,
    allowed: frozenset[str],
) -> str:
    if not header_value or not header_value.strip():
        return default_tenant
    candidate = header_value.strip()
    return candidate if candidate in allowed else default_tenant


def ui_tenant_catalog() -> tuple[list[dict[str, str]], bool]:
    tenants = demo_tenant_ids()
    items = [
        {"tenantId": tid, "displayName": demo_tenant_display_name(tid)} for tid in tenants
    ]
    switch_enabled = not AUTH_ENABLED and len(tenants) > 1
    return items, switch_enabled


__all__ = [
    "KB_TENANT_HEADER",
    "demo_tenant_display_name",
    "demo_tenant_ids",
    "resolve_demo_tenant_id",
    "ui_tenant_catalog",
]
