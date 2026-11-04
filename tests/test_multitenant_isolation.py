"""F14 P0：多租户元数据与 API 隔离验收。"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.deps import TenantContext, get_tenant_context
from app.main import app
from app.models.domain import DocumentRecord
from app.store import get_document_store
import app.store.document_store as document_store_module


def _record(doc_id: str, tenant_id: str) -> DocumentRecord:
    return DocumentRecord(
        id=doc_id,
        filename=f"{doc_id}.txt",
        file_path=f"/tmp/{doc_id}.txt",
        file_size=1,
        chunk_count=1,
        status="READY",
        created_at=datetime.now(timezone.utc),
        tenant_id=tenant_id,
    )


@pytest.fixture
def isolated_document_store(tmp_path, monkeypatch):
    db_path = tmp_path / "metadata.db"
    monkeypatch.setattr("app.config.DB_PATH", db_path)
    document_store_module._store = None
    store = get_document_store()
    yield store
    document_store_module._store = None


def test_get_me_reflects_tenant_context() -> None:
    from fastapi.testclient import TestClient

    def tenant_ctx() -> TenantContext:
        return TenantContext(tenant_id="acme", user_id="alice", roles=["editor"])

    app.dependency_overrides[get_tenant_context] = tenant_ctx
    try:
        client = TestClient(app)
        res = client.get("/api/me")
        assert res.status_code == 200
        body = res.json()
        assert body["tenantId"] == "acme"
        assert body["userId"] == "alice"
        assert body["roles"] == ["editor"]
        assert body["displayName"] == "alice"
    finally:
        app.dependency_overrides.pop(get_tenant_context, None)


def test_auth_config_public() -> None:
    from fastapi.testclient import TestClient

    client = TestClient(app)
    res = client.get("/api/auth/config")
    assert res.status_code == 200
    assert "authEnabled" in res.json()


def test_document_store_list_by_tenant(isolated_document_store) -> None:
    store = isolated_document_store
    store.add(_record("doc-a", "tenant-a"))
    store.add(_record("doc-b", "tenant-b"))

    ids_a = {doc.id for doc in store.list_by_tenant("tenant-a")}
    ids_b = {doc.id for doc in store.list_by_tenant("tenant-b")}

    assert ids_a == {"doc-a"}
    assert ids_b == {"doc-b"}


def test_document_store_get_scoped_by_tenant(isolated_document_store) -> None:
    store = isolated_document_store
    store.add(_record("shared-id", "tenant-a"))

    assert store.get("shared-id", "tenant-a") is not None
    assert store.get("shared-id", "tenant-b") is None


def test_api_list_documents_only_current_tenant(client, isolated_document_store) -> None:
    store = isolated_document_store
    store.add(_record("a1", "tenant-a"))
    store.add(_record("b1", "tenant-b"))

    def tenant_a() -> TenantContext:
        return TenantContext(tenant_id="tenant-a", user_id="u-a", roles=["viewer"])

    app.dependency_overrides[get_tenant_context] = tenant_a
    try:
        res = client.get("/api/documents")
        assert res.status_code == 200
        ids = {item["id"] for item in res.json()}
        assert ids == {"a1"}
    finally:
        app.dependency_overrides.pop(get_tenant_context, None)


def test_api_delete_other_tenant_document_returns_404(
    client, isolated_document_store, stub_rag_engine
) -> None:
    from app.services import rag_engine as rag_engine_module

    store = isolated_document_store
    store.add(_record("a1", "tenant-a"))

    engine = rag_engine_module._rag_engine

    def delete_scoped(doc_id: str, tenant_id: str) -> bool:
        return store.get(doc_id, tenant_id) is not None

    engine.delete_document.side_effect = delete_scoped

    def tenant_b() -> TenantContext:
        return TenantContext(tenant_id="tenant-b", user_id="u-b", roles=["editor"])

    app.dependency_overrides[get_tenant_context] = tenant_b
    try:
        res = client.delete("/api/documents/a1")
        assert res.status_code == 404
        assert store.get("a1", "tenant-a") is not None
    finally:
        app.dependency_overrides.pop(get_tenant_context, None)


def test_api_retrieve_sources_passes_tenant(
    client, stub_rag_engine
) -> None:
    from app.services import rag_engine as rag_engine_module

    engine = rag_engine_module._rag_engine

    def tenant_b() -> TenantContext:
        return TenantContext(tenant_id="tenant-b", user_id="u-b", roles=["viewer"])

    app.dependency_overrides[get_tenant_context] = tenant_b
    try:
        res = client.get("/api/chat/sources", params={"question": "退款"})
        assert res.status_code == 200
        engine.retrieve_sources.assert_called_with("退款", "tenant-b")
    finally:
        app.dependency_overrides.pop(get_tenant_context, None)
