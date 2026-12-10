"""PostgreSQL bilingual (`arabic` + `english`) FTS lexical search adapter with `as_of_date` pre-filtering."""
from __future__ import annotations

from datetime import date
from typing import Any, Callable, Optional

from law_service.domain import CandidateArticleScore, LexicalSearchPort


class PostgresFtsSearchAdapter(LexicalSearchPort):
    """Bilingual full-text lexical search over `law_article_versions` + `laws` in PostgreSQL."""

    def __init__(
        self,
        connection_factory: Callable[[], Any],
        release_connection: Optional[Callable[[Any], None]] = None,
    ) -> None:
        self._connection_factory = connection_factory
        self._release_connection = release_connection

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
        cleaned = (query or "").strip()
        if not cleaned:
            return []

        clauses: list[str] = [
            "av.status <> 'draft'",
            "l.status::text <> 'draft'",
            """(
                to_tsvector('arabic', coalesce(av.title_ar, '') || ' ' || av.text_ar)
                    @@ plainto_tsquery('arabic', %(q)s)
                OR to_tsvector('english', coalesce(av.title_en, '') || ' ' || coalesce(av.text_en, ''))
                    @@ plainto_tsquery('english', %(q)s)
                OR av.text_ar ILIKE %(qlike)s
                OR coalesce(av.text_en, '') ILIKE %(qlike)s
            )""",
        ]
        params: dict[str, Any] = {
            "q": cleaned,
            "qlike": f"%{cleaned}%",
            "as_of": as_of_date,
            "limit": int(limit),
        }

        if not include_inactive:
            clauses.extend(
                [
                    "av.valid_range @> %(as_of)s::date",
                    "(l.entry_into_force_date IS NULL OR l.entry_into_force_date <= %(as_of)s::date)",
                    "(l.end_of_application_date IS NULL OR %(as_of)s::date < l.end_of_application_date)",
                ]
            )

        if domains:
            clauses.append("(l.scope && %(domains)s::text[] OR l.domain = ANY(%(domains)s::text[]))")
            params["domains"] = [d.strip().lower() for d in domains]

        if entity_id:
            clauses.append("%(entity_id)s = ANY(l.implementing_entities)")
            params["entity_id"] = entity_id.strip().lower()

        sql = f"""
            SELECT
                av.law_id,
                av.article_number,
                av.version,
                (
                    ts_rank_cd(
                        to_tsvector('arabic', coalesce(av.title_ar, '') || ' ' || av.text_ar),
                        plainto_tsquery('arabic', %(q)s)
                    )
                    + ts_rank_cd(
                        to_tsvector('english', coalesce(av.title_en, '') || ' ' || coalesce(av.text_en, '')),
                        plainto_tsquery('english', %(q)s)
                    )
                    + 0.05
                ) AS fts_score
            FROM law_article_versions av
            JOIN laws l ON l.id = av.law_id
            WHERE {" AND ".join(clauses)}
            ORDER BY fts_score DESC
            LIMIT %(limit)s
        """

        conn = self._connection_factory()
        try:
            import psycopg2.extras

            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(sql, params)
                rows = cur.fetchall()
        finally:
            if self._release_connection is not None:
                self._release_connection(conn)
            else:
                conn.close()

        return [
            CandidateArticleScore(
                law_id=str(r["law_id"]),
                article_number=str(r["article_number"]),
                article_version=int(r["version"]),
                score=float(r["fts_score"]),
            )
            for r in rows
        ]
