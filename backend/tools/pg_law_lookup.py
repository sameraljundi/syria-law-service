"""
pg_law_lookup.py — queries laws table in Postgres (sovereign_legal_db).
Schema:
  laws(id, law_number, title_ar, title_en, year, status, issuer_type,
       scope TEXT[], summary_en, full_text_url, updated_at)
"""
from __future__ import annotations
import logging
import os
import re
from typing import Dict, List, Optional, Tuple

import psycopg2
import psycopg2.extras

from tools.schema_config import pg_fts_fields

logger = logging.getLogger(__name__)

_LAW_REF_RE = re.compile(
    r"(?:"
    r"(?:law|decree|legislative\s+decree|legislation|investment\s+law|قانون|مرسوم|قرار|القانون)\s*[#№]?\s*(\d+)\s*(?:/|لعام|\s+of\s+|\s*[/\\]\s*)?\s*(\d{4})"
    r"|(?:LAW|DECREE)-(\d+)-(\d{4})"
    r")",
    re.I,
)
_AR_LAW_NUM_RE = re.compile(r"(?:قانون|القانون)\s*[#№]?\s*(\d+)")


def _fts_clause() -> str:
    fields = pg_fts_fields()
    parts = []
    for field in fields:
        if field in ("title_ar",):
            parts.append(f"to_tsvector('arabic', {field}) @@ plainto_tsquery('arabic', %(q)s)")
        elif field in ("title_en", "summary_en"):
            parts.append(f"to_tsvector('english', coalesce({field}, '')) @@ plainto_tsquery('english', %(q)s)")
        elif field == "keywords":
            parts.append(
                "EXISTS (SELECT 1 FROM jsonb_array_elements_text(coalesce(keywords, '[]'::jsonb)) kw "
                "WHERE kw ILIKE %(qlike)s)"
            )
    if not parts:
        parts = [
            "to_tsvector('arabic', title_ar) @@ plainto_tsquery('arabic', %(q)s)",
            "to_tsvector('english', coalesce(title_en, '')) @@ plainto_tsquery('english', %(q)s)",
        ]
    return " OR ".join(parts)

_POSTGRES_URL = os.getenv("POSTGRES_URL")


def _serialize_row(row: Dict) -> Dict:
    out = dict(row)
    for key, val in out.items():
        if hasattr(val, "isoformat"):
            out[key] = val.isoformat()
    return out


def _get_conn():
    if not _POSTGRES_URL:
        raise RuntimeError("POSTGRES_URL environment variable is not set")
    return psycopg2.connect(_POSTGRES_URL)


def _law_ref_pairs(query: str) -> List[Tuple[str, Optional[str]]]:
    """Extract (law_number, year) pairs; year may be None for Arabic-only refs."""
    refs: List[Tuple[str, Optional[str]]] = []
    seen: set[str] = set()
    for m in _LAW_REF_RE.finditer(query or ""):
        num = m.group(1) or m.group(3)
        year = m.group(2) or m.group(4)
        if num and f"{num}/{year or ''}" not in seen:
            seen.add(f"{num}/{year or ''}")
            refs.append((num, year))
    for m in _AR_LAW_NUM_RE.finditer(query or ""):
        num = m.group(1)
        if num and f"{num}/" not in seen:
            seen.add(f"{num}/")
            refs.append((num, None))
    return refs


def _structured_match_clauses(query: str) -> tuple[str, Dict]:
    """Build extra WHERE fragments from manifest alias + law-number patterns."""
    parts: List[str] = []
    params: Dict = {}

    try:
        from tools.alias_resolver import resolve_canonical_id

        cid = resolve_canonical_id(query)
        if cid:
            parts.append("(id = %(cid)s OR canonical_id = %(cid)s)")
            params["cid"] = cid
    except Exception as e:
        logger.debug("alias_resolver skipped: %s", e)

    for i, (num, year) in enumerate(_law_ref_pairs(query)):
        key = f"ln{i}"
        if year:
            params[key] = f"%{num}/{year}%"
        else:
            params[key] = f"Law {num}/%"
        parts.append(f"law_number ILIKE %({key})s")

    if not parts:
        return "", {}
    return " OR ".join(parts), params


def search_laws(
    query: str,
    scope: Optional[List[str]] = None,
    limit: int = 10,
) -> List[Dict]:
    structured_sql, structured_params = _structured_match_clauses(query)
    match_parts = [
        f"({_fts_clause()})",
        "law_number ILIKE %(qlike)s",
        "id ILIKE %(qlike)s",
        "canonical_id ILIKE %(qlike)s",
    ]
    if structured_sql:
        match_parts.append(f"({structured_sql})")

    sql = f"""
        SELECT id,
               law_number          AS number,
               title_ar,
               title_en,
               year,
               status,
               issuer_type,
               scope,
               summary_en,
               full_text_url,
               updated_at::date    AS last_updated
        FROM   laws
        WHERE  ({" OR ".join(match_parts)})
    """
    params: Dict = {"q": query, "qlike": f"%{query}%", **structured_params}

    if scope:
        sql += " AND scope && %(scope)s::text[]"
        params["scope"] = scope

    sql += " ORDER BY year DESC LIMIT %(limit)s"
    params["limit"] = limit

    try:
        conn = _get_conn()
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
        conn.close()
        return [_serialize_row(dict(r)) for r in rows]
    except Exception as e:
        logger.error("pg_law_lookup.search_laws failed: %s", e)
        return [{"error": str(e), "note": "Postgres law lookup failed"}]


def get_law_by_id(law_id: str) -> Optional[Dict]:
    sql = """
        SELECT id,
               law_number       AS number,
               title_ar, title_en, year, status, issuer_type,
               scope, summary_en, full_text_url,
               updated_at::date AS last_updated
        FROM   laws
        WHERE  id = %s
    """
    try:
        conn = _get_conn()
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, (law_id,))
            row = cur.fetchone()
        conn.close()
        return _serialize_row(dict(row)) if row else None
    except Exception as e:
        logger.error("pg_law_lookup.get_law_by_id(%s) failed: %s", law_id, e)
        return {"error": str(e)}
