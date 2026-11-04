"""FastAPI 依赖：从 AuthMiddleware 注入的 request.state 读取租户上下文。"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from app.config import DEFAULT_TENANT


@dataclass(frozen=True)
class TenantContext:
    tenant_id: str
    user_id: str
    roles: list[str]


def get_tenant_context(request: Request) -> TenantContext:
    return TenantContext(
        tenant_id=str(getattr(request.state, "tenant_id", DEFAULT_TENANT)),
        user_id=str(getattr(request.state, "user_id", "anonymous")),
        roles=list(getattr(request.state, "roles", ["admin"])),
    )


def require_roles(tenant: TenantContext, allowed: set[str]) -> None:
    from fastapi import HTTPException

    if not any(role in allowed for role in tenant.roles):
        raise HTTPException(status_code=403, detail="权限不足")
