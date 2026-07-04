# backend/app/rag/query_rewrite.py
"""Colloquial / informal legal questions → formal search query (Arabic or English)."""

import json
import re
from dataclasses import dataclass

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.llm import get_llm
from app.rag.query_normalize import normalize_query

_REWRITE_SYSTEM = """You rewrite user questions into formal legal search queries for Syrian legislation retrieval.
Rules:
- Output ONLY valid JSON, no markdown fences.
- Preserve the user's language (Arabic stays Arabic, English stays English).
- Expand colloquial Arabic (عامية) into formal legal terms where helpful.
- Extract a law hint (such as the core subject name, e.g. "المناطق الحرة" or "Free Zones") even when no specific law number/year is explicitly named.
- Do NOT answer the legal question.

JSON schema:
{"search_query": "<formal retrieval query>", "law_hint": "<law title, subject, or Law N/YYYY or null>", "language": "ar"|"en"}"""

_JSON_RE = re.compile(r"\{[\s\S]*\}")


@dataclass
class RewrittenQuery:
    original: str
    search_query: str
    law_hint: str | None
    language: str


def rewrite_query(query: str, lang: str = "en") -> RewrittenQuery:
    """Rewrite for retrieval; falls back to the original query on any failure."""
    query = normalize_query(query)
    fallback = RewrittenQuery(original=query, search_query=query, law_hint=None, language=lang)
    if not query.strip() or len(query.strip()) < 3:
        return fallback
    try:
        llm = get_llm(temperature=0.0)
        response = llm.invoke([
            SystemMessage(content=_REWRITE_SYSTEM),
            HumanMessage(content=f"User language hint: {lang}\nQuestion: {query}"),
        ])
        raw = (response.content or "").strip()
        match = _JSON_RE.search(raw)
        if not match:
            return fallback
        data = json.loads(match.group())
        search = (data.get("search_query") or query).strip()
        hint = data.get("law_hint")
        law_hint = str(hint).strip() if hint else None
        language = data.get("language") or lang
        if language not in ("ar", "en"):
            language = lang
        # Allow cross-language rewrites to support bilingual retrieval against Arabic-only text.
        print(f">>> [RAG REWRITE] '{query[:50]}' → '{search[:60]}' hint={law_hint}")
        return RewrittenQuery(
            original=query,
            search_query=search or query,
            law_hint=law_hint,
            language=language,
        )
    except Exception as e:
        print(f">>> [RAG REWRITE] Skipped ({e})")
        return fallback
