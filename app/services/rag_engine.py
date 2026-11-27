from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.config import (
    CHAT_MODEL,
    DEFAULT_SYSTEM_PROMPT,
    DEFAULT_TENANT,
    EMBEDDING_MODEL,
    EMBEDDING_PROVIDER,
    LOCAL_EMBEDDING_MODEL,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    QUERY_FALLBACK_ENABLED,
    RAG_RELEVANCE_FLOOR,
    REDIS_URL,
)
from app.services.embedding_model import resolve_local_embedding_model
from app.services.multimodal.extractor import extract_evidence
from app.services.retrieval.query_fallback import build_fallback_query
from app.services.retrieval.scoring import (
    apply_ranking,
    distance_to_relevance,
    rank_to_relevance,
    rerank_to_relevance,
    rrf_to_relevance,
)
from app.services.vector_store.factory import create_vector_store
from app.store.object_storage.factory import get_object_storage
from app.store.object_storage.paths import open_document_path
from app.models.domain import DocumentRecord, RetrievedChunk
from app.services.retrieval.context_builder import build_context
from app.services.retrieval.es_store import ElasticsearchStore, get_es_store
from app.services.retrieval.hybrid import fuse_hybrid_results
from app.services.retrieval.reranker import Reranker
from app.store.conversation_store import (
    ConversationStore,
    conversation_store_type,
    get_conversation_store,
)
from app.store.document_store import DocumentStore, get_document_store
from app.store.rag_settings import RagSettingsStore, get_rag_settings_store
from app.observability.metrics import record_chat_metrics

logger = logging.getLogger(__name__)


class RagEngine:
    """RAG 核心引擎：文档入库 → 向量检索 → LLM 生成。"""

    def __init__(
        self,
        doc_store: DocumentStore | None = None,
        settings_store: RagSettingsStore | None = None,
        es_store: ElasticsearchStore | None = None,
        conversation_store: ConversationStore | None = None,
    ) -> None:
        self.doc_store = doc_store or get_document_store()
        self.settings_store = settings_store or get_rag_settings_store()
        self.es_store = es_store if es_store is not None else get_es_store()
        self.conversation_store = conversation_store or get_conversation_store()
        self.object_storage = get_object_storage()
        self._reranker = Reranker()

        if EMBEDDING_PROVIDER == "openai":
            embed_kwargs: dict[str, Any] = {
                "model": EMBEDDING_MODEL,
                "api_key": OPENAI_API_KEY,
            }
            if OPENAI_BASE_URL:
                embed_kwargs["base_url"] = OPENAI_BASE_URL
            self.embeddings = OpenAIEmbeddings(**embed_kwargs)
        else:
            model_name = resolve_local_embedding_model(LOCAL_EMBEDDING_MODEL)
            self.embeddings = HuggingFaceEmbeddings(
                model_name=model_name,
                model_kwargs={"device": "cpu"},
                encode_kwargs={"normalize_embeddings": True},
            )

        self.vectorstore = create_vector_store(self.embeddings)
        self._refresh_splitter()
        self._refresh_llm()
        self._refresh_prompt()

    def get_settings(self) -> dict:
        data = self.settings_store.get().to_api_dict()
        data["esEnabled"] = self.es_store.enabled
        data["esStatus"] = self.es_store.status()
        data["esChunkCount"] = self.es_store.count() if self.es_store.available else 0
        data["vectorStore"] = self.vectorstore.backend
        data["vectorStatus"] = self.vectorstore.status()
        data["vectorChunkCount"] = self.vector_count()
        data["storageBackend"] = self.object_storage.backend
        data["storageStatus"] = self.object_storage.status()
        return data

    def update_settings(
        self,
        *,
        top_k: int | None = None,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
        score_threshold: float | None = ...,  # type: ignore[assignment]
        fetch_k: int | None = None,
        use_mmr: bool | None = None,
        mmr_lambda: float | None = None,
        use_rerank: bool | None = None,
        temperature: float | None = None,
        history_turns: int | None = None,
        max_context_chars: int | None = None,
        system_prompt: str | None = None,
        snippet_length: int | None = None,
        retrieval_mode: str | None = None,
        hybrid_alpha: float | None = None,
        rrf_k: int | None = None,
    ) -> dict:
        updated = self.settings_store.update(
            top_k=top_k,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            score_threshold=score_threshold,
            fetch_k=fetch_k,
            use_mmr=use_mmr,
            mmr_lambda=mmr_lambda,
            use_rerank=use_rerank,
            temperature=temperature,
            history_turns=history_turns,
            max_context_chars=max_context_chars,
            system_prompt=system_prompt,
            snippet_length=snippet_length,
            retrieval_mode=retrieval_mode,
            hybrid_alpha=hybrid_alpha,
            rrf_k=rrf_k,
        )
        self._refresh_splitter()
        if temperature is not None:
            self._refresh_llm()
        if system_prompt is not None:
            self._refresh_prompt()
        return updated.to_api_dict() | {
            "esEnabled": self.es_store.enabled,
            "esStatus": self.es_store.status(),
            "esChunkCount": self.es_store.count() if self.es_store.available else 0,
            "vectorStore": self.vectorstore.backend,
            "vectorStatus": self.vectorstore.status(),
            "vectorChunkCount": self.vector_count(),
            "storageBackend": self.object_storage.backend,
            "storageStatus": self.object_storage.status(),
        }

    def reindex_all(self) -> dict:
        records = [r for r in self.doc_store.list_all() if r.status == "READY"]
        total_chunks = 0
        reindexed = 0

        for record in records:
            if not self._document_file_available(record.file_path):
                logger.warning("Skip reindex, file missing: %s", record.file_path)
                continue

            self.vectorstore.delete_by_doc_id(record.id, tenant_id=record.tenant_id)
            chunk_count = self._ingest_chunks(
                record.file_path,
                record.filename,
                record.id,
                record.tenant_id,
                created_at=record.created_at,
            )
            self.doc_store.update_chunk_count(record.id, chunk_count)
            total_chunks += chunk_count
            reindexed += 1

        self.settings_store.mark_indexed()
        message = f"已重建 {reindexed} 篇文档索引，共 {total_chunks} 个片段"
        if self.es_store.available:
            message += f"；ES 全文索引 {self.es_store.count()} 个片段"
        logger.info(message)
        return {
            "reindexed": reindexed,
            "total_chunks": total_chunks,
            "message": message,
        }

    def sync_es_index(self) -> dict:
        """全量重建向量库与 Elasticsearch 索引，确保 chunk_id 一致。"""
        if not self.es_store.available:
            raise ValueError("Elasticsearch 未配置或不可用，无法同步")

        self.es_store.clear_index()
        result = self.reindex_all()
        return {
            "synced_documents": result["reindexed"],
            "total_chunks": result["total_chunks"],
            "message": result["message"],
        }

    def ingest_file(
        self,
        storage_ref: str | Path,
        filename: str,
        doc_id: str | None = None,
        *,
        file_size: int | None = None,
        persist_metadata: bool = True,
        tenant_id: str = DEFAULT_TENANT,
        extra_metadata: dict[str, str] | None = None,
    ) -> int:
        doc_id = doc_id or str(uuid4())
        storage_ref_str = str(storage_ref)
        if file_size is not None:
            size = file_size
        elif storage_ref_str.startswith("s3://"):
            raise ValueError("file_size is required for S3 storage references")
        else:
            size = Path(storage_ref_str).stat().st_size

        created_at = datetime.now(timezone.utc)
        try:
            self.object_storage.delete_doc_assets(tenant_id, doc_id)
            with open_document_path(storage_ref_str) as local_path:
                evidences = extract_evidence(local_path, filename)
                docs = self._evidence_to_documents(
                    evidences,
                    doc_id=doc_id,
                    filename=filename,
                    tenant_id=tenant_id,
                    created_at=created_at,
                    extra_metadata=extra_metadata,
                )
                chunks = self.splitter.split_documents(docs)
            if not chunks:
                if persist_metadata:
                    self.doc_store.add(
                        DocumentRecord(
                            id=doc_id,
                            filename=filename,
                            file_path=storage_ref_str,
                            file_size=size,
                            chunk_count=0,
                            status="FAILED",
                            created_at=created_at,
                            tenant_id=tenant_id,
                        )
                    )
                return 0

            self._assign_chunk_ids(chunks)
            self.vectorstore.add_documents(chunks)
            self.es_store.delete_by_doc_id(doc_id, tenant_id=tenant_id)
            self.es_store.index_chunks(chunks)

            if persist_metadata:
                self.doc_store.add(
                    DocumentRecord(
                        id=doc_id,
                        filename=filename,
                        file_path=storage_ref_str,
                        file_size=size,
                        chunk_count=len(chunks),
                        status="READY",
                        created_at=created_at,
                        tenant_id=tenant_id,
                    )
                )
                self.settings_store.mark_indexed()

            logger.info("Ingested %s: %d chunks", filename, len(chunks))
            return len(chunks)
        except Exception:
            logger.exception("Failed to ingest %s", filename)
            self.object_storage.delete_doc_assets(tenant_id, doc_id)
            if persist_metadata:
                self.doc_store.add(
                    DocumentRecord(
                        id=doc_id,
                        filename=filename,
                        file_path=storage_ref_str,
                        file_size=size,
                        chunk_count=0,
                        status="FAILED",
                        created_at=created_at,
                        tenant_id=tenant_id,
                    )
                )
            raise

    def process_document_ingest(self, doc_id: str) -> int:
        """处理已上传文档的入库（供异步入库 Worker 调用）。"""
        record = self.doc_store.get(doc_id)
        if not record:
            raise ValueError(f"Document not found: {doc_id}")

        tenant_id = record.tenant_id

        if not self._document_file_available(record.file_path):
            self.doc_store.update_status(doc_id, "FAILED", chunk_count=0)
            raise FileNotFoundError(f"File missing: {record.file_path}")

        self.doc_store.update_status(doc_id, "PROCESSING")
        try:
            self.vectorstore.delete_by_doc_id(doc_id, tenant_id=tenant_id)
            chunk_count = self._ingest_chunks(
                record.file_path,
                record.filename,
                doc_id,
                tenant_id,
                created_at=record.created_at,
            )
            if chunk_count == 0:
                self.doc_store.update_status(doc_id, "FAILED", chunk_count=0)
                return 0

            self.doc_store.update_chunk_count(doc_id, chunk_count, status="READY")
            self.settings_store.mark_indexed()
            logger.info("Processed ingest for %s: %d chunks", record.filename, chunk_count)
            return chunk_count
        except Exception:
            self.doc_store.update_status(doc_id, "FAILED", chunk_count=0)
            raise

    def delete_document(self, doc_id: str, tenant_id: str) -> bool:
        record = self.doc_store.get(doc_id, tenant_id)
        if not record:
            return False

        self.vectorstore.delete_by_doc_id(doc_id, tenant_id=tenant_id)
        self.es_store.delete_by_doc_id(doc_id, tenant_id=tenant_id)
        self.object_storage.delete_doc_assets(tenant_id, doc_id)
        self.doc_store.delete(doc_id, tenant_id)

        if self.object_storage.is_managed_upload(record.file_path):
            self.object_storage.delete(record.file_path)

        logger.info("Deleted document %s (%s)", doc_id, record.filename)
        return True

    def retrieve_sources(self, question: str, tenant_id: str) -> list[RetrievedChunk]:
        settings = self.settings_store.get()
        threshold = (
            settings.score_threshold
            if settings.score_threshold is not None
            else RAG_RELEVANCE_FLOOR
        )
        chunks = self._retrieve_chunks(
            question,
            tenant_id,
            settings,
            threshold,
            stage="primary",
            intent_question=question,
        )
        if chunks or not QUERY_FALLBACK_ENABLED:
            return chunks

        fallback_query = build_fallback_query(question)
        if not fallback_query:
            return chunks

        logger.info("首轮检索无结果，触发 query 回退")
        logger.debug("回退 query: %r", fallback_query)
        try:
            return self._retrieve_chunks(
                fallback_query,
                tenant_id,
                settings,
                threshold,
                stage="fallback",
                intent_question=question,
            )
        except Exception:  # noqa: BLE001 — 回退失败不应让主检索返回 500
            logger.exception("回退 query 检索失败，返回首轮结果")
            return chunks

    def _retrieve_chunks(
        self,
        question: str,
        tenant_id: str,
        settings: Any,
        threshold: float,
        *,
        stage: str,
        intent_question: str,
    ) -> list[RetrievedChunk]:
        fetch_k = max(settings.fetch_k, settings.top_k)
        fusion_mode = "vector"
        results: list[tuple[Document, float]]

        use_hybrid = (
            settings.retrieval_mode == "hybrid"
            and self.es_store.available
            and self.es_store.count() > 0
        )
        if settings.retrieval_mode == "hybrid" and not use_hybrid:
            logger.warning("混合检索已开启但 ES 不可用或索引为空，已回退为纯向量检索")

        if use_hybrid:
            vector_results = self.vectorstore.similarity_search_with_score(
                question, k=fetch_k, tenant_id=tenant_id
            )
            bm25_results = self.es_store.search(question, size=fetch_k, tenant_id=tenant_id)
            if bm25_results:
                fusion_mode = "hybrid"
                fused = fuse_hybrid_results(
                    vector_results,
                    bm25_results,
                    alpha=settings.hybrid_alpha,
                    rrf_k=settings.rrf_k,
                )
                results = [
                    (doc, rrf_to_relevance(score, rrf_k=settings.rrf_k))
                    for doc, score in fused
                ]
            else:
                # ES 运行期不可用或索引为空：本轮按纯向量检索打分，避免 RRF 分数被压低
                logger.warning("ES BM25 无结果或不可用，本轮降级为纯向量检索")
                fusion_mode = "vector"
                results = [
                    (doc, distance_to_relevance(score)) for doc, score in vector_results
                ]
        elif settings.use_mmr:
            fusion_mode = "mmr"
            docs = self.vectorstore.max_marginal_relevance_search(
                question,
                k=settings.top_k,
                fetch_k=fetch_k,
                lambda_mult=settings.mmr_lambda,
                tenant_id=tenant_id,
            )
            results = [(doc, rank_to_relevance(rank)) for rank, doc in enumerate(docs)]
        else:
            raw_results = self.vectorstore.similarity_search_with_score(
                question, k=fetch_k, tenant_id=tenant_id
            )
            results = [
                (doc, distance_to_relevance(score)) for doc, score in raw_results
            ]

        if settings.use_rerank and results:
            fusion_mode = f"{fusion_mode}+rerank"
            reranked = self._reranker.rerank(question, results, settings.top_k)
            results = [(doc, rerank_to_relevance(score)) for doc, score in reranked]
        else:
            results = results[: settings.top_k]

        status_cache: dict[str, str | None] = {}
        chunks: list[RetrievedChunk] = []
        for doc, relevance in results:
            metadata = dict(doc.metadata)
            doc_id = str(metadata.get("doc_id", ""))
            doc_status = self._document_status(doc_id, tenant_id, status_cache)
            # MMR 只有排名没有语义分数，排名代理不应触发相关性熔断。
            floor = 0.0 if fusion_mode == "mmr" else threshold
            ranking = apply_ranking(
                metadata,
                relevance,
                question=intent_question,
                doc_status=doc_status,
                created_at=metadata.get("created_at"),
                floor=floor,
            )
            if ranking is None:
                continue
            content = doc.page_content
            breakdown = dict(ranking.breakdown)
            breakdown["fusion"] = fusion_mode
            breakdown["modality"] = str(metadata.get("modality", "text"))
            breakdown["queryStage"] = stage
            breakdown["retrievalQuery"] = question
            if metadata.get("page") is not None:
                breakdown["page"] = metadata.get("page")
            chunks.append(
                RetrievedChunk(
                    filename=str(metadata.get("filename", "unknown")),
                    content=content,
                    snippet=self._truncate(content, settings.snippet_length),
                    score=ranking.final_score,
                    relevance=ranking.relevance,
                    doc_id=doc_id,
                    modality=str(metadata.get("modality", "text")),
                    page=_to_int(metadata.get("page")),
                    bbox=_to_str(metadata.get("bbox")),
                    asset_url=_to_str(metadata.get("asset_url")),
                    score_breakdown=breakdown,
                    metadata=metadata,
                )
            )
        return chunks

    def _document_status(
        self,
        doc_id: str,
        tenant_id: str,
        cache: dict[str, str | None],
    ) -> str | None:
        if not doc_id:
            return None
        if doc_id not in cache:
            try:
                record = self.doc_store.get(doc_id, tenant_id)
                cache[doc_id] = record.status if record else None
            except Exception:  # noqa: BLE001 — 元数据查询失败不应阻断检索
                cache[doc_id] = None
        return cache[doc_id]

    def chat(
        self, question: str, conversation_id: str, tenant_id: str = DEFAULT_TENANT
    ) -> tuple[str, list[RetrievedChunk]]:
        t0 = time.perf_counter()
        sources = self.retrieve_sources(question, tenant_id)
        retrieval_seconds = time.perf_counter() - t0

        settings = self.settings_store.get()
        context = build_context(sources, settings.max_context_chars)
        history = self._format_history(conversation_id, tenant_id)

        t1 = time.perf_counter()
        chain = self._prompt | self.llm
        answer = chain.invoke(
            {"context": context or "（无相关上下文）", "history": history, "question": question}
        ).content
        generation_seconds = time.perf_counter() - t1

        answer_text = str(answer)
        self._append_memory(conversation_id, question, answer_text, tenant_id)
        record_chat_metrics(
            retrieval_seconds=retrieval_seconds,
            generation_seconds=generation_seconds,
            stream=False,
            question=question,
            answer=answer_text,
            context=context,
        )
        return answer_text, sources

    def stream_chat(
        self, question: str, conversation_id: str, tenant_id: str = DEFAULT_TENANT
    ) -> Iterator[str]:
        t0 = time.perf_counter()
        sources = self.retrieve_sources(question, tenant_id)
        retrieval_seconds = time.perf_counter() - t0

        settings = self.settings_store.get()
        context = build_context(sources, settings.max_context_chars)
        history = self._format_history(conversation_id, tenant_id)

        t1 = time.perf_counter()
        chain = self._prompt | self.llm
        full_answer = ""
        for chunk in chain.stream(
            {"context": context or "（无相关上下文）", "history": history, "question": question}
        ):
            text = chunk.content
            if text:
                full_answer += text
                yield text
        generation_seconds = time.perf_counter() - t1

        self._append_memory(conversation_id, question, full_answer, tenant_id)
        record_chat_metrics(
            retrieval_seconds=retrieval_seconds,
            generation_seconds=generation_seconds,
            stream=True,
            question=question,
            answer=full_answer,
            context=context,
        )

    def vector_count(self) -> int:
        return self.vectorstore.count()

    def _document_file_available(self, storage_ref: str) -> bool:
        if storage_ref.startswith("s3://"):
            return True
        return Path(storage_ref).exists()

    def _ingest_chunks(
        self,
        storage_ref: str,
        filename: str,
        doc_id: str,
        tenant_id: str,
        *,
        created_at: datetime | None = None,
        extra_metadata: dict[str, str] | None = None,
    ) -> int:
        self.es_store.delete_by_doc_id(doc_id, tenant_id=tenant_id)
        self.object_storage.delete_doc_assets(tenant_id, doc_id)
        try:
            with open_document_path(storage_ref) as file_path:
                evidences = extract_evidence(file_path, filename)
                docs = self._evidence_to_documents(
                    evidences,
                    doc_id=doc_id,
                    filename=filename,
                    tenant_id=tenant_id,
                    created_at=created_at,
                    extra_metadata=extra_metadata,
                )
                chunks = self.splitter.split_documents(docs)
                if not chunks:
                    return 0

                self._assign_chunk_ids(chunks)
                self.vectorstore.add_documents(chunks)
                self.es_store.index_chunks(chunks)
                return len(chunks)
        except Exception:
            self.object_storage.delete_doc_assets(tenant_id, doc_id)
            raise

    def _evidence_to_documents(
        self,
        evidences,
        *,
        doc_id: str,
        filename: str,
        tenant_id: str,
        created_at: datetime | None,
        extra_metadata: dict[str, str] | None = None,
    ) -> list[Document]:
        docs: list[Document] = []
        created_at_text = created_at.isoformat() if created_at else ""
        for evidence in evidences:
            text = str(evidence.text or "").strip()
            if not text:
                continue
            metadata: dict[str, Any] = {
                "doc_id": doc_id,
                "filename": filename,
                "tenant_id": tenant_id,
                "created_at": created_at_text,
                "doc_status": "READY",
                "modality": "text",
                **dict(evidence.metadata),
            }
            if extra_metadata:
                metadata.update(extra_metadata)
            if evidence.asset_id:
                if evidence.asset_bytes is not None:
                    self.object_storage.put_asset(
                        tenant_id,
                        doc_id,
                        evidence.asset_id,
                        evidence.asset_bytes,
                        evidence.asset_suffix,
                    )
                metadata["asset_id"] = evidence.asset_id
                if evidence.asset_id == "original":
                    metadata["asset_url"] = f"/api/documents/{doc_id}/assets/original"
                else:
                    metadata["asset_url"] = (
                        f"/api/documents/{doc_id}/assets/"
                        f"{evidence.asset_id}{evidence.asset_suffix}"
                    )
            metadata = {
                key: value for key, value in metadata.items() if value is not None
            }
            docs.append(Document(page_content=text, metadata=metadata))
        return docs

    @staticmethod
    def _assign_chunk_ids(chunks: list[Document]) -> None:
        for chunk in chunks:
            chunk.metadata["chunk_id"] = str(uuid4())

    def _refresh_splitter(self) -> None:
        settings = self.settings_store.get()
        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
        )

    def _refresh_llm(self) -> None:
        settings = self.settings_store.get()
        llm_kwargs: dict[str, Any] = {
            "model": CHAT_MODEL,
            "api_key": OPENAI_API_KEY,
            "temperature": settings.temperature,
        }
        if OPENAI_BASE_URL:
            llm_kwargs["base_url"] = OPENAI_BASE_URL
        self.llm = ChatOpenAI(**llm_kwargs)

    def _refresh_prompt(self) -> None:
        settings = self.settings_store.get()
        prompt_text = settings.system_prompt.strip() or DEFAULT_SYSTEM_PROMPT
        self._prompt = ChatPromptTemplate.from_messages(
            [
                ("system", prompt_text),
                ("human", "上下文:\n{context}\n\n历史:\n{history}\n\n问题: {question}"),
            ]
        )

    def _format_history(self, conversation_id: str, tenant_id: str = DEFAULT_TENANT) -> str:
        settings = self.settings_store.get()
        turns = self.conversation_store.get_turns(conversation_id, tenant_id)
        if not turns or settings.history_turns <= 0:
            return "（无）"
        return "\n".join(
            f"用户: {q}\n助手: {a}" for q, a in turns[-settings.history_turns :]
        )

    def _append_memory(
        self, conversation_id: str, question: str, answer: str, tenant_id: str = DEFAULT_TENANT
    ) -> None:
        self.conversation_store.append_turn(conversation_id, question, answer, tenant_id)

    @staticmethod
    def _truncate(text: str, max_len: int) -> str:
        if len(text) <= max_len:
            return text
        return text[:max_len] + "..."


def _to_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


_rag_engine: RagEngine | None = None
_rag_lock = threading.Lock()
_bootstrapped = False


def is_rag_engine_ready() -> bool:
    return _rag_engine is not None


def get_rag_engine() -> RagEngine:
    """懒加载 RAG 引擎；首次调用会加载 Embedding 模型并引导示例文档。"""
    global _rag_engine, _bootstrapped
    if _rag_engine is not None:
        return _rag_engine
    with _rag_lock:
        if _rag_engine is not None:
            return _rag_engine
        logger.info("Initializing RAG engine (first request may take a while)...")
        engine = RagEngine()
        if not _bootstrapped:
            from app.services.bootstrap import bootstrap_sample_docs

            bootstrap_sample_docs(engine)
            _bootstrapped = True
        _rag_engine = engine
    return _rag_engine


def _log_degradation(engine: RagEngine) -> None:
    reasons: list[str] = []
    if engine.vectorstore.status() == "fallback":
        reasons.append(f"向量库→{engine.vectorstore.backend}")
    if engine.object_storage.status() == "fallback":
        reasons.append(f"对象存储→{engine.object_storage.backend}")
    if engine.es_store.enabled and not engine.es_store.available:
        reasons.append("Elasticsearch→纯向量检索")
    if REDIS_URL and conversation_store_type() == "memory":
        reasons.append("Redis→内存会话")
    if reasons:
        logger.warning("企业中间件不可用，已降级为单机模式：%s", "，".join(reasons))
    else:
        logger.info("企业中间件连接正常")


def warmup_rag_engine() -> None:
    """后台预热：失败只记日志，不阻止 HTTP 进程启动。"""
    try:
        engine = get_rag_engine()
        _log_degradation(engine)
    except Exception:
        logger.exception("RAG 引擎预热失败，静态页与健康检查仍可用；问答/入库将在引擎就绪后重试")
