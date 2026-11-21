import asyncio
import contextlib
import logging
import mimetypes
import re
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from app.config import AUTH_ENABLED, ASYNC_INGEST, ASYNC_INGEST_THRESHOLD_MB, BASE_DIR, DEFAULT_TENANT, MAX_UPLOAD_SIZE_MB, TEA_ENABLED, TEA_KB_TENANT
from app.models import (
    ChatRequest,
    ChatResponse,
    ChatCapabilityItem,
    ChatCapabilitiesResponse,
    ChatInvokeRequest,
    ChatInvokeResponse,
    CitationClickRequest,
    CitationClickResponse,
    ConversationResponse,
    EsSyncResult,
    FeedbackRequest,
    FeedbackResponse,
    HealthResponse,
    ImportFolderRequest,
    ImportFolderResponse,
    ImportBrowseResponse,
    AddImportRootRequest,
    ImportRootsResponse,
    IngestResult,
    JobStatusResponse,
    MeResponse,
    RagSettingsUpdate,
    ReindexResult,
    TeaEvalRequest,
    TeaToolResponse,
    RetrievedChunk,
    UiConfigResponse,
)
from app.models.domain import DocumentRecord
from app.services import get_rag_engine
from app.services.rag_engine import warmup_rag_engine
from app.services.eval_dashboard import build_eval_dashboard
from app.services.health_check import build_health_response
from app.services.middleware_map import build_middleware_map
from app.observability.metrics import METRICS, record_citation_click, record_feedback
from app.middleware.auth import AuthMiddleware
from app.deps import ADMIN_ROLES, EDITOR_ROLES, TenantContext, get_tenant_context, require_roles
from app.services.arq_pool import close_arq_pool, enqueue_ingest_job
from app.services.chat_orchestrator import get_chat_orchestrator
from app.services.chat_capabilities import invoke_capability, list_capabilities
from app.services.document_import import ingest_markdown_folder, ingest_tea_reports
from app.integrations.tea.router import tea_health_probe
from app.integrations.tea.tools import tea_tool_result_payload
from app.store import get_document_store
from app.store.feedback_store import append_feedback
from app.store.audit_log import append_audit
from app.store.object_storage import get_object_storage
from app.store.object_storage.factory import s3_status
from app.store.pg_client import pg_status
from app.store.conversation_store import conversation_store_type, get_conversation_store
from app.store.job_store import get_job_store
from app.store.redis_client import redis_status

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    import os

    if os.getenv("KB_SKIP_RAG_WARMUP", "").lower() in {"1", "true", "yes"}:
        yield
        await close_arq_pool()
        return

    warmup_task = asyncio.create_task(asyncio.to_thread(warmup_rag_engine))
    yield
    warmup_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await warmup_task
    await close_arq_pool()


app = FastAPI(
    title="Enterprise KB (Python)",
    description="本地企业知识库 RAG Demo — FastAPI + LangChain + Chroma",
    lifespan=lifespan,
)
app.add_middleware(AuthMiddleware)


def _audit_from_request(request: Request, action: str, resource: str, detail: dict | None = None) -> None:
    append_audit(
        action,
        user_id=getattr(request.state, "user_id", "anonymous"),
        tenant_id=getattr(request.state, "tenant_id", "default"),
        resource=resource,
        detail=detail,
    )


def _display_name_for_user(user_id: str) -> str:
    if user_id == "anonymous":
        return "匿名用户"
    return user_id


@app.get("/api/auth/config")
def auth_config() -> dict[str, bool]:
    return {"authEnabled": AUTH_ENABLED}


def _tenant_ui_catalog() -> tuple[list[dict[str, str]], bool]:
    from app.tenant_options import ui_tenant_catalog

    return ui_tenant_catalog()


@app.get("/api/ui/config", response_model=UiConfigResponse)
def ui_config() -> UiConfigResponse:
    catalog, switch_enabled = _tenant_ui_catalog()
    return UiConfigResponse(
        teaEnabled=TEA_ENABLED,
        teaKbTenant=TEA_KB_TENANT,
        showAdvancedSettings=False,
        tenantSwitchEnabled=switch_enabled,
        availableTenants=catalog,
    )


@app.get("/api/integrations/tea/health")
def tea_integration_health(
    tenant: TenantContext = Depends(get_tenant_context),
) -> dict:
    require_roles(tenant, EDITOR_ROLES)
    return tea_health_probe()


@app.post("/api/integrations/tea/ingest", response_model=ImportFolderResponse)
def tea_reports_ingest(
    request: Request,
    tenant: TenantContext = Depends(get_tenant_context),
    include_docs: bool = False,
) -> ImportFolderResponse:
    require_roles(tenant, EDITOR_ROLES)
    if TEA_ENABLED and tenant.tenant_id != TEA_KB_TENANT:
        raise HTTPException(status_code=403, detail=f"TEA 入库仅允许租户 {TEA_KB_TENANT}")
    try:
        summary = ingest_tea_reports(
            tenant_id=tenant.tenant_id if TEA_ENABLED else None,
            include_docs=include_docs,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _audit_from_request(
        request,
        "tea.ingest",
        "reports",
        {"imported": summary.imported, "includeDocs": include_docs},
    )
    return _import_summary_to_response(summary)


@app.post("/api/integrations/tea/eval", response_model=TeaToolResponse)
def tea_eval_endpoint(
    req: TeaEvalRequest,
    request: Request,
    tenant: TenantContext = Depends(get_tenant_context),
) -> TeaToolResponse:
    require_roles(tenant, ADMIN_ROLES)
    if not TEA_ENABLED:
        raise HTTPException(status_code=400, detail="TEA 未启用")
    if tenant.tenant_id != TEA_KB_TENANT:
        raise HTTPException(status_code=403, detail=f"TEA 仅允许租户 {TEA_KB_TENANT}")
    if not req.confirm:
        raise HTTPException(status_code=400, detail="须设置 confirm=true 才执行模拟评估")
    payload = tea_tool_result_payload("tea_eval", code=req.code)
    _audit_from_request(
        request,
        "tea_tool",
        req.code,
        {"tool": "tea_eval", "ok": payload["ok"], "exitCode": payload["exitCode"]},
    )
    return TeaToolResponse(**payload)


@app.get("/api/me", response_model=MeResponse)
def get_me(tenant: TenantContext = Depends(get_tenant_context)) -> MeResponse:
    from app.tenant_options import demo_tenant_display_name

    catalog, switch_enabled = _tenant_ui_catalog()
    return MeResponse(
        authEnabled=AUTH_ENABLED,
        tenantId=tenant.tenant_id,
        tenantDisplayName=demo_tenant_display_name(tenant.tenant_id),
        userId=tenant.user_id,
        displayName=_display_name_for_user(tenant.user_id),
        roles=tenant.roles,
        tenantSwitchEnabled=switch_enabled,
        availableTenants=catalog,
    )


@app.get("/api/settings/rag")
def get_rag_settings() -> dict:
    return get_rag_engine().get_settings()


@app.put("/api/settings/rag")
def update_rag_settings(
    req: RagSettingsUpdate,
    request: Request,
    tenant: TenantContext = Depends(get_tenant_context),
) -> dict:
    require_roles(tenant, ADMIN_ROLES)
    payload = req.model_dump(exclude_unset=True)
    if not payload:
        raise HTTPException(status_code=400, detail="至少提供一个参数")

    try:
        result = get_rag_engine().update_settings(
            top_k=req.top_k,
            chunk_size=req.chunk_size,
            chunk_overlap=req.chunk_overlap,
            score_threshold=req.score_threshold if "score_threshold" in payload else ...,
            fetch_k=req.fetch_k,
            use_mmr=req.use_mmr,
            mmr_lambda=req.mmr_lambda,
            use_rerank=req.use_rerank,
            temperature=req.temperature,
            history_turns=req.history_turns,
            max_context_chars=req.max_context_chars,
            system_prompt=req.system_prompt,
            snippet_length=req.snippet_length,
            retrieval_mode=req.retrieval_mode,
            hybrid_alpha=req.hybrid_alpha,
            rrf_k=req.rrf_k,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _audit_from_request(request, "settings.update", "rag", {"fields": list(payload.keys())})
    return result


@app.post("/api/settings/rag/reindex", response_model=ReindexResult)
def reindex_documents(
    tenant: TenantContext = Depends(get_tenant_context),
) -> ReindexResult:
    require_roles(tenant, ADMIN_ROLES)
    result = get_rag_engine().reindex_all()
    return ReindexResult(**result)


@app.post("/api/settings/rag/sync-es", response_model=EsSyncResult)
def sync_es_index(
    tenant: TenantContext = Depends(get_tenant_context),
) -> EsSyncResult:
    require_roles(tenant, ADMIN_ROLES)
    try:
        result = get_rag_engine().sync_es_index()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return EsSyncResult(**result)


@app.get("/api/health", response_model=HealthResponse)
def health(tenant: TenantContext = Depends(get_tenant_context)) -> HealthResponse:
    return build_health_response(tenant_id=tenant.tenant_id)


@app.get("/metrics")
def metrics(
    tenant: TenantContext = Depends(get_tenant_context),
) -> PlainTextResponse:
    require_roles(tenant, ADMIN_ROLES)
    return PlainTextResponse(METRICS.render(), media_type="text/plain; version=0.0.4; charset=utf-8")


@app.get("/api/eval/dashboard")
def eval_dashboard(
    tenant: TenantContext = Depends(get_tenant_context),
) -> dict:
    require_roles(tenant, ADMIN_ROLES)
    return build_eval_dashboard()


@app.get("/api/middleware/map")
def middleware_map(
    tenant: TenantContext = Depends(get_tenant_context),
) -> dict:
    require_roles(tenant, ADMIN_ROLES)
    engine = get_rag_engine()
    health_data = build_health_response().model_dump(by_alias=True)
    health_data["rag_settings"] = engine.settings_store.get().to_api_dict()
    return build_middleware_map(health_data)


@app.post("/api/feedback", response_model=FeedbackResponse)
def submit_feedback(req: FeedbackRequest) -> FeedbackResponse:
    record = append_feedback(
        rating=req.rating,
        question=req.question,
        answer=req.answer,
        conversation_id=req.conversation_id,
        comment=req.comment,
        expected_filename=req.expected_filename,
    )
    record_feedback(req.rating)
    return FeedbackResponse(id=record["id"], message="反馈已记录")


@app.post("/api/metrics/citation", response_model=CitationClickResponse)
def record_citation(req: CitationClickRequest) -> CitationClickResponse:
    record_citation_click(req.filename)
    return CitationClickResponse()


@app.get("/api/documents")
def list_documents(tenant: TenantContext = Depends(get_tenant_context)) -> list[dict]:
    return [
        doc.to_api_dict() for doc in get_document_store().list_by_tenant(tenant.tenant_id)
    ]


@app.delete("/api/documents/{doc_id}")
def delete_document(
    doc_id: str,
    request: Request,
    tenant: TenantContext = Depends(get_tenant_context),
) -> dict[str, str]:
    require_roles(tenant, EDITOR_ROLES)
    if not get_rag_engine().delete_document(doc_id, tenant.tenant_id):
        raise HTTPException(status_code=404, detail="Document not found")
    _audit_from_request(request, "document.delete", doc_id)
    return {"message": "文档已删除"}


_ASSET_NAME_RE = re.compile(
    r"^(?P<asset_id>[A-Za-z0-9_-]{1,64})(?P<suffix>\.[A-Za-z0-9]{1,8})?$"
)
_UNSAFE_INLINE_TYPES = {
    "image/svg+xml",
    "text/html",
    "application/xhtml+xml",
    "text/xml",
    "application/xml",
}


def _asset_media_type(filename: str) -> str:
    guessed = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    return "application/octet-stream" if guessed in _UNSAFE_INLINE_TYPES else guessed


@app.get("/api/documents/{doc_id}/assets/{asset_name}")
def get_document_asset(
    doc_id: str,
    asset_name: str,
    tenant: TenantContext = Depends(get_tenant_context),
) -> Response:
    record = get_document_store().get(doc_id, tenant.tenant_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Document not found")

    storage = get_object_storage()
    if asset_name == "original":
        try:
            data = storage.read_bytes(record.file_path)
        except Exception as exc:  # noqa: BLE001 — 统一为 404，避免泄露存储细节
            logger.warning("读取原始文档失败 %s: %s", doc_id, exc)
            raise HTTPException(status_code=404, detail="Asset not found") from exc
        media_type = _asset_media_type(record.filename)
    else:
        match = _ASSET_NAME_RE.fullmatch(asset_name)
        if not match or not match.group("suffix"):
            raise HTTPException(status_code=404, detail="Asset not found")
        asset_id = match.group("asset_id")
        suffix = match.group("suffix")
        try:
            data = storage.get_asset_bytes(
                tenant.tenant_id, doc_id, asset_id, suffix
            )
        except (FileNotFoundError, ValueError):
            raise HTTPException(status_code=404, detail="Asset not found") from None
        media_type = _asset_media_type(f"asset{suffix}")

    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.post("/api/chat", response_model=ChatResponse)
def chat(
    req: ChatRequest,
    request: Request,
    tenant: TenantContext = Depends(get_tenant_context),
) -> ChatResponse:
    conversation_id = req.conversation_id or str(uuid4())
    answer, sources, tool_name = get_chat_orchestrator().chat(
        req.question, conversation_id, tenant.tenant_id, tenant.roles
    )
    if tool_name:
        _audit_from_request(
            request,
            "tea_tool",
            tool_name,
            {"channel": "chat", "question": req.question[:120]},
        )
    return ChatResponse(
        answer=answer,
        conversation_id=conversation_id,
        sources=[_source_to_dict(s) for s in sources],
        toolsUsed=[tool_name] if tool_name else [],
    )


@app.get("/api/chat/stream")
def stream_chat(
    question: str,
    request: Request,
    conversation_id: str | None = None,
    tenant: TenantContext = Depends(get_tenant_context),
) -> StreamingResponse:
    conv_id = conversation_id or str(uuid4())
    roles = tenant.roles

    def event_stream():
        tool_logged: str | None = None
        try:
            for token in get_chat_orchestrator().stream_chat(
                question, conv_id, tenant.tenant_id, roles
            ):
                if token is None:
                    continue
                text = str(token)
                if text.startswith("[TOOL_START]"):
                    label = text[len("[TOOL_START]") :]
                    tool_logged = label
                    yield f"data: [TOOL_START]{label}\n\n"
                    continue
                if text == "[TOOL_END]":
                    yield "data: [TOOL_END]\n\n"
                    continue
                text = text.replace("\r", " ").replace("\n", " ")
                yield f"data: {text}\n\n"
            if tool_logged:
                _audit_from_request(
                    request,
                    "tea_tool",
                    tool_logged,
                    {"channel": "stream", "question": question[:120]},
                )
            yield "data: [DONE]\n\n"
        except Exception as exc:  # noqa: BLE001 — 流式需把错误交给前端展示
            msg = str(exc).replace("\r", " ").replace("\n", " ")
            lower = msg.lower()
            if "api_key" in lower or "api key" in lower or "authentication" in lower:
                user_msg = "LLM API Key 无效或未配置，请检查 .env 中的 DEEPSEEK_API_KEY。"
            else:
                user_msg = f"问答失败：{msg[:300]}"
            yield f"data: [ERROR]{user_msg}\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.get("/api/chat/sources")
def preview_sources(
    question: str,
    tenant: TenantContext = Depends(get_tenant_context),
) -> list[dict]:
    return [
        _source_to_dict(s)
        for s in get_rag_engine().retrieve_sources(question, tenant.tenant_id)
    ]


@app.get("/api/chat/capabilities", response_model=ChatCapabilitiesResponse)
def chat_capabilities(
    tenant: TenantContext = Depends(get_tenant_context),
) -> ChatCapabilitiesResponse:
    items = list_capabilities(tenant_id=tenant.tenant_id, roles=tenant.roles)
    return ChatCapabilitiesResponse(
        capabilities=[ChatCapabilityItem.model_validate(i) for i in items],
        hint="输入 / 或 @ 唤起能力菜单；↑↓ 选择，Enter 执行",
    )


@app.post("/api/chat/invoke", response_model=ChatInvokeResponse)
def chat_invoke_capability(
    req: ChatInvokeRequest,
    request: Request,
    tenant: TenantContext = Depends(get_tenant_context),
) -> ChatInvokeResponse:
    payload = invoke_capability(
        req.capability_id,
        tenant_id=tenant.tenant_id,
        roles=tenant.roles,
        query=req.query,
        code=req.code,
    )
    if payload.get("tool"):
        _audit_from_request(
            request,
            "tea_tool",
            payload["tool"],
            {"tool": payload["tool"], "ok": payload.get("ok"), "via": "slash_invoke"},
        )
    return ChatInvokeResponse.model_validate(payload)


@app.post("/api/chat/conversation")
def new_conversation() -> dict[str, str]:
    return {"conversationId": str(uuid4())}


@app.get("/api/conversations/{conversation_id}", response_model=ConversationResponse)
def get_conversation(
    conversation_id: str,
    tenant: TenantContext = Depends(get_tenant_context),
) -> ConversationResponse:
    store = get_conversation_store()
    return ConversationResponse(
        conversation_id=conversation_id,
        messages=store.get_messages(conversation_id, tenant.tenant_id),
    )


@app.delete("/api/conversations/{conversation_id}")
def clear_conversation(
    conversation_id: str,
    tenant: TenantContext = Depends(get_tenant_context),
) -> dict[str, str]:
    cleared = get_conversation_store().clear(conversation_id, tenant.tenant_id)
    if not cleared:
        raise HTTPException(status_code=404, detail="Conversation not found or already empty")
    return {"message": "会话已清空"}


@app.get("/api/jobs/{job_id}", response_model=JobStatusResponse)
def get_job_status(
    job_id: str,
    tenant: TenantContext = Depends(get_tenant_context),
) -> JobStatusResponse:
    if redis_status() != "connected":
        raise HTTPException(status_code=503, detail="Redis 未配置或不可用")
    job = get_job_store().get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    job_tenant = str(job.get("tenant_id") or DEFAULT_TENANT)
    if job_tenant != tenant.tenant_id:
        raise HTTPException(status_code=404, detail="Job not found")
    data = get_job_store().to_api_dict(job)
    return JobStatusResponse(**data)


@app.post("/api/documents/upload", response_model=IngestResult)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    tenant: TenantContext = Depends(get_tenant_context),
) -> IngestResult:
    from datetime import datetime, timezone

    require_roles(tenant, EDITOR_ROLES)
    storage = get_object_storage()

    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名不能为空")

    content = await file.read()
    max_bytes = MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"文件大小超过限制（最大 {MAX_UPLOAD_SIZE_MB}MB）",
        )

    doc_id = str(uuid4())
    filename = Path(file.filename).name
    storage_ref = await run_in_threadpool(
        storage.put_upload, tenant.tenant_id, doc_id, filename, content
    )

    use_async = (
        ASYNC_INGEST
        and await run_in_threadpool(redis_status) == "connected"
        and len(content) >= ASYNC_INGEST_THRESHOLD_MB * 1024 * 1024
    )

    if use_async:
        record = DocumentRecord(
            id=doc_id,
            filename=filename,
            file_path=storage_ref,
            file_size=len(content),
            chunk_count=0,
            status="PROCESSING",
            created_at=datetime.now(timezone.utc),
            tenant_id=tenant.tenant_id,
        )
        await run_in_threadpool(get_document_store().add, record)
        try:
            job_store = get_job_store()
            job_id = await run_in_threadpool(
                job_store.create, doc_id, filename, tenant.tenant_id
            )
            enqueued = await enqueue_ingest_job(doc_id, job_id)
            if not enqueued:
                raise RuntimeError("任务入队失败")
        except Exception as exc:
            await run_in_threadpool(storage.delete, storage_ref)
            await run_in_threadpool(get_document_store().delete, doc_id)
            raise HTTPException(status_code=500, detail=f"异步入库任务创建失败: {exc}") from exc

        _audit_from_request(
            request,
            "document.upload.async",
            doc_id,
            {"filename": filename, "size": len(content)},
        )
        return IngestResult(
            doc_id=doc_id,
            filename=filename,
            chunk_count=0,
            status="PROCESSING",
            message="文档已接收，正在后台入库（可查询任务状态）",
            job_id=job_id,
        )

    def _ingest() -> int:
        return get_rag_engine().ingest_file(
            storage_ref,
            filename,
            doc_id,
            file_size=len(content),
            tenant_id=tenant.tenant_id,
        )

    try:
        chunk_count = await run_in_threadpool(_ingest)
    except Exception as exc:
        await run_in_threadpool(storage.delete, storage_ref)
        raise HTTPException(status_code=500, detail=f"文档入库失败: {exc}") from exc

    _audit_from_request(
        request,
        "document.upload",
        doc_id,
        {"filename": filename, "size": len(content), "chunk_count": chunk_count},
    )
    return IngestResult(
        doc_id=doc_id,
        filename=filename,
        chunk_count=chunk_count,
        status="READY",
        message=f"文档已成功入库，共切分 {chunk_count} 个片段",
    )


def _import_summary_to_response(summary) -> ImportFolderResponse:
    return ImportFolderResponse(
        imported=summary.imported,
        failed=summary.failed,
        skipped=summary.skipped,
        items=[
            {
                "docId": item.doc_id,
                "filename": item.filename,
                "chunkCount": item.chunk_count,
                "status": item.status,
                "message": item.message,
            }
            for item in summary.items
        ],
    )


@app.get("/api/documents/import-browse", response_model=ImportBrowseResponse)
def browse_import_folder_api(
    path: str | None = Query(default=None, description="当前目录；空则列出允许导入的根目录"),
    tenant: TenantContext = Depends(get_tenant_context),
) -> ImportBrowseResponse:
    require_roles(tenant, EDITOR_ROLES)
    from app.services.folder_ingest import browse_import_folder

    try:
        data = browse_import_folder(path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ImportBrowseResponse(**data)


@app.get("/api/documents/import-roots", response_model=ImportRootsResponse)
def list_import_roots_api(
    tenant: TenantContext = Depends(get_tenant_context),
) -> ImportRootsResponse:
    require_roles(tenant, EDITOR_ROLES)
    from app.services.folder_ingest import list_import_roots_meta

    return ImportRootsResponse(roots=list_import_roots_meta())


@app.post("/api/documents/import-roots", response_model=ImportRootsResponse)
def add_import_root_api(
    req: AddImportRootRequest,
    request: Request,
    tenant: TenantContext = Depends(get_tenant_context),
) -> ImportRootsResponse:
    require_roles(tenant, EDITOR_ROLES)
    from app.services.folder_ingest import add_custom_import_root, list_import_roots_meta

    try:
        resolved = add_custom_import_root(req.path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _audit_from_request(
        request,
        "document.import_root_add",
        str(resolved),
        {},
    )
    return ImportRootsResponse(roots=list_import_roots_meta())


@app.post("/api/documents/import-folder", response_model=ImportFolderResponse)
def import_folder(
    req: ImportFolderRequest,
    request: Request,
    tenant: TenantContext = Depends(get_tenant_context),
) -> ImportFolderResponse:
    require_roles(tenant, EDITOR_ROLES)
    try:
        summary = ingest_markdown_folder(
            req.folder_path,
            tenant.tenant_id,
            recursive=req.recursive,
            source="folder",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _audit_from_request(
        request,
        "document.import_folder",
        req.folder_path,
        {"imported": summary.imported, "failed": summary.failed},
    )
    return _import_summary_to_response(summary)


@app.post("/api/documents/import-md-batch", response_model=ImportFolderResponse)
def import_md_batch(
    request: Request,
    tenant: TenantContext = Depends(get_tenant_context),
    files: list[UploadFile] = File(...),
) -> ImportFolderResponse:
    require_roles(tenant, EDITOR_ROLES)
    from tempfile import TemporaryDirectory

    storage = get_object_storage()
    items = []
    imported = failed = 0
    skipped = 0

    with TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        saved: list[tuple[Path, str]] = []
        for upload in files:
            if not upload.filename:
                continue
            name = Path(upload.filename).name
            if Path(name).suffix.lower() not in {".md", ".markdown"}:
                skipped += 1
                continue
            dest = tmp_path / name
            dest.write_bytes(upload.file.read())
            saved.append((dest, name))

        for file_path, filename in saved:
            doc_id = str(uuid4())
            storage_ref = storage.put_upload(
                tenant.tenant_id, doc_id, filename, file_path.read_bytes()
            )
            try:
                count = get_rag_engine().ingest_file(
                    storage_ref,
                    filename,
                    doc_id,
                    file_size=file_path.stat().st_size,
                    tenant_id=tenant.tenant_id,
                    extra_metadata={"source": "folder_upload"},
                )
                imported += 1
                items.append(
                    {
                        "docId": doc_id,
                        "filename": filename,
                        "chunkCount": count,
                        "status": "READY",
                        "message": f"{count} chunks",
                    }
                )
            except Exception as exc:
                failed += 1
                storage.delete(storage_ref)
                items.append(
                    {
                        "docId": doc_id,
                        "filename": filename,
                        "chunkCount": 0,
                        "status": "FAILED",
                        "message": str(exc)[:200],
                    }
                )

    _audit_from_request(
        request,
        "document.import_md_batch",
        "batch",
        {"imported": imported, "failed": failed},
    )
    return ImportFolderResponse(imported=imported, failed=failed, skipped=skipped, items=items)


def _source_to_dict(source: RetrievedChunk) -> dict:
    return {
        "filename": source.filename,
        "snippet": source.snippet,
        "score": source.score,
        "relevance": source.relevance,
        "docId": source.doc_id,
        "modality": source.modality,
        "page": source.page,
        "bbox": source.bbox,
        "assetUrl": source.asset_url,
        "scoreBreakdown": source.score_breakdown,
        "createdAt": source.metadata.get("created_at"),
        "docType": source.metadata.get("doc_type"),
        "docStatus": source.metadata.get("doc_status"),
        "source": source.metadata.get("source"),
    }


app.mount("/", StaticFiles(directory=BASE_DIR / "static", html=True), name="static")
