"""SQLite FTS5 lexical search adapter with strict temporal `as_of_date` pre-filtering."""
from __future__ import annotations

import re
from datetime import date
from typing import Callable, Optional

from law_service.domain import CandidateArticleScore, LexicalSearchPort
from law_service.infrastructure.persistence.uow import SqliteUnitOfWork

_WORD_TOKEN_RE = re.compile(r"[\w\u0600-\u06FF]+", re.UNICODE)
_FTS5_RESERVED = frozenset({"and", "or", "not", "near"})


def build_safe_fts5_match_expr(query: str) -> str:
    """Convert arbitrary user text into a safe FTS5 boolean OR expression."""
    tokens: list[str] = []
    for m in _WORD_TOKEN_RE.finditer(query or ""):
        tok = m.group(0).strip()
        if len(tok) >= 2 and tok.lower() not in _FTS5_RESERVED:
            tokens.append(f'"{tok}"')
    return " OR ".join(dict.fromkeys(tokens))


class SqliteFtsSearchAdapter(LexicalSearchPort):
    """Bilingual Arabic/English BM25 lexical search backed by SQLite FTS5."""

    def __init__(self, uow_factory: Callable[[], SqliteUnitOfWork]) -> None:
        self._uow_factory = uow_factory

    def search_articles(
        self,
        query: str,
        *,
        as_of_date: date,
        domains: tuple[str, ...] = (),
        entity_id: Optional[str] = None,
        include_inactive: bool = False,
        limit: int = 20,
    ) -> list[CandidateArticleScore]:
        match_expr = build_safe_fts5_match_expr(query)
        if not match_expr:
            return []

        as_of_iso = as_of_date.isoformat()
        clauses: list[str] = [
            "law_article_versions_fts MATCH ?",
            "av.status <> 'draft'",
            "l.status <> 'draft'",
        ]
        params: list[object] = [match_expr]

        if not include_inactive:
            clauses.extend(
                [
                    "av.effective_from <= ?",
                    "(av.effective_to IS NULL OR ? < av.effective_to)",
                    "l.entry_into_force_date <= ?",
                    "(l.end_of_application_date IS NULL OR ? < l.end_of_application_date)",
                    "NOT (l.status = 'cancelled' AND l.end_of_application_date IS NULL)",
                ]
            )
            params.extend([as_of_iso, as_of_iso, as_of_iso, as_of_iso])

        if domains:
            placeholders = ", ".join("?" for _ in domains)
            clauses.append(
                f"EXISTS (SELECT 1 FROM json_each(l.domains_json) jd WHERE jd.value IN ({placeholders}))"
            )
            params.extend(d.strip().lower() for d in domains)

        if entity_id:
            clauses.append(
                "EXISTS (SELECT 1 FROM json_each(l.implementing_entities) je WHERE je.value = ?)"
            )
            params.append(entity_id.strip().lower())

        sql = f"""
            SELECT
                av.law_id,
                av.article_number,
                av.version,
                (-bm25(law_article_versions_fts, 0.0, 0.0, 0.0, 2.0, 2.0, 1.2, 1.0)) AS bm25_score
            FROM law_article_versions_fts
            JOIN law_article_versions av ON av.rowid = law_article_versions_fts.rowid
            JOIN laws l ON l.id = av.law_id
            WHERE {" AND ".join(clauses)}
            ORDER BY bm25_score DESC
            LIMIT ?
        """
        params.append(int(limit))

        with self._uow_factory() as uow:
            rows = uow.connection.execute(sql, tuple(params)).fetchall()

        return [
            CandidateArticleScore(
                law_id=str(r["law_id"]),
                article_number=str(r["article_number"]),
                article_version=int(r["version"]),
                score=float(r["bm25_score"]),
            )
            for r in rows
        ]
