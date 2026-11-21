"""健康检查文档统计：按租户与状态分解。"""

from __future__ import annotations

from unittest.mock import patch

from app.config import KB_TENANT_HEADER
from app.models import HealthResponse
from app.services.health_check import build_health_response


def test_build_health_response_tenant_scoped_counts() -> None:
    fake_store = type(
        "S",
        (),
        {
            "status_counts": lambda self, tenant_id=None: {
                "READY": 13,
                "FAILED": 331,
            }
            if tenant_id == "default"
            else {"READY": 2}
        },
    )()
    with patch("app.services.health_check.get_document_store", return_value=fake_store):
        with patch("app.services.health_check.is_rag_engine_ready", return_value=False):
            with patch("app.services.health_check.get_rag_settings_store") as mock_settings:
                mock_settings.return_value.get.return_value.retrieval_mode = "vector"
                resp = build_health_response(tenant_id="default")
    assert isinstance(resp, HealthResponse)
    assert resp.documents == 344
    assert resp.ready_documents == 13
    assert resp.failed_documents == 331
    assert resp.processing_documents == 0
    assert resp.tenant_id == "default"


def test_health_api_uses_demo_tenant_header(client) -> None:
    res = client.get("/api/health", headers={KB_TENANT_HEADER: "tea"})
    assert res.status_code == 200
    data = res.json()
    assert data.get("tenantId") == "tea"
