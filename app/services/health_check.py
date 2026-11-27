"""健康检查快照，供 HTTP /api/health 与 MCP kb_health 共用。"""

from __future__ import annotations

from app.config import ASYNC_INGEST, ES_URL
from app.models import HealthResponse
from app.services.rag_engine import get_rag_engine, is_rag_engine_ready
from app.store import get_document_store
from app.store.conversation_store import conversation_store_type
from app.store.rag_settings import get_rag_settings_store
from app.store.object_storage.factory import s3_status
from app.store.pg_client import pg_status
from app.store.redis_client import redis_status


def _document_stats(store, tenant_id: str | None) -> tuple[int, int, int, int]:
    counts = store.status_counts(tenant_id)
    ready = counts.get("READY", 0)
    failed = counts.get("FAILED", 0)
    processing = counts.get("PROCESSING", 0) + counts.get("PENDING", 0)
    total = sum(counts.values())
    return total, ready, failed, processing


def _degrade_reasons(
    *,
    es_status: str,
    vector_status: str,
    storage_status: str,
    pg: str,
    redis: str,
) -> list[str]:
    reasons: list[str] = []
    if es_status == "unavailable":
        reasons.append("elasticsearch")
    if vector_status == "fallback":
        reasons.append("vector_store")
    if storage_status == "fallback":
        reasons.append("object_storage")
    if pg == "unavailable":
        reasons.append("postgres")
    if redis == "unavailable":
        reasons.append("redis")
    return reasons


def build_health_response(tenant_id: str | None = None) -> HealthResponse:
    store = get_document_store()
    settings = get_rag_settings_store().get()
    doc_total, doc_ready, doc_failed, doc_processing = _document_stats(store, tenant_id)
    redis = redis_status()
    conversation_store = conversation_store_type()
    pg = pg_status()
    s3 = s3_status()

    if not is_rag_engine_ready():
        stack = "FastAPI + LangChain"
        if ES_URL:
            stack += " + Elasticsearch (configured)"
        es_status = "unknown" if ES_URL else "disabled"
        reasons = _degrade_reasons(
            es_status=es_status,
            vector_status="warming_up",
            storage_status="warming_up",
            pg=pg,
            redis=redis,
        )
        return HealthResponse(
            status="UP",
            stack=f"{stack} (RAG warming up)",
            degraded=bool(reasons),
            degrade_reasons=reasons,
            tenant_id=tenant_id,
            documents=doc_total,
            ready_documents=doc_ready,
            failed_documents=doc_failed,
            processing_documents=doc_processing,
            es_enabled=bool(ES_URL),
            es_status=es_status,
            retrieval_mode=settings.retrieval_mode,
            redis_status=redis,
            conversation_store=conversation_store,
            async_ingest_enabled=ASYNC_INGEST and redis == "connected",
            vector_store="unknown",
            vector_status="warming_up",
            vector_chunk_count=0,
            pg_status=pg,
            storage_backend="unknown",
            storage_status="warming_up",
            s3_status=s3,
        )

    engine = get_rag_engine()
    es_store = engine.es_store
    es_status = es_store.status()
    vector_status = engine.vectorstore.status()
    storage_status = engine.object_storage.status()
    reasons = _degrade_reasons(
        es_status=es_status,
        vector_status=vector_status,
        storage_status=storage_status,
        pg=pg,
        redis=redis,
    )

    stack = "FastAPI + LangChain"
    if engine.vectorstore.backend == "pgvector":
        stack += " + pgvector"
    else:
        stack += " + Chroma"
    if redis == "connected":
        stack += " + Redis"
    if es_store.enabled:
        stack += " + Elasticsearch"
    if engine.object_storage.backend == "s3":
        stack += " + MinIO"
    return HealthResponse(
        status="UP",
        stack=stack,
        degraded=bool(reasons),
        degrade_reasons=reasons,
        tenant_id=tenant_id,
        documents=doc_total,
        ready_documents=doc_ready,
        failed_documents=doc_failed,
        processing_documents=doc_processing,
        es_enabled=es_store.enabled,
        es_status=es_status,
        retrieval_mode=settings.retrieval_mode,
        redis_status=redis,
        conversation_store=conversation_store,
        async_ingest_enabled=ASYNC_INGEST and redis == "connected",
        vector_store=engine.vectorstore.backend,
        vector_status=vector_status,
        vector_chunk_count=engine.vector_count(),
        pg_status=pg,
        storage_backend=engine.object_storage.backend,
        storage_status=storage_status,
        s3_status=s3,
    )
