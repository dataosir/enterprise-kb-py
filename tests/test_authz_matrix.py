"""授权矩阵：viewer 只读、editor 可写文档、admin 可改全局配置。"""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.deps import TenantContext, get_tenant_context
from app.main import app
from app.middleware import auth as auth_module
from app.services import rag_engine as rag_engine_module


def _as(roles: list[str], tenant_id: str = "tenant-a") -> TenantContext:
    return TenantContext(tenant_id=tenant_id, user_id="user-1", roles=roles)


@pytest.fixture
def as_role() -> Generator[None, None, None]:
    yield
    app.dependency_overrides.pop(get_tenant_context, None)


def _use(client: TestClient, roles: list[str], tenant_id: str = "tenant-a") -> None:
    app.dependency_overrides[get_tenant_context] = lambda: _as(roles, tenant_id)


def test_viewer_is_read_only(client: TestClient, as_role: None) -> None:
    _use(client, ["viewer"])

    assert client.get("/api/documents").status_code == 200
    assert client.get("/api/me").status_code == 200

    assert client.post(
        "/api/documents/upload",
        files={"file": ("a.txt", b"hello", "text/plain")},
    ).status_code == 403
    assert client.delete("/api/documents/doc-1").status_code == 403
    assert client.put("/api/settings/rag", json={}).status_code == 403
    assert client.post("/api/settings/rag/reindex").status_code == 403
    assert client.post("/api/settings/rag/sync-es").status_code == 403
    assert client.get("/api/eval/dashboard").status_code == 403
    assert client.get("/api/middleware/map").status_code == 403
    assert client.get("/metrics").status_code == 403
    assert client.post("/api/integrations/tea/eval", json={"code": "600519"}).status_code == 403
    assert client.get("/api/integrations/tea/health").status_code == 403


def test_editor_can_write_documents_but_not_global_config(
    client: TestClient, as_role: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(client, ["editor"])

    storage = MagicMock()
    storage.put_upload.return_value = "storage-ref"
    monkeypatch.setattr(main_module, "get_object_storage", lambda: storage)
    rag_engine_module._rag_engine.ingest_file.return_value = 3

    upload = client.post(
        "/api/documents/upload",
        files={"file": ("a.txt", b"hello", "text/plain")},
    )
    assert upload.status_code == 200
    assert upload.json()["chunkCount"] == 3
    rag_engine_module._rag_engine.ingest_file.assert_called_once()

    rag_engine_module._rag_engine.delete_document.return_value = True
    assert client.delete("/api/documents/doc-1").status_code == 200

    assert client.get("/api/documents/import-roots").status_code == 200
    assert client.put("/api/settings/rag", json={}).status_code == 403
    assert client.get("/metrics").status_code == 403


def test_admin_can_change_global_config(client: TestClient, as_role: None) -> None:
    _use(client, ["admin"])

    assert client.put("/api/settings/rag", json={"top_k": 6}).status_code == 200
    assert client.get("/metrics").status_code == 200


def test_job_lookup_is_tenant_scoped(
    client: TestClient, as_role: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = {
        "job_id": "j1",
        "doc_id": "d1",
        "filename": "a.txt",
        "tenant_id": "tenant-b",
        "status": "READY",
        "chunk_count": 1,
        "message": "done",
        "error": None,
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }
    store = MagicMock()
    store.get.return_value = job
    store.to_api_dict.side_effect = lambda data: {
        "jobId": data["job_id"],
        "docId": data["doc_id"],
        "filename": data["filename"],
        "status": data["status"],
        "chunkCount": data["chunk_count"],
        "message": data["message"],
        "error": data["error"],
        "createdAt": data["created_at"],
        "updatedAt": data["updated_at"],
    }
    monkeypatch.setattr(main_module, "redis_status", lambda: "connected")
    monkeypatch.setattr(main_module, "get_job_store", lambda: store)

    _use(client, ["viewer"], tenant_id="tenant-a")
    assert client.get("/api/jobs/j1").status_code == 404

    _use(client, ["viewer"], tenant_id="tenant-b")
    assert client.get("/api/jobs/j1").status_code == 200


def test_middleware_protects_metrics_and_dashboards(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth_module, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_module, "JWT_SECRET", "authz-matrix-secret")

    assert client.get("/metrics").status_code == 401
    assert client.get("/api/eval/dashboard").status_code == 401
    assert client.get("/api/middleware/map").status_code == 401

    viewer = auth_module.create_access_token("u1", "tenant-a", roles=["viewer"])
    headers = {"Authorization": f"Bearer {viewer}"}
    assert client.get("/metrics", headers=headers).status_code == 403
    assert client.get("/api/eval/dashboard", headers=headers).status_code == 403

    admin = auth_module.create_access_token("u2", "tenant-a", roles=["admin"])
    admin_headers = {"Authorization": f"Bearer {admin}"}
    assert client.get("/metrics", headers=admin_headers).status_code == 200
