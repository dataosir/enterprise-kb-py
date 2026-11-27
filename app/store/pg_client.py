from __future__ import annotations

import logging
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)

_pg_available: bool | None = None
_pg_next_retry_at = 0.0
_pg_warned = False
_pg_lock = threading.Lock()


def pg_status() -> str:
    """not_configured | connected | unavailable"""
    from app.config import DATABASE_URL

    if not DATABASE_URL:
        return "not_configured"
    if _pg_available is True:
        return "connected"
    if _pg_available is False and time.monotonic() < _pg_next_retry_at:
        return "unavailable"
    return "connected" if check_pg_connection() else "unavailable"


def check_pg_connection(force: bool = False) -> bool:
    global _pg_available

    from app.config import DATABASE_URL

    if not DATABASE_URL:
        _pg_available = False
        return False
    if not force and _pg_available is True:
        return True
    if (
        not force
        and _pg_available is False
        and time.monotonic() < _pg_next_retry_at
    ):
        return False

    with _pg_lock:
        if not force and _pg_available is True:
            return True
        if (
            not force
            and _pg_available is False
            and time.monotonic() < _pg_next_retry_at
        ):
            return False
        try:
            with get_pg_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
        except Exception as exc:
            _mark_unavailable(exc)
            return False

        _mark_available()
        return True


def _mark_available() -> None:
    global _pg_available, _pg_warned

    _pg_available = True
    if _pg_warned:
        logger.info("PostgreSQL connection recovered")
        _pg_warned = False


def _mark_unavailable(exc: Exception) -> None:
    global _pg_available, _pg_next_retry_at, _pg_warned

    from app.config import PG_RETRY_COOLDOWN_SECONDS

    _pg_available = False
    _pg_next_retry_at = time.monotonic() + PG_RETRY_COOLDOWN_SECONDS
    if _pg_warned:
        logger.debug("PostgreSQL still unavailable: %s", exc)
        return
    logger.warning(
        "PostgreSQL unavailable (%s), vector store falls back to Chroma "
        "(retry in %ss)",
        exc,
        int(PG_RETRY_COOLDOWN_SECONDS),
    )
    _pg_warned = True


def get_pg_connection() -> Any:
    import psycopg
    from pgvector.psycopg import register_vector

    from app.config import DATABASE_URL, PG_CONNECT_TIMEOUT

    conn = psycopg.connect(DATABASE_URL, connect_timeout=PG_CONNECT_TIMEOUT)
    register_vector(conn)
    return conn
