"""pytest 公共 fixture。"""

from __future__ import annotations

import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

# 测试环境：关闭认证与企业中间件（须在 import app 前写入，避免 load_dotenv 覆盖）
os.environ["AUTH_ENABLED"] = "false"
os.environ["MIDDLEWARE_HOST"] = ""
os.environ["STORAGE_BACKEND"] = "local"
os.environ["VECTOR_STORE"] = "chroma"
os.environ["REDIS_URL"] = ""
os.environ["DATABASE_URL"] = ""
os.environ["KB_SKIP_RAG_WARMUP"] = "true"

from app.main import app  # noqa: E402
from app.services import rag_engine as rag_engine_module  # noqa: E402


@pytest.fixture(autouse=True)
def stub_rag_engine() -> Generator[None, None, None]:
    """避免 CI/本机无 HuggingFace 缓存时加载真实 Embedding 模型。"""
    from unittest.mock import MagicMock

    from app.models.domain import RetrievedChunk

    engine = MagicMock()
    engine.get_settings.return_value = {
        "topK": 4,
        "chunkSize": 512,
        "chunkOverlap": 64,
        "indexedChunkSize": 512,
        "indexedChunkOverlap": 64,
        "needsReindex": False,
        "scoreThreshold": None,
        "fetchK": 20,
        "useMmr": False,
        "mmrLambda": 0.5,
        "useRerank": False,
        "temperature": 0.2,
        "historyTurns": 3,
        "maxContextChars": 4000,
        "systemPrompt": "test",
        "snippetLength": 200,
        "retrievalMode": "vector",
        "hybridAlpha": 0.5,
        "rrfK": 60,
        "esEnabled": False,
        "esStatus": "disabled",
        "esChunkCount": 0,
        "vectorStore": "chroma",
        "vectorStatus": "connected",
        "vectorChunkCount": 0,
        "storageBackend": "local",
        "storageStatus": "connected",
    }

    def _update_settings(**kwargs):
        data = dict(engine.get_settings.return_value)
        if kwargs.get("top_k") is not None:
            data["topK"] = kwargs["top_k"]
        engine.get_settings.return_value = data
        return data

    engine.update_settings.side_effect = _update_settings
    engine.retrieve_sources.return_value = [
        RetrievedChunk(
            filename="demo.txt",
            content="示例内容",
            snippet="示例片段",
            score=0.9,
        ),
    ]
    engine.es_store.enabled = False
    engine.es_store.status.return_value = "disabled"
    engine.vectorstore.backend = "chroma"
    engine.vectorstore.status.return_value = "connected"
    engine.vector_count.return_value = 0
    engine.object_storage.backend = "local"
    engine.object_storage.status.return_value = "connected"

    rag_engine_module._rag_engine = engine
    rag_engine_module._bootstrapped = True
    yield
    rag_engine_module._rag_engine = None
    rag_engine_module._bootstrapped = False


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client
