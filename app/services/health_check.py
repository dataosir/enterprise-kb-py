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


def build_health_response() -> HealthResponse:
    store = get_document_store()
    settings = get_rag_settings_store().get()
    if not is_rag_engine_ready():
        stack = "FastAPI + LangChain"
        if ES_URL:
            stack += " + Elasticsearch (configured)"
        return HealthResponse(
            status="UP",
            stack=f"{stack} (RAG warming up)",
            documents=store.count(),
            ready_documents=store.count_ready(),
            es_enabled=bool(ES_URL),
            es_status="unknown" if ES_URL else "disabled",
            retrieval_mode=settings.retrieval_mode,
            redis_status=redis_status(),
            conversation_store=conversation_store_type(),
            async_ingest_enabled=ASYNC_INGEST and redis_status() == "connected",
            vector_store="unknown",
            vector_status="warming_up",
            vector_chunk_count=0,
            pg_status=pg_status(),
            storage_backend="unknown",
            storage_status="warming_up",
            s3_status=s3_status(),
        )

    engine = get_rag_engine()
    es_store = engine.es_store
    stack = "FastAPI + LangChain"
    if engine.vectorstore.backend == "pgvector":
        stack += " + pgvector"
    else:
        stack += " + Chroma"
    if redis_status() == "connected":
        stack += " + Redis"
    if es_store.enabled:
        stack += " + Elasticsearch"
    if engine.object_storage.backend == "s3":
        stack += " + MinIO"
    return HealthResponse(
        status="UP",
        stack=stack,
        documents=store.count(),
        ready_documents=store.count_ready(),
        es_enabled=es_store.enabled,
        es_status=es_store.status(),
        retrieval_mode=settings.retrieval_mode,
        redis_status=redis_status(),
        conversation_store=conversation_store_type(),
        async_ingest_enabled=ASYNC_INGEST and redis_status() == "connected",
        vector_store=engine.vectorstore.backend,
        vector_status=engine.vectorstore.status(),
        vector_chunk_count=engine.vector_count(),
        pg_status=pg_status(),
        storage_backend=engine.object_storage.backend,
        storage_status=engine.object_storage.status(),
        s3_status=s3_status(),
    )
