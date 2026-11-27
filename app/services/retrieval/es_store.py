from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from langchain_core.documents import Document

from app.config import ES_REQUEST_TIMEOUT, ES_RETRY_COOLDOWN_SECONDS

logger = logging.getLogger(__name__)

INDEX_BODY: dict[str, Any] = {
    "settings": {
        "number_of_shards": 1,
        "number_of_replicas": 0,
    },
    "mappings": {
        "properties": {
            "doc_id": {"type": "keyword"},
            "chunk_id": {"type": "keyword"},
            "filename": {"type": "keyword"},
            "tenant_id": {"type": "keyword"},
            "content": {
                "type": "text",
                "analyzer": "ik_max_word",
                "search_analyzer": "ik_smart",
            },
            "created_at": {"type": "date"},
        }
    },
}


@dataclass
class Bm25Hit:
    chunk_id: str
    doc_id: str
    filename: str
    content: str
    score: float

    def to_document(self) -> Document:
        return Document(
            page_content=self.content,
            metadata={
                "chunk_id": self.chunk_id,
                "doc_id": self.doc_id,
                "filename": self.filename,
            },
        )


class ElasticsearchStore:
    """Elasticsearch BM25 全文索引，与 Chroma 向量库通过 chunk_id 关联。

    ES 是可选组件：不可达时快速失败并降级为纯向量检索，不影响单机可用性。
    """

    def __init__(
        self,
        url: str,
        index_prefix: str,
        *,
        request_timeout: float = ES_REQUEST_TIMEOUT,
        retry_cooldown: float = ES_RETRY_COOLDOWN_SECONDS,
    ) -> None:
        self.url = url.strip()
        self.index_name = f"{index_prefix}_chunks"
        self.request_timeout = request_timeout
        self.retry_cooldown = retry_cooldown
        self._client: Any | None = None
        self._available: bool | None = None
        self._next_probe_at = 0.0
        self._warned = False
        self._probe_lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    @property
    def available(self) -> bool:
        if not self.enabled:
            return False
        if self._available is True:
            return True
        if self._available is False and time.monotonic() < self._next_probe_at:
            return False
        with self._probe_lock:
            if self._available is True:
                return True
            if self._available is False and time.monotonic() < self._next_probe_at:
                return False
            self._available = self._ping()
        return self._available

    def status(self) -> str:
        if not self.enabled:
            return "disabled"
        return "connected" if self.available else "unavailable"

    def ensure_index(self) -> None:
        client = self._get_client()
        if client.indices.exists(index=self.index_name):
            return
        client.indices.create(index=self.index_name, body=INDEX_BODY)
        logger.info("Created Elasticsearch index: %s", self.index_name)

    def index_chunks(self, chunks: list[Document]) -> int:
        if not chunks or not self.available:
            return 0

        try:
            client = self._get_client()
            self.ensure_index()
            now = datetime.now(timezone.utc).isoformat()
            operations: list[dict[str, Any]] = []

            for chunk in chunks:
                chunk_id = str(chunk.metadata.get("chunk_id", ""))
                if not chunk_id:
                    continue
                operations.append({"index": {"_index": self.index_name, "_id": chunk_id}})
                operations.append(
                    {
                        "doc_id": str(chunk.metadata.get("doc_id", "")),
                        "chunk_id": chunk_id,
                        "filename": str(chunk.metadata.get("filename", "unknown")),
                        "tenant_id": str(chunk.metadata.get("tenant_id", "default")),
                        "content": chunk.page_content,
                        "created_at": now,
                    }
                )

            if not operations:
                return 0

            client.bulk(operations=operations, refresh=True)
            return len(operations) // 2
        except Exception as exc:
            self._mark_unavailable("index", exc)
            return 0

    def delete_by_doc_id(self, doc_id: str, *, tenant_id: str | None = None) -> int:
        if not self.available:
            return 0

        try:
            client = self._get_client()
            if not client.indices.exists(index=self.index_name):
                return 0

            must: list[dict[str, Any]] = [{"term": {"doc_id": doc_id}}]
            if tenant_id:
                must.append({"term": {"tenant_id": tenant_id}})

            result = client.delete_by_query(
                index=self.index_name,
                body={"query": {"bool": {"must": must}}},
                refresh=True,
            )
            return int(result.get("deleted", 0))
        except Exception as exc:
            self._mark_unavailable("delete", exc)
            return 0

    def clear_index(self) -> None:
        if not self.available:
            return

        try:
            client = self._get_client()
            if client.indices.exists(index=self.index_name):
                client.indices.delete(index=self.index_name)
            self.ensure_index()
        except Exception as exc:
            self._mark_unavailable("clear", exc)

    def search(self, query: str, size: int, *, tenant_id: str | None = None) -> list[Bm25Hit]:
        if not self.available:
            return []

        try:
            client = self._get_client()
            if not client.indices.exists(index=self.index_name):
                return []

            must: list[dict[str, Any]] = [
                {
                    "multi_match": {
                        "query": query,
                        "fields": ["content"],
                    }
                }
            ]
            if tenant_id:
                must.append({"term": {"tenant_id": tenant_id}})

            response = client.search(
                index=self.index_name,
                body={
                    "query": {"bool": {"must": must}},
                    "size": size,
                },
            )
        except Exception as exc:
            self._mark_unavailable("search", exc)
            return []

        hits: list[Bm25Hit] = []
        for hit in response.get("hits", {}).get("hits", []):
            source = hit.get("_source", {})
            hits.append(
                Bm25Hit(
                    chunk_id=str(source.get("chunk_id", hit.get("_id", ""))),
                    doc_id=str(source.get("doc_id", "")),
                    filename=str(source.get("filename", "unknown")),
                    content=str(source.get("content", "")),
                    score=float(hit.get("_score", 0.0)),
                )
            )
        return hits

    def count(self) -> int:
        if not self.available:
            return 0

        try:
            client = self._get_client()
            if not client.indices.exists(index=self.index_name):
                return 0

            result = client.count(index=self.index_name)
            return int(result.get("count", 0))
        except Exception as exc:
            self._mark_unavailable("count", exc)
            return 0

    def _get_client(self) -> Any:
        if self._client is None:
            from elasticsearch import Elasticsearch

            self._client = Elasticsearch(
                self.url,
                request_timeout=self.request_timeout,
                max_retries=0,
                retry_on_timeout=False,
            )
        return self._client

    def _ping(self) -> bool:
        try:
            client = self._get_client()
            ok = bool(client.ping(request_timeout=min(self.request_timeout, 2.0)))
        except Exception as exc:
            self._mark_unavailable("ping", exc)
            return False

        if not ok:
            self._mark_unavailable("ping", None)
            return False

        if self._warned:
            logger.info("Elasticsearch connection recovered at %s", self.url)
            self._warned = False
        return True

    def _mark_unavailable(self, action: str, exc: Exception | None) -> None:
        self._available = False
        self._next_probe_at = time.monotonic() + self.retry_cooldown
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None

        if self._warned:
            logger.debug("Elasticsearch %s still unavailable: %s", action, exc)
            return

        detail = f" ({exc})" if exc is not None else ""
        logger.warning(
            "Elasticsearch %s unavailable at %s%s; hybrid retrieval falls back to "
            "vector-only, retry in %ss",
            action,
            self.url,
            detail,
            int(self.retry_cooldown),
        )
        self._warned = True


_es_store: ElasticsearchStore | None = None


def get_es_store() -> ElasticsearchStore:
    global _es_store
    if _es_store is None:
        from app.config import ES_INDEX_PREFIX, ES_URL

        _es_store = ElasticsearchStore(ES_URL, ES_INDEX_PREFIX)
    return _es_store
