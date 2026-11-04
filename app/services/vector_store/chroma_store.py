from __future__ import annotations

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from app.config import CHROMA_DIR


class ChromaVectorStore:
  def __init__(self, embeddings: Embeddings) -> None:
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    self._store = Chroma(
      collection_name="enterprise_kb",
      embedding_function=embeddings,
      persist_directory=str(CHROMA_DIR),
    )

  @property
  def backend(self) -> str:
    return "chroma"

  def status(self) -> str:
    return "connected"

  def add_documents(self, chunks: list[Document]) -> None:
    self._store.add_documents(chunks)

  @staticmethod
  def _tenant_filter(tenant_id: str | None) -> dict | None:
    if not tenant_id:
      return None
    return {"tenant_id": tenant_id}

  def similarity_search_with_score(
    self,
    query: str,
    k: int,
    *,
    tenant_id: str | None = None,
  ) -> list[tuple[Document, float]]:
    filter_dict = self._tenant_filter(tenant_id)
    if filter_dict:
      return self._store.similarity_search_with_score(query, k=k, filter=filter_dict)
    return self._store.similarity_search_with_score(query, k=k)

  def max_marginal_relevance_search(
    self,
    query: str,
    k: int,
    fetch_k: int,
    lambda_mult: float,
    *,
    tenant_id: str | None = None,
  ) -> list[Document]:
    filter_dict = self._tenant_filter(tenant_id)
    kwargs: dict = {"k": k, "fetch_k": fetch_k, "lambda_mult": lambda_mult}
    if filter_dict:
      kwargs["filter"] = filter_dict
    return self._store.max_marginal_relevance_search(query, **kwargs)

  def delete_by_doc_id(self, doc_id: str, *, tenant_id: str | None = None) -> None:
    if tenant_id:
      self._store.delete(where={"$and": [{"doc_id": doc_id}, {"tenant_id": tenant_id}]})
    else:
      self._store.delete(where={"doc_id": doc_id})

  def count(self) -> int:
    return self._store._collection.count()
