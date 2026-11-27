import logging
import os
import re
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_hf_endpoint = (os.getenv("HF_ENDPOINT") or "").strip().rstrip("/")
if _hf_endpoint:
    os.environ["HF_ENDPOINT"] = _hf_endpoint
    # sentence-transformers / huggingface_hub 镜像（与 HF_ENDPOINT 一致）
    os.environ.setdefault("HUGGINGFACE_HUB_ENDPOINT", _hf_endpoint)
    os.environ.setdefault("HF_HUB_ENDPOINT", _hf_endpoint)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
CHROMA_DIR = DATA_DIR / "chroma"
DB_PATH = DATA_DIR / "metadata.db"
SAMPLE_DOCS_DIR = BASE_DIR / "sample-docs"

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY") or os.getenv("DEEPSEEK_API_KEY", "")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com/v1")
CHAT_MODEL = os.getenv("OPENAI_CHAT_MODEL", "deepseek-chat")

# DeepSeek 无 Embedding API，默认用本地中文向量模型
EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "local")
EMBEDDING_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
LOCAL_EMBEDDING_MODEL = os.getenv("LOCAL_EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5")
HF_ENDPOINT = os.getenv("HF_ENDPOINT", "https://hf-mirror.com")

TOP_K = int(os.getenv("RAG_TOP_K", "4"))
CHUNK_SIZE = int(os.getenv("RAG_CHUNK_SIZE", "512"))
CHUNK_OVERLAP = int(os.getenv("RAG_CHUNK_OVERLAP", "64"))
FETCH_K = int(os.getenv("RAG_FETCH_K", "20"))
USE_MMR = os.getenv("RAG_USE_MMR", "false").lower() in {"1", "true", "yes"}
MMR_LAMBDA = float(os.getenv("RAG_MMR_LAMBDA", "0.5"))
USE_RERANK = os.getenv("RAG_USE_RERANK", "false").lower() in {"1", "true", "yes"}
TEMPERATURE = float(os.getenv("RAG_TEMPERATURE", "0.2"))
HISTORY_TURNS = int(os.getenv("RAG_HISTORY_TURNS", "3"))
MAX_CONTEXT_CHARS = int(os.getenv("RAG_MAX_CONTEXT_CHARS", "4000"))
SNIPPET_LENGTH = int(os.getenv("RAG_SNIPPET_LENGTH", "200"))
MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "20"))

# 多模态入库：PDF 版面/图片 OCR；未安装可选依赖时自动降级为纯文本
MULTIMODAL_ENABLED = os.getenv("MULTIMODAL_ENABLED", "true").lower() in {"1", "true", "yes"}
OCR_ENABLED = os.getenv("OCR_ENABLED", "auto").strip().lower()  # auto | true | false
OCR_LANG = os.getenv("OCR_LANG", "chi_sim+eng").strip() or "chi_sim+eng"
OCR_MIN_PAGE_CHARS = int(os.getenv("OCR_MIN_PAGE_CHARS", "40"))
PDF_IMAGE_MIN_BYTES = int(os.getenv("PDF_IMAGE_MIN_BYTES", "4096"))

# 业务排序：相关性底线在套用来源/状态/时间因子之前生效
RAG_RELEVANCE_FLOOR = float(os.getenv("RAG_RELEVANCE_FLOOR", "0.35"))
RAG_RANKING_POLICY_ENABLED = os.getenv("RAG_RANKING_POLICY_ENABLED", "true").lower() in {"1", "true", "yes"}
# 首轮检索无结果时，用压缩后的关键词 Query 再检索一次
QUERY_FALLBACK_ENABLED = os.getenv("RAG_QUERY_FALLBACK_ENABLED", "true").lower() in {"1", "true", "yes"}

DEFAULT_SYSTEM_PROMPT = (
    "你是企业内部知识库助手。仅根据提供的上下文回答，"
    "不知道就说不知道。回答简洁，并在末尾列出引用文档名。"
)

_score_threshold_raw = os.getenv("RAG_SCORE_THRESHOLD", "").strip()


def _parse_relevance_threshold(raw: str) -> float | None:
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        logger.warning("RAG_SCORE_THRESHOLD 不是数字，已忽略: %s", raw)
        return None
    if not 0.0 <= value <= 1.0:
        # 兼容旧版 L2 距离阈值配置，避免其在新相关性语义下过滤掉全部结果
        logger.warning(
            "RAG_SCORE_THRESHOLD=%s 超出相关性 [0,1]，已忽略并使用 RAG_RELEVANCE_FLOOR",
            raw,
        )
        return None
    return value


# 相关性下限（越大越相关，[0,1]）；留空则用 RAG_RELEVANCE_FLOOR
SCORE_THRESHOLD: float | None = _parse_relevance_threshold(_score_threshold_raw)

RETRIEVAL_MODE = os.getenv("RAG_RETRIEVAL_MODE", "vector")
HYBRID_ALPHA = float(os.getenv("RAG_HYBRID_ALPHA", "0.5"))
RRF_K = int(os.getenv("RAG_RRF_K", "60"))

# ── 企业中间件（统一在 .env 维护，见 .env.example / docker-compose.enterprise.yml）──


def _env(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


# auto：先 HuggingFace（可用 HF_ENDPOINT），失败则 ModelScope；modelscope / huggingface / local_only
EMBEDDING_DOWNLOAD_SOURCE = _env("EMBEDDING_DOWNLOAD_SOURCE", "auto").lower()


def _normalize_host(host: str) -> str:
    """去掉误填的 http(s):// 前缀，只保留 IP 或域名。"""
    host = host.strip().rstrip("/")
    for prefix in ("https://", "http://"):
        if host.lower().startswith(prefix):
            host = host[len(prefix) :]
    return host.split("/", 1)[0]


def _normalize_database_url(url: str) -> str:
    """兼容 JDBC 写法与 host 中误带的 http://（Python/psycopg 仅支持 postgresql://）。"""
    url = url.strip()
    if url.lower().startswith("jdbc:"):
        url = url[5:]
    if not url:
        return ""
    # postgresql://http://host:5432/db 或 postgresql://user:pass@http://host:5432/db
    url = re.sub(r"(^postgresql://)(?:https?://)", r"\1", url, flags=re.IGNORECASE)
    url = re.sub(r"(@)(?:https?://)", r"\1", url, flags=re.IGNORECASE)
    return url


# 宿主机地址（设置后自动拼接下方连接串；也可单独覆盖各 *_URL）
MIDDLEWARE_HOST = _normalize_host(_env("MIDDLEWARE_HOST"))

# 与 docker-compose.enterprise.yml 共用（默认值与 .env.example 一致）
POSTGRES_USER = _env("POSTGRES_USER", "kb")
POSTGRES_PASSWORD = _env("POSTGRES_PASSWORD", "changeme_pg_password")
POSTGRES_DB = _env("POSTGRES_DB", "enterprise_kb")
POSTGRES_HOST_PORT = _env("POSTGRES_HOST_PORT", "5433")
MINIO_ROOT_USER = _env("MINIO_ROOT_USER", "kbadmin")
MINIO_ROOT_PASSWORD = _env("MINIO_ROOT_PASSWORD", "changeme_minio_password")
ES_JAVA_OPTS = _env("ES_JAVA_OPTS", "-Xms256m -Xmx256m")


def _middleware_urls() -> dict[str, str]:
    if not MIDDLEWARE_HOST:
        return {}
    urls = {
        "REDIS_URL": f"redis://{MIDDLEWARE_HOST}:6379/0",
        "ES_URL": f"http://{MIDDLEWARE_HOST}:9200",
        "S3_ENDPOINT": f"http://{MIDDLEWARE_HOST}:9000",
    }
    if POSTGRES_PASSWORD:
        pw = quote_plus(POSTGRES_PASSWORD)
        urls["DATABASE_URL"] = (
            f"postgresql://{POSTGRES_USER}:{pw}@{MIDDLEWARE_HOST}:{POSTGRES_HOST_PORT}/{POSTGRES_DB}"
        )
    return urls


_mw = _middleware_urls()

# Elasticsearch（Phase 2b 混合检索，留空则仅向量检索）
ES_URL = _env("ES_URL") or _mw.get("ES_URL", "")
ES_INDEX_PREFIX = _env("ES_INDEX_PREFIX", "enterprise_kb")
# 中间件不可达时快速失败，避免每次请求阻塞在局域网主机上
ES_REQUEST_TIMEOUT = float(os.getenv("ES_REQUEST_TIMEOUT", "2"))
ES_RETRY_COOLDOWN_SECONDS = float(os.getenv("ES_RETRY_COOLDOWN_SECONDS", "60"))

# Redis（Phase 3 会话持久化 + 异步入库）
REDIS_URL = _env("REDIS_URL") or _mw.get("REDIS_URL", "")
REDIS_CONNECT_TIMEOUT = float(os.getenv("REDIS_CONNECT_TIMEOUT", "1.5"))
REDIS_RETRY_COOLDOWN_SECONDS = float(os.getenv("REDIS_RETRY_COOLDOWN_SECONDS", "30"))
CONVERSATION_TTL_SECONDS = int(os.getenv("CONVERSATION_TTL_SECONDS", "604800"))
CONVERSATION_STORE = _env("CONVERSATION_STORE", "auto").lower()  # auto | memory | redis
JOB_TTL_SECONDS = int(os.getenv("JOB_TTL_SECONDS", "86400"))
# 配置 REDIS_URL 后默认开启异步入库；设为 false 可强制同步
_async_ingest_raw = _env("ASYNC_INGEST", "auto").lower()
ASYNC_INGEST = (
    _async_ingest_raw in {"1", "true", "yes"}
    if _async_ingest_raw != "auto"
    else bool(REDIS_URL)
)
ASYNC_INGEST_THRESHOLD_MB = float(os.getenv("ASYNC_INGEST_THRESHOLD_MB", "1"))

# PostgreSQL + pgvector（Phase 4 向量库）
DATABASE_URL = _normalize_database_url(_env("DATABASE_URL") or _mw.get("DATABASE_URL", ""))
PG_CONNECT_TIMEOUT = int(os.getenv("PG_CONNECT_TIMEOUT", "3"))
PG_RETRY_COOLDOWN_SECONDS = float(os.getenv("PG_RETRY_COOLDOWN_SECONDS", "60"))
VECTOR_STORE = _env("VECTOR_STORE", "chroma").lower()  # chroma | pgvector

# MinIO / S3（Phase 4 文件存储）
STORAGE_BACKEND = _env("STORAGE_BACKEND", "local").lower()  # local | s3
S3_ENDPOINT = _env("S3_ENDPOINT") or _mw.get("S3_ENDPOINT", "")
S3_ACCESS_KEY = _env("S3_ACCESS_KEY") or MINIO_ROOT_USER
S3_SECRET_KEY = _env("S3_SECRET_KEY") or MINIO_ROOT_PASSWORD
S3_BUCKET = _env("S3_BUCKET", "enterprise-kb")
S3_CONNECT_TIMEOUT = float(os.getenv("S3_CONNECT_TIMEOUT", "2"))
S3_READ_TIMEOUT = float(os.getenv("S3_READ_TIMEOUT", "5"))

# F14 认证与多租户（默认关闭，与 Demo 行为一致）
AUTH_ENABLED = _env("AUTH_ENABLED", "false").lower() in {"1", "true", "yes"}
JWT_SECRET = _env("JWT_SECRET", "changeme-jwt-secret")
DEFAULT_TENANT = _env("DEFAULT_TENANT", "default")
# Demo 模式 Web 下拉切换租户时由浏览器发送（见 app/tenant_options.py）
KB_TENANT_HEADER = "X-KB-Tenant"
JWT_TTL_SECONDS = int(os.getenv("JWT_TTL_SECONDS", "86400"))
AUDIT_DIR = DATA_DIR / "audit"

# TEA 整合（见 docs/enterprise/TEA_INTEGRATION.md）
TEA_ENABLED = _env("TEA_ENABLED", "false").lower() in {"1", "true", "yes"}
TEA_HOME = _env("TEA_HOME")
TEA_PYTHON = _env("TEA_PYTHON")
TEA_CLI_TIMEOUT_SEC = int(os.getenv("TEA_CLI_TIMEOUT_SEC", "120"))
TEA_KB_TENANT = _env("TEA_KB_TENANT", "tea")
TEA_HYBRID_RAG = _env("TEA_HYBRID_RAG", "true").lower() in {"1", "true", "yes"}
# false 时 KB MCP 仅 kb_*；IDE 需同时配置 tea 独立 MCP（见 docs/tech/MCP.md）
KB_MCP_EMBED_TEA = _env("KB_MCP_EMBED_TEA", "true").lower() in {"1", "true", "yes"}

# 服务端文件夹导入 Markdown 允许的额外根目录（逗号分隔）
DOCUMENT_IMPORT_ROOTS = [
    p.strip()
    for p in _env("DOCUMENT_IMPORT_ROOTS", "").split(",")
    if p.strip()
]
