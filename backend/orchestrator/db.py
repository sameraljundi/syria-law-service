"""PostgreSQL helpers for orchestrator auth, sessions, and conversation history."""
from __future__ import annotations

import logging
import os
import uuid
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

import psycopg2
import psycopg2.extras
import psycopg2.pool

logger = logging.getLogger(__name__)

POSTGRES_URL = os.getenv(
    "POSTGRES_URL",
    "postgresql://postgres:securepassword123@postgres:5432/sovereign_legal_db",
).strip()

_pool: psycopg2.pool.ThreadedConnectionPool | None = None


def get_pool() -> psycopg2.pool.ThreadedConnectionPool:
    global _pool
    if _pool is None:
        _pool = psycopg2.pool.ThreadedConnectionPool(1, 10, POSTGRES_URL)
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.closeall()
        _pool = None


@contextmanager
def db_conn() -> Iterator[psycopg2.extensions.connection]:
    pool = get_pool()
    conn = pool.getconn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)


def init_db() -> None:
    """Create auth, session, and conversation tables if missing."""
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id VARCHAR(255) PRIMARY KEY,
                    email VARCHAR(255) UNIQUE,
                    name VARCHAR(255),
                    picture TEXT,
                    provider VARCHAR(50),
                    provider_id VARCHAR(255),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_login_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(provider, provider_id)
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS user_sessions (
                    thread_id VARCHAR(255) PRIMARY KEY,
                    user_id VARCHAR(255) NOT NULL,
                    title VARCHAR(255) NOT NULL,
                    lang VARCHAR(10) DEFAULT 'en',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS conversation_messages (
                    id BIGSERIAL PRIMARY KEY,
                    thread_id VARCHAR(255) NOT NULL,
                    role VARCHAR(20) NOT NULL,
                    content TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_user_sessions_user_id ON user_sessions(user_id);"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_conversation_messages_thread "
                "ON conversation_messages(thread_id, created_at);"
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS query_feedback (
                    id BIGSERIAL PRIMARY KEY,
                    user_id VARCHAR(255),
                    session_id VARCHAR(255),
                    correlation_id VARCHAR(64),
                    rating SMALLINT NOT NULL CHECK (rating IN (-1, 1)),
                    comment TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS query_audit (
                    id BIGSERIAL PRIMARY KEY,
                    user_id VARCHAR(255),
                    session_id VARCHAR(255),
                    correlation_id VARCHAR(64),
                    query_hash VARCHAR(64) NOT NULL,
                    source_doc_ids TEXT[],
                    intent VARCHAR(64),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS query_misses (
                    id BIGSERIAL PRIMARY KEY,
                    user_id VARCHAR(255),
                    session_id VARCHAR(255),
                    correlation_id VARCHAR(64),
                    query_hash VARCHAR(64) NOT NULL,
                    confidence VARCHAR(16),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            cur.execute(
                """
                ALTER TABLE laws ADD COLUMN IF NOT EXISTS canonical_id TEXT;
                """
            )
            cur.execute(
                """
                ALTER TABLE query_audit ADD COLUMN IF NOT EXISTS tenant_id VARCHAR(128);
                """
            )
            cur.execute(
                """
                ALTER TABLE query_audit ADD COLUMN IF NOT EXISTS access_tiers TEXT[];
                """
            )
            for col_sql in (
                "ALTER TABLE query_audit ADD COLUMN IF NOT EXISTS plan_profile VARCHAR(32)",
                "ALTER TABLE query_audit ADD COLUMN IF NOT EXISTS hybrid_stats JSONB",
                "ALTER TABLE query_audit ADD COLUMN IF NOT EXISTS graph_facts_summary TEXT",
                "ALTER TABLE query_audit ADD COLUMN IF NOT EXISTS refinement_rounds SMALLINT",
                "ALTER TABLE query_audit ADD COLUMN IF NOT EXISTS top_law_ids TEXT[]",
                "ALTER TABLE query_audit ADD COLUMN IF NOT EXISTS risk_tags TEXT[]",
                "ALTER TABLE query_feedback ADD COLUMN IF NOT EXISTS reason VARCHAR(64)",
                "ALTER TABLE query_feedback ADD COLUMN IF NOT EXISTS query_text TEXT",
            ):
                cur.execute(col_sql)
    logger.info("Orchestrator DB schema ready")


def upsert_user(user_info: Dict[str, Any]) -> Dict[str, str]:
    sub = user_info.get("sub")
    email = user_info.get("email")
    name = user_info.get("name")
    picture = user_info.get("picture")
    if not sub:
        raise ValueError("Google token is missing 'sub' field.")

    with db_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO users (id, email, name, picture, provider, provider_id, last_login_at)
                VALUES (%s, %s, %s, %s, 'google', %s, CURRENT_TIMESTAMP)
                ON CONFLICT (provider, provider_id) DO UPDATE SET
                    email = EXCLUDED.email,
                    name = EXCLUDED.name,
                    picture = EXCLUDED.picture,
                    last_login_at = CURRENT_TIMESTAMP
                RETURNING id, email, name, picture;
                """,
                (str(uuid.uuid4()), email, name, picture, sub),
            )
            row = cur.fetchone()
            return dict(row)


def get_user_by_id(user_id: str) -> Optional[Dict[str, str]]:
    with db_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT id, email, name, picture FROM users WHERE id = %s;",
                (user_id,),
            )
            row = cur.fetchone()
            return dict(row) if row else None


def list_user_sessions(user_id: str) -> List[Dict[str, Any]]:
    with db_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT thread_id, title, lang, created_at, updated_at
                FROM user_sessions
                WHERE user_id = %s
                ORDER BY updated_at DESC;
                """,
                (user_id,),
            )
            rows = cur.fetchall()
    out = []
    for row in rows:
        item = dict(row)
        for key in ("created_at", "updated_at"):
            if item.get(key) is not None:
                item[key] = item[key].isoformat()
        out.append(item)
    return out


def touch_session(
    thread_id: str,
    user_id: str,
    title: str,
    lang: str = "en",
) -> None:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM user_sessions WHERE thread_id = %s;",
                (thread_id,),
            )
            if cur.fetchone():
                cur.execute(
                    "UPDATE user_sessions SET updated_at = CURRENT_TIMESTAMP WHERE thread_id = %s;",
                    (thread_id,),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO user_sessions (thread_id, user_id, title, lang)
                    VALUES (%s, %s, %s, %s);
                    """,
                    (thread_id, user_id, title, lang),
                )


def delete_session(thread_id: str) -> None:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM conversation_messages WHERE thread_id = %s;", (thread_id,))
            cur.execute("DELETE FROM user_sessions WHERE thread_id = %s;", (thread_id,))


def append_message(thread_id: str, role: str, content: str) -> None:
    if not thread_id or not content:
        return
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO conversation_messages (thread_id, role, content)
                VALUES (%s, %s, %s);
                """,
                (thread_id, role, content),
            )


def get_thread_messages(thread_id: str) -> List[Dict[str, str]]:
    with db_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT role, content
                FROM conversation_messages
                WHERE thread_id = %s
                ORDER BY created_at ASC, id ASC;
                """,
                (thread_id,),
            )
            rows = cur.fetchall()
    # Frontend expects role 'user' | 'system' for assistant
    messages = []
    for row in rows:
        role = row["role"]
        if role == "assistant":
            role = "system"
        messages.append({"role": role, "content": row["content"]})
    return messages


def get_recent_thread_context(thread_id: str, last_n: int = 6) -> str:
    """Format recent turns for optional prompt injection."""
    with db_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT role, content
                FROM conversation_messages
                WHERE thread_id = %s
                ORDER BY created_at DESC, id DESC
                LIMIT %s;
                """,
                (thread_id, last_n),
            )
            rows = list(reversed(cur.fetchall()))
    if not rows:
        return ""
    lines = []
    for row in rows:
        label = "User" if row["role"] == "user" else "Assistant"
        lines.append(f"{label}: {row['content'][:500]}")
    return "\n".join(lines)


def insert_query_feedback(
    *,
    user_id: Optional[str],
    session_id: Optional[str],
    correlation_id: Optional[str],
    rating: int,
    comment: Optional[str] = None,
    reason: Optional[str] = None,
    query_text: Optional[str] = None,
) -> None:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO query_feedback (
                    user_id, session_id, correlation_id, rating, comment, reason, query_text
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s);
                """,
                (user_id, session_id, correlation_id, rating, comment, reason, query_text),
            )


def insert_query_miss(
    *,
    user_id: Optional[str],
    session_id: Optional[str],
    correlation_id: Optional[str],
    query_hash: str,
    confidence: str,
) -> None:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO query_misses (user_id, session_id, correlation_id, query_hash, confidence)
                VALUES (%s, %s, %s, %s, %s);
                """,
                (user_id, session_id, correlation_id, query_hash, confidence),
            )


def insert_query_audit(
    *,
    user_id: Optional[str],
    session_id: Optional[str],
    correlation_id: Optional[str],
    query_hash: str,
    source_doc_ids: List[str],
    intent: Optional[str] = None,
    tenant_id: Optional[str] = None,
    access_tiers: Optional[List[str]] = None,
    plan_profile: Optional[str] = None,
    hybrid_stats: Optional[Dict[str, Any]] = None,
    graph_facts_summary: Optional[str] = None,
    refinement_rounds: Optional[int] = None,
    top_law_ids: Optional[List[str]] = None,
    risk_tags: Optional[List[str]] = None,
) -> None:
    import json as _json
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO query_audit (
                    user_id, session_id, correlation_id, query_hash,
                    source_doc_ids, intent, tenant_id, access_tiers,
                    plan_profile, hybrid_stats, graph_facts_summary,
                    refinement_rounds, top_law_ids, risk_tags
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s);
                """,
                (
                    user_id,
                    session_id,
                    correlation_id,
                    query_hash,
                    source_doc_ids,
                    intent,
                    tenant_id,
                    access_tiers,
                    plan_profile,
                    _json.dumps(hybrid_stats or {}),
                    graph_facts_summary,
                    refinement_rounds,
                    top_law_ids,
                    risk_tags,
                ),
            )
