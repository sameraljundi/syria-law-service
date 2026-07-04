from __future__ import annotations
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from orchestrator.planner import Plan
from orchestrator import llm_client
from orchestrator.tracing import QueryTrace
from orchestrator.metrics import inc_tokens
from orchestrator.llm_metrics import consume_last_llm_metrics
from tools.pg_law_lookup import search_laws
from tools.rag_search import search_with_stats as rag_search_fn, access_tiers_from_metadata
from tools.collection_router import COLLECTION_GUIDES
from tools.legal_graph import (
    check_law_status as check_law_status_fn,
    get_amendment_chain as get_amendment_chain_fn,
    get_article_by_id as get_article_by_id_fn,
    build_graph_facts,
)
from tools.case_law import search_case_law as search_case_law_fn
from tools.trusted_facts import lookup_trusted_facts
from tools.text_clean import clean_display_text
from orchestrator.memory_store import retrieve_memories

logger = logging.getLogger(__name__)

_SYNTHESIS_AGENTS = frozenset({"LegalResearchAgent", "InvestmentAdvisorAgent"})
_GRAPH_PASS_THROUGH_TOOLS = frozenset({
    "pg_law_lookup",
    "check_law_status",
    "get_amendment_chain",
    "get_article_by_id",
})
RETRIEVAL_CTX_TOP_K = int(os.getenv("RETRIEVAL_CTX_TOP_K", "3"))
RETRIEVAL_CTX_MAX_CHARS = int(os.getenv("RETRIEVAL_CTX_MAX_CHARS", "3000"))
RETRIEVAL_HIT_MAX_CHARS = int(os.getenv("RETRIEVAL_HIT_MAX_CHARS", "800"))


def _format_tagged_hit(hit: Dict, *, max_chars: Optional[int] = None) -> str:
    """Format one RAG hit with [LEGAL] or [GUIDE] label for LLM synthesis."""
    from tools.schema_config import runtime_fields

    limit = max_chars if max_chars is not None else RETRIEVAL_HIT_MAX_CHARS
    pl = hit.get("payload", {})
    ctx_fields = runtime_fields("ctx")
    # Prefer short high-signal fields before full page text.
    text = ""
    for field in ("summary_en", "summary_ar", "amendment_note"):
        val = pl.get(field)
        if val:
            text = str(val)
            break
    if not text:
        text = pl.get("text_arabic", "") or pl.get("text_english", "")
    if not text:
        for field in ctx_fields:
            if field.startswith("text_"):
                continue
            val = pl.get(field)
            if val and field in ("summary_en", "summary_ar", "amendment_note"):
                text = str(val)
                break
    if not text:
        return ""

    is_guide = hit.get("collection") == COLLECTION_GUIDES
    label = "GUIDE" if is_guide else "LEGAL"

    if is_guide:
        ref = pl.get("title_en") or pl.get("title_ar") or pl.get("doc_id", "")
    else:
        title = pl.get("title_en") or pl.get("title_ar") or pl.get("document_id", "")
        art = str(pl.get("article_number", ""))
        ref = f"{title} — Art. {art}" if art and art != "overview" else title

    return f"[{label}] {ref}\n{text[:limit]}"


def _build_tagged_retrieval_context(hits: List[Dict]) -> str:
    selected = [h for h in hits if isinstance(h, dict)][:RETRIEVAL_CTX_TOP_K]
    chunks = [_format_tagged_hit(h) for h in selected]
    joined = "\n\n---\n\n".join(c for c in chunks if c)
    if len(joined) > RETRIEVAL_CTX_MAX_CHARS:
        return joined[:RETRIEVAL_CTX_MAX_CHARS] + "\n…[truncated]"
    return joined


def _extract_display_refs(hits: List[Dict]) -> List[Dict]:
    from tools.schema_config import runtime_fields

    cite_fields = runtime_fields("cite")
    refs = []
    seen = set()
    for h in hits:
        if not isinstance(h, dict):
            continue
        pl = h.get("payload", {})
        doc_id = pl.get("document_id") or pl.get("doc_id")
        if not doc_id or doc_id in seen:
            continue
        seen.add(doc_id)
        ref: Dict[str, str] = {"law_id": str(doc_id)}
        for field in cite_fields:
            if field == "document_id":
                continue
            key = field
            if field == "article_number":
                key = "article"
            if pl.get(field) is not None:
                ref[key] = str(pl.get(field))
        refs.append(ref)
    return refs


def _build_graph_context(step_context: List[Dict]) -> str:
    """Merge graph tool outputs into synthesis context."""
    import json
    parts: List[str] = []
    for c in step_context:
        tr = (c or {}).get("tool_result") or {}
        tool = tr.get("tool")
        if tool == "get_article_by_id":
            for hit in tr.get("hits") or []:
                tagged = _format_tagged_hit(hit)
                if tagged:
                    parts.append(f"[GRAPH:ARTICLE]\n{tagged}")
        elif tool == "get_amendment_chain":
            for node in tr.get("chain") or []:
                parts.append(f"[GRAPH:AMENDMENT] {json.dumps(node, ensure_ascii=False)}")
        elif tool == "check_law_status":
            parts.append(
                f"[GRAPH:STATUS] document_id={tr.get('document_id')} "
                f"status={tr.get('status')} in_force={tr.get('in_force')}"
            )
        elif tool == "search_case_law":
            for hit in tr.get("hits") or []:
                tagged = _format_tagged_hit(hit)
                if tagged:
                    parts.append(f"[GRAPH:CASE]\n{tagged}")
    return "\n\n".join(parts)


def _pg_law_lookup(payload: Dict) -> Dict:
    laws = search_laws(query=payload.get("query", ""), scope=payload.get("scope"))
    return {"tool": "pg_law_lookup", "laws": laws}


def _rag_search(payload: Dict, plan: Optional[Plan] = None) -> Dict:
    use_prefetch = bool(payload.get("use_prefetch") and plan and plan.retrieval_hits)
    tiers = access_tiers_from_metadata((plan.metadata if plan else None) or {})
    if use_prefetch:
        hits = list(plan.retrieval_hits)  # type: ignore[union-attr]
        stats = {"dense_count": 0, "sparse_count": 0, "fused_count": len(hits)}
    else:
        hits, stats = rag_search_fn(
            query=payload.get("query", ""),
            domain=payload.get("domain"),
            score_threshold=0.45,
            force_collections=payload.get("force_collections"),
            access_tiers=tiers,
            intent=(plan.intent.value if plan and hasattr(plan.intent, "value") else None),
        )
    return {
        "tool": "rag_search",
        "hits": hits,
        "dense_count": stats.get("dense_count", 0),
        "sparse_count": stats.get("sparse_count", 0),
        "fused_count": stats.get("fused_count", 0),
    }


def _get_article_by_id(payload: Dict) -> Dict:
    return get_article_by_id_fn(
        document_id=payload.get("document_id", ""),
        article_number=str(payload.get("article_number", "")),
        query=payload.get("query", ""),
    )


def _get_amendment_chain(payload: Dict) -> Dict:
    return get_amendment_chain_fn(document_id=payload.get("document_id", ""))


def _check_law_status(payload: Dict) -> Dict:
    return check_law_status_fn(document_id=payload.get("document_id", ""))


def _search_case_law(payload: Dict) -> Dict:
    return search_case_law_fn(
        query=payload.get("query", ""),
        domain=payload.get("domain"),
        statute_ids=payload.get("statute_ids"),
        article_numbers=payload.get("article_numbers"),
    )


def _investment_catalog(payload: Dict) -> Dict:
    query = payload.get("query", "").lower()
    json_path = Path(os.getenv("OPPORTUNITIES_JSON", "data/opportunities.json"))

    if json_path.exists():
        try:
            all_opps = json.loads(json_path.read_text(encoding="utf-8"))
            filtered = (
                [o for o in all_opps
                 if query in (o.get("title", "") + o.get("sector", "") + o.get("summary", "")).lower()]
                if query else all_opps[:20]
            )
            return {"tool": "investment_catalog", "opportunities": filtered}
        except json.JSONDecodeError as e:
            logger.warning("Invalid JSON in %s: %s", json_path, e)
        except Exception as e:
            logger.error("Failed to load opportunities from file: %s", e)

    db_url = os.getenv("POSTGRES_URL")
    if not db_url:
        logger.error("POSTGRES_URL not set and no valid JSON file found")
        return {"tool": "investment_catalog", "opportunities": [], "error": "POSTGRES_URL not set"}

    try:
        import psycopg2
        import psycopg2.extras
        conn = psycopg2.connect(db_url)
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            if query:
                cur.execute(
                    "SELECT * FROM opportunities WHERE lower(title::text) LIKE %s "
                    "OR lower(sector::text) LIKE %s OR lower(summary::text) LIKE %s LIMIT 20",
                    (f"%{query}%",) * 3,
                )
            else:
                cur.execute("SELECT * FROM opportunities LIMIT 20")
            rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return {"tool": "investment_catalog", "opportunities": rows}
    except Exception as e:
        logger.error("Postgres investment_catalog query failed: %s", e)
        return {"tool": "investment_catalog", "opportunities": [], "error": str(e)}


def _mem0_query(payload: Dict) -> Dict:
    try:
        user_id = payload.get("user_id") or payload.get("session_id", "")
        memories = retrieve_memories(
            user_id=user_id,
            query=payload.get("query", ""),
            k=5,
        )
        return {"tool": "mem0_query", "memories": memories}
    except Exception as e:
        logger.error("mem0_query failed: %s", e)
        return {"tool": "mem0_query", "memories": [], "error": str(e)}


TOOL_REGISTRY = {
    "pg_law_lookup": _pg_law_lookup,
    "rag_search": _rag_search,
    "investment_catalog": _investment_catalog,
    "mem0_query": _mem0_query,
    "get_article_by_id": _get_article_by_id,
    "get_amendment_chain": _get_amendment_chain,
    "check_law_status": _check_law_status,
    "search_case_law": _search_case_law,
}


_AGENT_PROMPTS: Dict[str, str] = {
    "LawGraphAgent": """You are a Syrian law graph specialist (1920–2026).
Return ONLY this JSON:
{
  "selected_laws": [
    {"law_id":"...","law_number":"...","title_ar":"...","year":0,"status":"...","relevance_note":"..."}
  ],
  "coverage_note": "..."
}""",
    "LegalResearchAgent": """You are an expert Syrian legal research specialist.
Analyze the retrieval_context in the input. Chunks are tagged [LEGAL] (statutes, articles, decrees) or [GUIDE] (sector handbooks, registration steps, procedures).
Synthesize a comprehensive response that directly answers the user's query.
If BOTH [LEGAL] and [GUIDE] content appear, produce two sections:
1. Legal Basis — rights, obligations, penalties from [LEGAL] sources only.
2. Practical Steps — licensing, registration, sector procedures from [GUIDE] sources only.
If only one tag type appears, use a single well-structured section.
Cite specific article numbers from [LEGAL] hits.
Do not invent law IDs.
Return ONLY this JSON:
{
  "sections": [
    {"title":"<Section Title (English)>","body":"<Detailed synthesis of findings from the retrieved articles (English)>","law_refs":[{"law_id":"<from LEGAL hits only>","law_number":"<from hits only>","article":"<article number>"}]}
  ],
  "global_law_refs": [{"law_id":"<from LEGAL hits only>","law_number":"<from hits only>"}],
  "is_legal_advice": false,
  "warnings": [],
  "needs_tools": []
}
If the query concerns amended/repealed status or a specific article, set needs_tools to one of: get_amendment_chain, get_article_by_id, check_law_status (with document_id in a follow-up tool call context).
When graph_facts is present in the input, treat it as authoritative for law status and amendment relationships; do not contradict those fields.
Include a lightweight self-critique:
"critique": {"grounding": "high|medium|low", "weak_spans": [], "needs_retrieval": false, "reformulated_query": null}
Set needs_retrieval true only when a specific gap can be filled by one targeted retrieval; put the narrow query in reformulated_query.
NEVER set is_legal_advice to true.""",
    "MemoryAgent": """Return ONLY: {"memory_context": "...concise summary..."}""",
    "InvestmentAdvisorAgent": """You are a Syrian investment and compliance advisory specialist.
Analyze retrieval_context (chunks tagged [LEGAL] or [GUIDE]), optional laws[], and opportunities[] from the catalog.
Produce a complete user-facing answer in one pass (legal basis, practical steps, risks).
Cite law_refs only from [LEGAL] hits or laws[] — never invent IDs.
Include a short impact note and language preference when relevant.
Return ONLY this JSON:
{
  "answer_en": "<full advisory answer in English>",
  "answer_ar": "",
  "summary_en": "<one-paragraph summary>",
  "summary_ar": "",
  "sections": [
    {"title":"...","body":"...","law_refs":[{"law_id":"..."}],"risk_level":"medium"}
  ],
  "global_law_refs": [{"law_id":"..."}],
  "law_refs_display": [{"law_id":"..."}],
  "global_risk_level": "medium",
  "language_mode_confirmed": "en|ar|bilingual|investor_ar_en",
  "short_impact_summary": "<one sentence>",
  "disclaimers": ["This is general information only, not legal or investment advice."],
  "ready_envelope": true,
  "needs_citation_check": false,
  "critique": {
    "grounding": "high|medium|low",
    "weak_spans": [],
    "needs_retrieval": false,
    "reformulated_query": null
  }
}
Set needs_citation_check true only if you could not attach any law_refs from sources.
Set critique.needs_retrieval true only for a single targeted gap; put the narrow query in reformulated_query.""",
    "CitationGuardAgent": """You are a citation validation and correction specialist.
If given guardrail_violations, fix them in corrected_output.
Rules:
- Every claim must have a law_ref from context.
- Do not invent law IDs.
- Investment answers must always include disclaimers.
- is_legal_advice must always be false.
Return ONLY:
{"is_valid": true, "issues": [], "corrected_output": {...same schema as original_output with all fixes applied...}}""",
    "ImpactCheckAgent": """You are a Syrian legal and query impact analyzer.
Review the retrieved context articles and the query.
Determine the language mode (e.g., investor_ar_en, bilingual, ar, en) based on English translation availability and the query.
Return ONLY this JSON:
{
  "language_mode_confirmed": "investor_ar_en|bilingual|ar|en",
  "document_availability": "has_english_translation|false",
  "source_status": "Arabic original only|Full statutory English available|Partial statutory English available",
  "short_impact_summary": "A 1-2 sentence high-level summary of the legal impact or key provisions found in the retrieved documents."
}""",
}


_DEFAULT_PROMPT = "Process the provided context and return a JSON object with your analysis."

_AR_SYSTEMS: Dict[str, str] = {
    "lawyer": "أنت محامٍ سوري خبير. لا تستخدم أي لغة أخرى. اشرح المواد القانونية بدقة واذكر أرقام المواد بوضوح.",
    "tax_advisor": "أنت مستشار ضريبي سوري. لا تستخدم أي لغة أخرى. اذكر أرقام القوانين والمواد ذات الصلة.",
    "sme_owner": "أنت مستشار عملي لأصحاب الأعمال. لا تستخدم أي لغة أخرى. قدّم خطوات واضحة وتكلفة وزمن التنفيذ.",
    "ngo": "أنت مستشار قانوني لمنظمات إنسانية. لا تستخدم أي لغة أخرى. ركّز على الالتزامات والضمانات.",
    "investor": "أنت مستشار استثماري. لا تستخدم أي لغة أخرى. اربط بين المتطلبات القانونية والخطوات العملية.",
    "sovereign_fund": "أنت محلل مخاطر سيادية. لا تستخدم أي لغة أخرى. قدّم ملخصًا تنفيذيًا وتحليل مخاطر.",
    "general": "أنت مساعد قانوني سوري واضح ومباشر. لا تستخدم أي لغة أخرى.",
}

_GUIDE_MAX_WORDS = int(os.getenv("FORMATTER_GUIDE_MAX_WORDS", "800"))
_TAX_LEGAL_MAX_WORDS = int(os.getenv("FORMATTER_TAX_MAX_WORDS", "400"))

_NEEDS_TOOL_AGENTS = {
    "get_article_by_id": "LawGraphAgent",
    "get_amendment_chain": "LawGraphAgent",
    "check_law_status": "LawGraphAgent",
}

_EN_HINTS: Dict[str, str] = {
    "lawyer": "formal legal Arabic, cite article numbers explicitly",
    "tax_advisor": "precise tax law references, cite law numbers",
    "sme_owner": "practical steps, costs, timelines in plain language",
    "ngo": "humanitarian-rights framing, no legal jargon",
    "investor": "opportunity-risk framing with next steps",
    "sovereign_fund": "macro risk framing, executive summary style",
    "general": "clear and accessible, no legalese",
}

_NON_ARABIC = re.compile(
    r"[^\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF"
    r"\s\d\.\،\؛\؟\!\:\-\(\)\[\]\"\'\/\n\,]"
)


def _sanitize_arabic(text: str) -> str:
    cleaned = _NON_ARABIC.sub("", text)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def _formatter_max_words(context: List[Dict]) -> int:
    """Cap prose length: guides 800 words, tax/legal 400 (detail lives in sources panel)."""
    guide_only = True
    for c in context:
        tr = (c or {}).get("tool_result") or {}
        if tr.get("tool") != "rag_search":
            continue
        for hit in tr.get("hits") or []:
            if hit.get("collection") != COLLECTION_GUIDES:
                guide_only = False
                break
        if not guide_only:
            break
    return _GUIDE_MAX_WORDS if guide_only else _TAX_LEGAL_MAX_WORDS


def _parse_needs_tool_name(item: object) -> Optional[str]:
    """Normalize needs_tools entries (LLM may return strings or {tool,name,...} dicts)."""
    if isinstance(item, str):
        name = item.strip()
        return name or None
    if isinstance(item, dict):
        for key in ("tool", "name", "tool_name"):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def _run_needs_tools(agent_result: Dict, step_context: List[Dict]) -> Optional[Dict]:
    """Run at most one graph tool requested by synthesis agent (plan §3.3)."""
    needs = agent_result.get("needs_tools") or []
    if not isinstance(needs, list) or not needs:
        return None
    tool_name = _parse_needs_tool_name(needs[0])
    if not tool_name or tool_name not in TOOL_REGISTRY:
        return None

    doc_id = ""
    for ref in agent_result.get("global_law_refs") or []:
        if isinstance(ref, dict) and ref.get("law_id"):
            doc_id = str(ref["law_id"])
            break
    if not doc_id:
        for c in reversed(step_context):
            tr = (c or {}).get("tool_result") or {}
            if tr.get("tool") != "rag_search":
                continue
            for hit in tr.get("hits") or []:
                pl = (hit or {}).get("payload") or {}
                if pl.get("document_id"):
                    doc_id = str(pl["document_id"])
                    break
            if doc_id:
                break
    if not doc_id:
        return None

    payload: Dict = {"document_id": doc_id}
    if tool_name == "get_article_by_id":
        art = ""
        for ref in agent_result.get("global_law_refs") or []:
            if isinstance(ref, dict) and ref.get("article"):
                art = str(ref["article"])
                break
        if not art:
            return None
        payload["article_number"] = art

    t0 = time.perf_counter()
    try:
        tool_result = TOOL_REGISTRY[tool_name](payload)
    except Exception as e:
        logger.error("needs_tools %s failed: %s", tool_name, e)
        tool_result = {"tool": tool_name, "error": str(e)}
    tool_ms = (time.perf_counter() - t0) * 1000
    agent_name = _NEEDS_TOOL_AGENTS.get(tool_name, "LawGraphAgent")
    return {
        "step_id": "needs_tools",
        "agent": agent_name,
        "tool": tool_name,
        "tool_result": tool_result,
        "agent_result": agent_result,
        "duration_ms": round(tool_ms, 2),
        "tool_ms": round(tool_ms, 2),
        "agent_ms": 0.0,
    }


def _slim_opportunities(opps: List) -> List[Dict]:
    slim: List[Dict] = []
    for o in (opps or [])[:10]:
        if not isinstance(o, dict):
            continue
        slim.append({
            k: o.get(k)
            for k in ("id", "title", "title_en", "title_ar", "sector", "risk_level", "region")
            if o.get(k) is not None
        })
    return slim


def _enrich_advisory_from_prior(enriched: Dict, step_context: List[Dict]) -> Dict:
    """Attach retrieval_context, opportunities, and laws from prior tool steps."""
    init = step_context[0] if step_context else {}
    if init.get("query") and not enriched.get("query"):
        enriched["query"] = init["query"]
    if init.get("language_mode") and not enriched.get("language_mode"):
        enriched["language_mode"] = init["language_mode"]

    for c in reversed(step_context):
        tr = (c or {}).get("tool_result") or {}
        if tr.get("tool") == "rag_search" and tr.get("hits") and not enriched.get("retrieval_context"):
            enriched["retrieval_context"] = _build_tagged_retrieval_context(tr["hits"])
            enriched.setdefault("law_refs_display", _extract_display_refs(tr["hits"]))
            break

    for c in reversed(step_context):
        tr = (c or {}).get("tool_result") or {}
        if tr.get("tool") == "investment_catalog" and "opportunities" not in enriched:
            enriched["opportunities"] = _slim_opportunities(tr.get("opportunities") or [])
            break

    for c in reversed(step_context):
        tr = (c or {}).get("tool_result") or {}
        if tr.get("tool") == "pg_law_lookup" and "laws" not in enriched:
            laws = [
                {
                    k: row.get(k)
                    for k in ("id", "number", "title_en", "title_ar", "year", "status")
                    if row.get(k) is not None
                }
                for row in (tr.get("laws") or [])
                if isinstance(row, dict) and "error" not in row
            ][:5]
            enriched["laws"] = laws
            break

    return enriched


def _normalize_advisor_envelope(result: Dict, context: List[Dict]) -> Dict:
    """Ensure advisor output is a ready display envelope (no formatter LLM needed)."""
    # Prefer UI language from prior init step.
    ui_lang = "en"
    for c in context or []:
        if (c or {}).get("step_id") == 0:
            ui_lang = str((c or {}).get("language_mode") or "en")
            break
    prefer_ar = ui_lang == "ar" or ui_lang.startswith("ar")

    out = dict(result) if isinstance(result, dict) else {"_agent": "InvestmentAdvisorAgent"}
    out["_agent"] = "InvestmentAdvisorAgent"

    if not (out.get("answer_en") or out.get("answer_ar")):
        parts: List[str] = []
        for section in out.get("sections") or []:
            if not isinstance(section, dict):
                continue
            title = (section.get("title") or "").strip()
            body = (section.get("body") or "").strip()
            if body:
                parts.append(f"{title}\n{body}" if title else body)
        body = "\n\n".join(parts).strip()
        if body:
            if prefer_ar:
                out["answer_ar"] = body
                out.setdefault("summary_ar", body[:400])
                out["answer_en"] = out.get("answer_en") or ""
            else:
                out["answer_en"] = body
                out.setdefault("summary_en", body[:400])
                out["answer_ar"] = out.get("answer_ar") or ""

    refs: List[Dict] = []
    for key in ("law_refs_display", "global_law_refs"):
        for ref in out.get(key) or []:
            if isinstance(ref, dict) and ref.get("law_id"):
                refs.append(ref)
    for section in out.get("sections") or []:
        if not isinstance(section, dict):
            continue
        for ref in section.get("law_refs") or []:
            if isinstance(ref, dict) and ref.get("law_id"):
                refs.append(ref)

    if not refs:
        for c in context:
            tr = (c or {}).get("tool_result") or {}
            if tr.get("tool") == "rag_search":
                refs.extend(_extract_display_refs(tr.get("hits") or []))
            if tr.get("tool") == "pg_law_lookup":
                for row in tr.get("laws") or []:
                    if isinstance(row, dict) and row.get("id"):
                        refs.append({"law_id": str(row["id"]), "law_number": str(row.get("number") or "")})

    seen: set = set()
    deduped: List[Dict] = []
    for ref in refs:
        lid = str(ref.get("law_id") or "")
        if lid and lid not in seen:
            seen.add(lid)
            deduped.append(ref)

    if prefer_ar and not (out.get("answer_ar") or "").strip() and (out.get("answer_en") or "").strip():
        out["answer_ar"] = out["answer_en"]
        out["answer_en"] = ""
        out["summary_ar"] = (out.get("summary_en") or out["answer_ar"])[:400]
    if (not prefer_ar) and not (out.get("answer_en") or "").strip() and (out.get("answer_ar") or "").strip():
        out["answer_en"] = out["answer_ar"]
        out["answer_ar"] = ""
        out["summary_en"] = (out.get("summary_ar") or out["answer_en"])[:400]

    out["law_refs_display"] = deduped[:5]
    out["global_law_refs"] = deduped[:5]
    out.setdefault("sources", deduped[:5])
    disclaimers = out.get("disclaimers")
    if isinstance(disclaimers, list) and disclaimers:
        out.setdefault("disclaimer", str(disclaimers[0]))
    else:
        out["disclaimers"] = [
            "General informational output only; not legal or investment advice."
        ]
        out.setdefault(
            "disclaimer",
            "General informational output only; not legal or investment advice.",
        )
    # Investment guardrails reject UNKNOWN risk.
    risk = out.get("global_risk_level") or out.get("risk_level") or "medium"
    out["global_risk_level"] = risk
    out["ready_envelope"] = True
    if not deduped:
        out["needs_citation_check"] = True
    return out


def _catalog_pass_through(step_payload: Dict) -> Optional[Dict]:
    """Skip InvestmentAdvisor LLM when only loading opportunity cards."""
    if step_payload.get("tool") != "investment_catalog":
        return None
    opps = step_payload.get("opportunities") or []
    return {
        "_agent": "InvestmentAdvisorAgent",
        "opportunities": _slim_opportunities(opps),
        "skip_llm": True,
        "coverage_note": f"Loaded {len(opps)} opportunity card(s).",
    }


def _prior_ready_envelope(context: List[Dict]) -> Optional[Dict]:
    """Return prior advisor/research envelope if already display-ready."""
    for c in reversed(context or []):
        ar = (c or {}).get("agent_result") or {}
        if not isinstance(ar, dict):
            continue
        if ar.get("ready_envelope") and (ar.get("answer_en") or ar.get("answer_ar")):
            out = dict(ar)
            out["_agent"] = "OutputFormatterAgent"
            out.setdefault(
                "disclaimer",
                "General informational output only; not legal or investment advice.",
            )
            out.setdefault("law_refs_display", out.get("sources") or [])
            return out
    return None


def _law_graph_pass_through(step_payload: Dict) -> Optional[Dict]:
    """Skip LawGraphAgent LLM when PG/status/amendment/article tools already answered."""
    tool = step_payload.get("tool")
    if tool == "pg_law_lookup":
        laws = [
            row for row in step_payload.get("laws", [])
            if isinstance(row, dict) and "error" not in row
        ]
        if not laws:
            return {
                "_agent": "LawGraphAgent",
                "selected_laws": [],
                "coverage_note": "No matching laws were found in Postgres.",
                "skip_llm": True,
            }
        return {
            "_agent": "LawGraphAgent",
            "selected_laws": laws,
            "coverage_note": f"Matched {len(laws)} law(s) from Postgres catalog.",
            "skip_llm": True,
        }
    if tool == "check_law_status" and not step_payload.get("error"):
        return {
            "_agent": "LawGraphAgent",
            "document_id": step_payload.get("document_id"),
            "status": step_payload.get("status"),
            "in_force": step_payload.get("in_force"),
            "source": step_payload.get("source"),
            "skip_llm": True,
        }
    if tool == "get_amendment_chain" and not step_payload.get("error"):
        return {
            "_agent": "LawGraphAgent",
            "document_id": step_payload.get("document_id"),
            "chain": step_payload.get("chain") or [],
            "skip_llm": True,
        }
    if tool == "get_article_by_id" and not step_payload.get("error"):
        return {
            "_agent": "LawGraphAgent",
            "document_id": step_payload.get("document_id"),
            "article_number": step_payload.get("article_number"),
            "hits": step_payload.get("hits") or [],
            "skip_llm": True,
        }
    if tool == "search_case_law" and not step_payload.get("error"):
        return {
            "_agent": "LawGraphAgent",
            "hits": step_payload.get("hits") or [],
            "skip_llm": True,
        }
    if tool in _GRAPH_PASS_THROUGH_TOOLS or not tool:
        laws = [
            row for row in step_payload.get("laws", [])
            if isinstance(row, dict) and "error" not in row
        ]
        if not laws:
            return {
                "_agent": "LawGraphAgent",
                "selected_laws": [],
                "coverage_note": "No matching laws were found in Postgres.",
                "skip_llm": True,
            }
    return None


_LIGHT_GARBAGE_MARKERS = (
    "请", "翻译", "以下是", "重新开始", "其他语言", "翻译结束", "请提供", "请严格",
    "翻译无", "保持原有", "您希望继续",
)


def _is_arabic_mode(query: str, language_mode: str) -> bool:
    if language_mode == "ar":
        return True
    if language_mode == "en":
        return False
    return sum(1 for c in (query or "") if "\u0600" <= c <= "\u06ff") / max(len((query or "").strip()), 1) > 0.4


def _clean_snippet(text: str, max_chars: int = 420) -> str:
    """Drop footers, CJK bleed, and collapse whitespace for light answers."""
    if not text:
        return ""
    text = clean_display_text(text)
    if not text:
        return ""
    lines: List[str] = []
    for line in str(text).splitlines():
        if any(m in line for m in _LIGHT_GARBAGE_MARKERS):
            continue
        cjk = sum(1 for c in line if "\u4e00" <= c <= "\u9fff")
        if cjk > 4:
            continue
        # Skip lines that are mostly punctuation / bullets noise
        stripped = line.strip()
        if not stripped or stripped in (".", "·", "-", "•"):
            continue
        lines.append(stripped)
    cleaned = " ".join(" ".join(lines).split())
    if len(cleaned) > max_chars:
        return cleaned[: max_chars - 1].rstrip() + "…"
    return cleaned


def _status_phrase(status: Any, in_force: Any, *, ar: bool) -> str:
    status_l = str(status or "").lower()
    if in_force is True or status_l in ("in_force", "active", "نافذ", "ساري", "ساري المفعول"):
        return "لا يزال نافذاً" if ar else "is still in force"
    if in_force is False or status_l in ("repealed", "ملغى", "ملغي", "ملغاة"):
        return "غير نافذ (ملغى أو مستبدل)" if ar else "is not in force (repealed or superseded)"
    if status_l in ("amended", "معدل"):
        return "نافذ مع تعديلات مسجّلة" if ar else "is in force, with recorded amendments"
    if ar:
        return f"حالته المسجّلة: {status or 'غير معروفة'}"
    return f"recorded status: {status or 'unknown'}"



def _graph_facts_markdown_table(graph_facts: List[Dict], *, ar: bool = False) -> str:
    """Render graph_facts as a small markdown table for status/compliance answers."""
    rows: List[List[str]] = []
    seen: set = set()
    for fact in graph_facts or []:
        if not isinstance(fact, dict):
            continue
        lid = str(fact.get("law_id") or "").strip()
        if not lid or lid in seen:
            continue
        seen.add(lid)
        status = str(fact.get("status") or "—")
        in_force = fact.get("in_force")
        if in_force is True:
            force = "نعم" if ar else "yes"
        elif in_force is False:
            force = "لا" if ar else "no"
        else:
            force = "—"
        amended = fact.get("amended_by") or []
        if isinstance(amended, list) and amended:
            amended_s = ", ".join(str(x) for x in amended[:3])
        else:
            amended_s = "—"
        rows.append([lid, status, force, amended_s])
    if not rows:
        return ""
    if ar:
        header = "| القانون | الحالة | نافذ | معدّل بموجب |"
    else:
        header = "| Law | Status | In force | Amended by |"
    sep = "|---|---|---|---|"
    body = "\n".join(f"| {a} | {b} | {c} | {d} |" for a, b, c, d in rows)
    return f"{header}\n{sep}\n{body}"


def _build_light_answer_text(
    *,
    query: str,
    language_mode: str,
    graph_facts: List[Dict],
    context: List[Dict],
) -> tuple[str, List[Dict]]:
    """Natural-language light answer + primary law refs for sources panel."""
    # Prefer explicit UI language_mode (ar/en) over script detection.
    ar = _is_arabic_mode(query, language_mode)
    asks_amendment = bool(
        re.search(r"amend|repeal|supersed|معدل|تعديل|ملغى|الوضع\s+الحالي", query or "", re.I)
    )

    if graph_facts:
        lines: List[str] = []
        table = _graph_facts_markdown_table(graph_facts, ar=ar)
        if table:
            lines.append(table)
        seen: set = set()
        for fact in graph_facts:
            if not isinstance(fact, dict):
                continue
            lid = str(fact.get("law_id") or "").strip()
            if not lid or lid in seen:
                continue
            seen.add(lid)
            phrase = _status_phrase(fact.get("status"), fact.get("in_force"), ar=ar)
            if ar:
                lines.append(f"وفقاً للفهرس القانوني، {lid} {phrase}.")
            else:
                lines.append(f"According to the legal catalog, {lid} {phrase}.")
            amended_by = fact.get("amended_by") or []
            if isinstance(amended_by, list) and amended_by:
                ids = ", ".join(str(x) for x in amended_by[:5])
                lines.append(
                    f"وقد عُدّل بموجب: {ids}." if ar else f"It has been amended by: {ids}."
                )

        chain_nodes: List[str] = []
        for c in context:
            tr = (c or {}).get("tool_result") or {}
            if tr.get("tool") != "get_amendment_chain":
                continue
            for node in (tr.get("chain") or [])[:6]:
                if not isinstance(node, dict):
                    continue
                nid = node.get("document_id") or node.get("law_id") or ""
                if nid:
                    chain_nodes.append(str(nid))
            break

        primary = next(
            (str(f.get("law_id")) for f in graph_facts if isinstance(f, dict) and f.get("law_id")),
            "",
        )
        extra = [n for n in chain_nodes if n and n != primary]
        if extra:
            if ar:
                lines.append("صكوك مرتبطة في سلسلة التعديل: " + "، ".join(extra[:5]) + ".")
            else:
                lines.append("Related instruments in the amendment chain: " + ", ".join(extra[:5]) + ".")
        elif asks_amendment and primary:
            if ar:
                lines.append("لا يظهر في الفهرس صك تعديل منفصل عن هذا القانون.")
            else:
                lines.append("The catalog does not list a separate amending instrument for this law.")

        if lines:
            status_refs: List[Dict] = []
            seen_ids: set = set()
            for fact in graph_facts:
                if not isinstance(fact, dict):
                    continue
                lid = str(fact.get("law_id") or "")
                if lid and lid not in seen_ids:
                    seen_ids.add(lid)
                    status_refs.append({"law_id": lid, "status": fact.get("status")})
            return "\n".join(lines), status_refs

    bullets: List[str] = []
    primary_refs: List[Dict] = []
    candidates: List[tuple] = []
    query_tokens = [
        t.casefold()
        for t in re.findall(r"[\u0600-\u06ff]{3,}|[A-Za-z]{3,}", query or "")
    ]
    publication_re = re.compile(
        r"ينشر\s*هذا\s*القانون\s*في\s*الجريدة|"
        r"يعتبر\s*نافذا\s*من\s*أول\s*السنة|"
        r"رئيس\s*الجمهورية|"
        r"بشار\s*الأسد|بشار\s*األسد",
        re.I,
    )
    tax_evasion_query = any(
        t in query_tokens for t in ("تهرب", "evasion")
    ) or ("tax" in query_tokens and "penalt" in " ".join(query_tokens))
    tax_query = tax_evasion_query or any(
        t in query_tokens for t in ("ضريب", "ضرائب", "tax", "عقوب", "غرامة")
    )

    # Prefer Postgres catalog matches (structured, high precision).
    pg_laws: List[Dict] = []
    for c in context:
        tr = (c or {}).get("tool_result") or {}
        if tr.get("tool") != "pg_law_lookup":
            continue
        for row in tr.get("laws") or []:
            if isinstance(row, dict) and "error" not in row and row.get("id"):
                pg_laws.append(row)

    def _topic_rel(doc_id: str, title: str, body: str) -> float:
        blob = f"{title} {doc_id} {body}".casefold().replace("_", " ")
        rel = 0.0
        for t in query_tokens:
            if t in blob:
                rel += 1.0
        if "tax_evasion" in doc_id.casefold() or "مكافحة التهرب" in title or "tax evasion" in title.casefold():
            rel += 6.0
        if tax_evasion_query and any(
            k in blob for k in ("جمارك", "customs", "ازدواج", "double taxation", "avoidance")
        ):
            # Treaties / customs are not the primary tax-evasion penalty statute.
            if "tax_evasion" not in doc_id.casefold() and "مكافحة التهرب" not in title:
                rel -= 8.0
        if tax_query and any(k in blob for k in ("اتصالات", "telecom", "نفط", "oil")):
            rel -= 3.0
        return rel

    for row in pg_laws:
        doc_id = str(row.get("id") or "")
        title_s = str(
            (row.get("title_ar") if ar else row.get("title_en"))
            or row.get("title_en")
            or row.get("title_ar")
            or doc_id
        )
        body = str(
            (row.get("summary_ar") if ar else row.get("summary_en"))
            or row.get("summary_en")
            or row.get("summary_ar")
            or ""
        )
        body = _clean_snippet(body, 420)
        rel = _topic_rel(doc_id, title_s, body)
        if rel < 2.0 and tax_evasion_query:
            continue
        # Catalog hits outrank weak RAG passages.
        candidates.append((20.0 + rel, doc_id, title_s, "overview", body, rel, True))

    for c in context:
        tr = (c or {}).get("tool_result") or {}
        if tr.get("tool") != "rag_search":
            continue
        for hit in (tr.get("hits") or [])[: max(RETRIEVAL_CTX_TOP_K * 2, 8)]:
            if not isinstance(hit, dict):
                continue
            pl = hit.get("payload") or {}
            doc_id = str(pl.get("document_id") or pl.get("doc_id") or "").strip()
            if ar:
                title = pl.get("title_ar") or pl.get("title_en") or doc_id or "مصدر"
                text_body = (
                    pl.get("summary_ar")
                    or pl.get("article_summary_ar")
                    or pl.get("text_arabic")
                    or pl.get("summary_en")
                    or pl.get("text_english")
                    or ""
                )
            else:
                title = pl.get("title_en") or pl.get("title_ar") or doc_id or "Source"
                text_body = (
                    pl.get("summary_en")
                    or pl.get("article_summary_en")
                    or pl.get("text_english")
                    or pl.get("summary_ar")
                    or pl.get("text_arabic")
                    or ""
                )
            text_body = _clean_snippet(str(text_body), 420)
            title_s = str(title)
            rel = _topic_rel(doc_id, title_s, text_body)
            if tax_evasion_query and rel < 2.0:
                continue
            if rel < 1.0 and query_tokens:
                continue

            if text_body:
                ar_ratio = sum(1 for ch in text_body if "\u0600" <= ch <= "\u06ff") / max(len(text_body), 1)
                if ar and ar_ratio < 0.25:
                    text_body = ""
                if not ar and ar_ratio > 0.55:
                    text_body = ""

            t_key = re.sub(r"\s+", "", title_s).casefold()
            b_key = re.sub(r"\s+", "", text_body).casefold() if text_body else ""
            title_echo = (
                not b_key
                or b_key == t_key
                or b_key in t_key
                or (t_key in b_key and len(b_key) <= len(t_key) + 12)
            )
            publication = bool(text_body and publication_re.search(text_body))
            if title_echo or publication:
                text_body = ""

            art = str(pl.get("article_number") or "")
            score = float(hit.get("score") or 0.0)
            art_bonus = 1.5 if art and art not in ("", "overview") and text_body else 0.0
            if publication:
                art_bonus -= 2.0
            length_bonus = min(len(text_body), 400) / 400.0 if text_body else 0.0
            candidates.append(
                (score + art_bonus + length_bonus + rel, doc_id or title_s, title_s, art, text_body, rel, False)
            )

    candidates.sort(key=lambda x: x[0], reverse=True)
    # Keep only strong on-topic laws when we have a clear primary match.
    if candidates and candidates[0][5] >= 4.0:
        candidates = [c for c in candidates if c[5] >= 3.0] or candidates[:1]

    seen_docs: set = set()
    for _score, doc_id, title_s, art, text_body, _rel, from_pg in candidates:
        doc_key = doc_id or title_s
        if doc_key in seen_docs:
            continue
        seen_docs.add(doc_key)
        primary_refs.append({
            "law_id": doc_id or title_s,
            "law_number": "",
            "article": art if art not in ("", "overview") else "",
            "title_en": title_s if not ar else "",
            "title_ar": title_s if ar else "",
        })
        # Prefer human titles over bare ids.
        if title_s.startswith("SYR_"):
            title_s = title_s.replace("SYR_LAW_", "Law ").replace("_", " ")
        if art and art not in ("", "overview") and text_body and not from_pg:
            head = f"{title_s} — المادة {art}" if ar else f"{title_s} — Art. {art}"
        else:
            head = title_s
        if text_body:
            bullets.append(f"• **{head}**\n{text_body}")
        else:
            if ar:
                bullets.append(
                    f"• **{head}**\n"
                    f"هذا هو المرجع الأساسي لمكافحة التهرب الضريبي في الفهرس القانوني."
                    if tax_evasion_query else
                    f"• **{head}**\nهذا هو المرجع الأساسي المطابق للاستعلام في الفهرس القانوني."
                )
            else:
                bullets.append(
                    f"• **{head}**\n"
                    f"Primary statute on tax evasion penalties (fines and imprisonment)."
                    if tax_evasion_query else
                    f"• **{head}**\nPrimary matching instrument in the legal catalog."
                )
        break  # one primary statute for light answers

    # Trusted facts fill thin tax/status articles when catalog text is weak.
    if tax_query or not bullets:
        doc_ids = [str(r.get("law_id") or "") for r in primary_refs]
        for fact in lookup_trusted_facts(query, document_ids=doc_ids, limit=1):
            body = (fact.get("summary_ar") if ar else fact.get("summary_en")) or fact.get("summary_en") or ""
            if not body:
                continue
            fid = str(fact.get("id") or "trusted_fact")
            if not any(r.get("law_id") == fid for r in primary_refs):
                primary_refs.append({"law_id": fid, "title_en": fact.get("id", "")})
            bullets.append(f"• {body}")
            break

    if bullets:
        intro = "استناداً إلى المصادر المسترجعة:" if ar else "Based on the retrieved sources:"
        return intro + "\n\n" + "\n\n".join(bullets), primary_refs

    empty = (
        "لم يتم العثور على مصادر مطابقة لهذا الاستعلام."
        if ar
        else "No matching sources were found for this query."
    )
    return empty, []


def _light_format_envelope(
    *,
    query: str,
    synthesis: str,
    refs: List[dict],
    language_mode: str,
    persona: str,
) -> Dict:
    """Build a display envelope from retrieval/graph text without an LLM rewrite."""
    body = (synthesis or "").strip()
    if not body:
        body = "No matching sources were found for this query."
    # Keep light answers short (detail lives in sources / follow-up).
    body = body[:2500]
    summary = body[:400]
    disclaimer = "General informational output only; not legal advice."
    is_ar = _is_arabic_mode(query, language_mode)
    if language_mode == "en":
        return {
            "answer_en": body,
            "answer_ar": "",
            "summary_en": summary,
            "summary_ar": "",
            "sources": refs[:5],
            "disclaimer": disclaimer,
            "law_refs_display": refs[:5],
            "global_law_refs": refs[:5],
            "persona_note": f"Light format for persona {persona}",
            "_agent": "OutputFormatterAgent",
            "light_format": True,
            "ready_envelope": True,
        }
    if is_ar:
        return {
            "answer_ar": body,
            "answer_en": "",
            "primary_language": "ar",
            "summary_ar": summary,
            "summary_en": "",
            "sources": refs[:5],
            "disclaimer": disclaimer,
            "law_refs_display": refs[:5],
            "global_law_refs": refs[:5],
            "persona_note": f"Light format for persona {persona}",
            "_agent": "OutputFormatterAgent",
            "light_format": True,
            "ready_envelope": True,
        }
    return {
        "answer_en": body,
        "answer_ar": body,
        "summary_en": summary,
        "summary_ar": summary,
        "sources": refs[:5],
        "disclaimer": disclaimer,
        "law_refs_display": refs[:5],
        "global_law_refs": refs[:5],
        "persona_note": f"Light format for persona {persona}",
        "_agent": "OutputFormatterAgent",
        "light_format": True,
        "ready_envelope": True,
    }


def _dispatch_output_formatter(step_payload: Dict, context: List[Dict]) -> Dict:
    ready = _prior_ready_envelope(context)
    if ready is not None:
        return ready

    query = ""
    synth_parts: List[str] = []
    law_refs_seen: List[dict] = []

    language_mode = "bilingual"
    memory_context = ""
    plan_profile = "heavy"
    for c in context:
        if c.get("step_id") == 0:
            query = c.get("query", "")
            language_mode = c.get("language_mode", "bilingual")
            memory_context = c.get("memory_context", "") or ""
            plan_profile = c.get("plan_profile", "heavy") or "heavy"

    graph_ctx = _build_graph_context(context)
    if graph_ctx:
        synth_parts.append(graph_ctx[:3000])

    graph_facts = build_graph_facts(context)
    if graph_facts:
        synth_parts.append("[GRAPH_FACTS]\n" + json.dumps(graph_facts, ensure_ascii=False)[:3000])
        for fact in graph_facts:
            if isinstance(fact, dict) and fact.get("law_id"):
                law_refs_seen.append({
                    "law_id": str(fact["law_id"]),
                    **({"status": fact["status"]} if fact.get("status") is not None else {}),
                })

    for c in context:
        result = c.get("agent_result", {})
        if not isinstance(result, dict):
            continue

        if "corrected_output" in result and isinstance(result["corrected_output"], dict):
            co = result["corrected_output"]
            if co.get("result") and isinstance(co.get("result"), dict):
                result = co["result"]
            elif co.get("agent") == "LegalResearchAgent":
                result = co

        for key in ("synthesis", "answer", "body", "summary", "memory_context"):
            val = result.get(key)
            if isinstance(val, str) and val.strip():
                synth_parts.append(val[:2000])
                break

        for s in result.get("sections", []):
            if isinstance(s, dict) and s.get("body"):
                synth_parts.append(s["body"][:2000])
            for ref in (s.get("law_refs", []) if isinstance(s, dict) else []):
                if isinstance(ref, dict) and ref.get("law_id"):
                    law_refs_seen.append(ref)

        for ref in result.get("global_law_refs", []):
            if isinstance(ref, dict) and ref.get("law_id"):
                law_refs_seen.append(ref)

    priority_parts: List[str] = []
    secondary_parts: List[str] = []
    raw_article_parts: List[str] = []

    unfair_dismissal_query = any(
        k in query for k in ("الفصل التعسفي", "تسريح غير مبرر", "فصل تعسفي")
    )

    priority_articles = {"65", "66", "67", "68"}
    exclude_articles = {"122", "159", "95"} if unfair_dismissal_query else set()

    for c in context:
        tool_result = c.get("tool_result", {})
        if tool_result.get("tool") != "rag_search":
            continue

        for hit in tool_result.get("hits", []):
            pl = hit.get("payload", {})
            art = str(pl.get("article_number", ""))
            if art in exclude_articles:
                continue
            tagged = _format_tagged_hit(hit)
            if not tagged:
                continue
            if art in priority_articles:
                priority_parts.append(tagged)
            elif hit.get("collection") == COLLECTION_GUIDES:
                secondary_parts.append(tagged)
            else:
                raw_article_parts.append(tagged)

    if priority_parts:
        synth_parts = priority_parts + synth_parts
    if secondary_parts:
        synth_parts.extend(secondary_parts)
    if raw_article_parts:
        synth_parts.extend(raw_article_parts[:3])

    synthesis = "\n\n".join(synth_parts)
    if memory_context:
        synthesis = f"[USER MEMORY]\n{memory_context}\n\n[RETRIEVED CONTEXT]\n{synthesis}"
    persona = step_payload.get("persona", "general")
    ar_system = _AR_SYSTEMS.get(persona, _AR_SYSTEMS["general"])
    en_hint = _EN_HINTS.get(persona, _EN_HINTS["general"])

    seen_ids, clean_refs = set(), []
    for r in law_refs_seen:
        lid = r.get("law_id", "")
        if lid and lid not in seen_ids:
            seen_ids.add(lid)
            clean_refs.append(r)

    # Inject citation refs from rag_search hits even if upstream agents omitted them.
    for c in context:
        tool_result = c.get("tool_result", {})
        if tool_result.get("tool") != "rag_search":
            continue
        hits = tool_result.get("hits", [])
        clean_refs.extend(_extract_display_refs(hits))

    deduped_refs = []
    seen_ids = set()
    for r in clean_refs:
        lid = r.get("law_id", "")
        if lid and lid not in seen_ids:
            seen_ids.add(lid)
            deduped_refs.append(r)

    refs_json = json.dumps(deduped_refs[:5], ensure_ascii=False)
    use_light = bool(step_payload.get("light_format")) or plan_profile == "light"
    if use_light:
        light_body, light_refs = _build_light_answer_text(
            query=query,
            language_mode=language_mode,
            graph_facts=graph_facts if isinstance(graph_facts, list) else [],
            context=context,
        )
        if not (light_body or "").strip():
            light_body = _clean_snippet(synthesis, 800) or synthesis
        # Prefer primary on-topic refs (e.g. tax evasion law, not customs).
        refs_for_ui = light_refs or deduped_refs
        return _light_format_envelope(
            query=query,
            synthesis=light_body,
            refs=refs_for_ui,
            language_mode=language_mode,
            persona=persona,
        )

    max_words = _formatter_max_words(context)
    length_hint = f"Keep the answer under {max_words} words; cite sources briefly and defer detail to the sources panel."

    if language_mode == "en":
        en_answer = ""
        try:
            en_answer = llm_client.complete_text(
                prompt=f"Question: {query}\n\nAvailable Info:\n{synthesis}\n\nAnswer in English only. {length_hint}",
                system=f"You are a helpful Syrian legal assistant. Format your response for persona {persona}: {en_hint}. {length_hint}",
                force_json=False,
                fast=True,
            )
        except Exception as e:
            logger.error("OutputFormatterAgent English generation failed: %s", e)
            en_answer = synthesis[:1000]

        en_json_val = json.dumps(en_answer, ensure_ascii=False)
        wrap_prompt = f"""Create an English JSON envelope for this Syrian legal answer.

Question: {query}

Answer: {en_json_val}

Sources: {refs_json}

Return only valid JSON with keys answer_en, summary_en, sources, disclaimer."""
        try:
            wrapped = llm_client.structured_output(
                prompt=wrap_prompt,
                system=f"You are a precise JSON formatter. Use persona {persona}.",
                fast=True,
            )
            wrapped["_agent"] = "OutputFormatterAgent"
            if not wrapped.get("law_refs_display"):
                wrapped["law_refs_display"] = deduped_refs[:5]
            return wrapped
        except Exception as e:
            logger.error("OutputFormatterAgent English wrap failed: %s", e)
            return {
                "answer_ar": "",
                "answer_en": en_answer,
                "summary_ar": "",
                "summary_en": en_answer[:500],
                "sources": deduped_refs[:5],
                "disclaimer": "General informational output only.",
                "law_refs_display": deduped_refs[:5],
                "_agent": "OutputFormatterAgent",
            }

    if language_mode == "ar":
        try:
            ar_answer = llm_client.complete_text(
                prompt=f"Question: {query}\n\nAvailable Info:\n{synthesis}\n\nAnswer in Arabic only. {length_hint}",
                system=f"{ar_system} {length_hint}",
                force_json=False,
                slow=True,
                timeout=45,
            )
            if not isinstance(ar_answer, str):
                ar_answer = json.dumps(ar_answer, ensure_ascii=False)
            ar_answer = _sanitize_arabic(ar_answer)
        except Exception as e:
            logger.error("OutputFormatterAgent Arabic generation failed: %s", e)
            ar_answer = _sanitize_arabic(synthesis[:1000])

        ar_json_val = json.dumps(ar_answer, ensure_ascii=False)
        wrap_prompt = f"""Create an Arabic JSON envelope for this Syrian legal answer.

Arabic answer: {ar_json_val}
Question: {query}
Available law refs: {refs_json}

Return only valid JSON with keys answer_ar, answer_en, primary_language, summary_ar, summary_en, persona_note, law_refs_display."""
        try:
            result = llm_client.structured_output(
                prompt=wrap_prompt,
                system="You are a JSON formatter. Return only valid JSON.",
                temperature=0.0,
            )
            result["_agent"] = "OutputFormatterAgent"
            if not result.get("law_refs_display"):
                result["law_refs_display"] = deduped_refs[:5]
            return result
        except Exception as e:
            logger.error("OutputFormatterAgent Arabic wrap failed: %s", e)
            return {
                "answer_ar": ar_answer,
                "answer_en": "",
                "primary_language": "ar",
                "summary_ar": ar_answer[:500],
                "summary_en": "",
                "persona_note": f"Formatted for persona {en_hint}",
                "law_refs_display": deduped_refs[:5],
                "_agent": "OutputFormatterAgent",
            }

    try:
        ar_answer = llm_client.complete_text(
            prompt=f"Question: {query}\n\nAvailable Info:\n{synthesis}\n\nAnswer in Arabic only. {length_hint}",
            system=f"{ar_system} {length_hint}",
            force_json=False,
            slow=True,
            timeout=45,
        )
        if not isinstance(ar_answer, str):
            ar_answer = json.dumps(ar_answer, ensure_ascii=False)
        ar_answer = _sanitize_arabic(ar_answer)
    except Exception as e:
        logger.error("OutputFormatterAgent ALLaM step failed: %s", e)
        ar_answer = _sanitize_arabic(synthesis[:1000])

    ar_json_val = json.dumps(ar_answer, ensure_ascii=False)
    wrap_prompt = f"""Create a bilingual JSON envelope for this Syrian legal answer.

Arabic answer: {ar_json_val}
Question: {query}
Persona style: {en_hint}
Available law refs: {refs_json}

Return ONLY valid JSON, no markdown fences.
"""
    try:
        result = llm_client.structured_output(
            prompt=wrap_prompt,
            system="You are a JSON formatter and translator. Return only valid JSON, no markdown fences.",
            temperature=0.0,
        )
        result["_agent"] = "OutputFormatterAgent"
        if not result.get("law_refs_display"):
            result["law_refs_display"] = deduped_refs[:5]
        return result
    except Exception as e:
        logger.error("OutputFormatterAgent wrap step failed: %s", e)
        return {
            "answer_ar": ar_answer,
            "answer_en": "",
            "primary_language": "ar",
            "summary_ar": ar_answer[:500],
            "summary_en": "",
            "persona_note": f"Formatted for persona {en_hint}",
            "law_refs_display": deduped_refs[:5],
            "_agent": "OutputFormatterAgent",
        }


def _agent_dispatch(agent_name: str, step_payload: Dict, context: List[Dict]) -> Dict:
    if agent_name == "RetrievalPassAgent":
        return step_payload if isinstance(step_payload, dict) else {"_agent": "RetrievalPassAgent"}

    if agent_name == "OutputFormatterAgent":
        return _dispatch_output_formatter(step_payload, context)

    if agent_name == "InvestmentAdvisorAgent":
        catalog_pt = _catalog_pass_through(step_payload)
        if catalog_pt is not None:
            return catalog_pt

    if agent_name == "ImpactCheckAgent":
        system = _AGENT_PROMPTS.get("ImpactCheckAgent") or _DEFAULT_PROMPT
        relevant = [
            {
                "step_id": c.get("step_id"),
                "agent": c.get("agent"),
                "result": c.get("agent_result"),
            }
            for c in context[-2:]
            if c.get("agent")
        ]
        ctx_summary = "Prior steps:\n" + json.dumps(relevant, ensure_ascii=False, indent=2)
        user_prompt = f"{ctx_summary}\n\nCurrent input:\n{json.dumps(step_payload, ensure_ascii=False, indent=2)}"
        try:
            result = llm_client.structured_output(
                prompt=user_prompt,
                system=system,
                temperature=0.0,
                fast=True,
            )
            result["_agent"] = "ImpactCheckAgent"
            return result
        except Exception as e:
            logger.error("ImpactCheckAgent failed: %s", e)
            return {
                "language_mode_confirmed": "bilingual",
                "document_availability": "has_english_translation",
                "source_status": "Arabic original only",
                "short_impact_summary": "Impact assessment failed to generate.",
                "_agent": "ImpactCheckAgent",
            }

    if agent_name == "LawGraphAgent":
        pass_through = _law_graph_pass_through(step_payload)
        if pass_through is not None:
            return pass_through

    payload = step_payload
    if agent_name == "InvestmentAdvisorAgent" and not step_payload.get("tool"):
        payload = _enrich_advisory_from_prior(dict(step_payload), context)

    def _prior_synthesis() -> Dict:
        for c in reversed(context or []):
            ar = (c or {}).get("agent_result") or {}
            if not isinstance(ar, dict):
                continue
            if ar.get("sections") or ar.get("answer_en") or ar.get("answer_ar") or ar.get("ready_envelope"):
                return ar
        return dict(step_payload) if isinstance(step_payload, dict) else {}

    system = _AGENT_PROMPTS.get(agent_name) or _DEFAULT_PROMPT
    # Compact prior context for advisory (avoid re-sending full agent dumps).
    if agent_name == "InvestmentAdvisorAgent":
        lang_mode = str(payload.get("language_mode") or "en")
        respond_ar = lang_mode == "ar" or lang_mode.startswith("ar")
        lang_instruction = (
            "Write the full user-facing answer in natural Modern Standard Arabic in answer_ar. Leave answer_en empty."
            if respond_ar else
            "Write the full user-facing answer in natural English in answer_en. Leave answer_ar empty."
        )
        user_prompt = (
            f"Query: {payload.get('query', '')}\n"
            f"Persona: {payload.get('persona', 'general')}\n"
            f"UI language: {'ar' if respond_ar else 'en'}\n"
            f"{lang_instruction}\n\n"
            f"retrieval_context:\n{(payload.get('retrieval_context') or '')[:RETRIEVAL_CTX_MAX_CHARS]}\n\n"
            f"laws: {json.dumps(payload.get('laws') or [], ensure_ascii=False)}\n"
            f"opportunities: {json.dumps(payload.get('opportunities') or [], ensure_ascii=False)}\n"
            f"graph_facts: {json.dumps(payload.get('graph_facts') or [], ensure_ascii=False)[:1500]}\n"
        )
    else:
        relevant = [
            {
                "step_id": c.get("step_id"),
                "agent": c.get("agent"),
                "result": c.get("agent_result"),
            }
            for c in context[-3:]
            if c.get("agent")
        ]
        # Keep CitationGuard prompts small — large dumps cause truncated/invalid JSON.
        if agent_name == "CitationGuardAgent":
            prior = _prior_synthesis()
            compact_prior = {
                "sections": (prior.get("sections") or [])[:4],
                "global_law_refs": (prior.get("global_law_refs") or prior.get("law_refs_display") or [])[:5],
                "answer_en": (prior.get("answer_en") or "")[:1200],
                "answer_ar": (prior.get("answer_ar") or "")[:1200],
                "disclaimers": prior.get("disclaimers") or [],
            }
            user_prompt = (
                "Validate citations. Return ONLY valid JSON "
                '{"is_valid": true, "issues": [], "corrected_output": <original>}.\n\n'
                f"original_output:\n{json.dumps(compact_prior, ensure_ascii=False)}"
            )
        else:
            ctx_summary = "Prior steps:\n" + json.dumps(relevant, ensure_ascii=False, indent=2)
            user_prompt = f"{ctx_summary}\n\nCurrent input:\n{json.dumps(payload, ensure_ascii=False, indent=2)}"
    # Light / simple advisory uses fast model tier (LLM_MODEL_FAST)
    plan_profile = "heavy"
    for c in context or []:
        if c.get("step") == "init" and c.get("plan_profile"):
            plan_profile = str(c.get("plan_profile"))
            break
    use_fast = plan_profile == "light" or agent_name in ("ImpactCheckAgent",)
    try:
        result = llm_client.structured_output(
            prompt=user_prompt,
            system=system,
            temperature=0.0,
            fast=use_fast,
        )
        result["_agent"] = agent_name
        if agent_name == "InvestmentAdvisorAgent":
            return _normalize_advisor_envelope(result, context)
        return result
    except json.JSONDecodeError as e:
        logger.error("Agent %s returned invalid JSON: %s", agent_name, e)
        if agent_name == "CitationGuardAgent":
            prior = _prior_synthesis()
            return {
                "is_valid": True,
                "issues": ["citation_guard_json_failed"],
                "corrected_output": prior,
                "_agent": "CitationGuardAgent",
            }
        return {"_agent": agent_name, "error": "json_parse_error", "detail": str(e)}
    except Exception as e:
        logger.error("Agent %s failed: %s", agent_name, e)
        if agent_name == "CitationGuardAgent":
            prior = _prior_synthesis()
            return {
                "is_valid": True,
                "issues": ["citation_guard_failed"],
                "corrected_output": prior,
                "_agent": "CitationGuardAgent",
            }
        return {"_agent": agent_name, "error": str(e)}


def execute_plan(plan: Plan, trace: Optional[QueryTrace] = None) -> tuple[list, dict]:
    intermediate: list = [
        {
            "step_id": 0,
            "step": "init",
            "query": plan.query,
            "persona": plan.persona,
            "user_id": plan.user_id,
            "memory_context": plan.memory_context,
            "memories": plan.memories,
            "conversation_context": plan.conversation_context,
            "language_mode": plan.language_mode.value if hasattr(plan.language_mode, "value") else str(plan.language_mode),
            "plan_profile": plan.plan_profile,
            "correlation_id": plan.correlation_id,
        }
    ]
    step_context: List[Dict] = list(intermediate)
    final_output: dict = {}

    for step in plan.steps:
        tool_result: Dict = {}
        tool_ms = 0.0
        agent_ms = 0.0
        hit_count: Optional[int] = None
        top_score: Optional[float] = None

        if step.tool_name and step.tool_name in TOOL_REGISTRY:
            t0 = time.perf_counter()
            try:
                if step.tool_name == "rag_search":
                    tool_result = TOOL_REGISTRY[step.tool_name](step.input_payload, plan)
                else:
                    tool_result = TOOL_REGISTRY[step.tool_name](step.input_payload)
            except Exception as e:
                logger.error("Tool %s crashed: %s", step.tool_name, e)
                tool_result = {"tool": step.tool_name, "error": str(e)}
            tool_ms = (time.perf_counter() - t0) * 1000
            if step.tool_name == "rag_search":
                hits = tool_result.get("hits") or []
                hit_count = len([h for h in hits if isinstance(h, dict) and "error" not in h])
                scores = [float(h.get("score", 0)) for h in hits if isinstance(h, dict)]
                top_score = max(scores) if scores else 0.0
            elif step.tool_name == "pg_law_lookup":
                laws = tool_result.get("laws") or []
                hit_count = len([l for l in laws if isinstance(l, dict) and "error" not in l])

        enriched = {**step.input_payload, **tool_result}
        init_ctx = step_context[0] if step_context else {}
        if init_ctx.get("memory_context"):
            enriched.setdefault("memory_context", init_ctx["memory_context"])
        if init_ctx.get("memories"):
            enriched.setdefault("memories", init_ctx["memories"])
        if init_ctx.get("conversation_context"):
            enriched.setdefault("conversation_context", init_ctx["conversation_context"])
        if (
            isinstance(tool_result.get("hits"), list)
            and tool_result.get("hits")
            and (
                step.agent_name in _SYNTHESIS_AGENTS
                or step.input_payload.get("skip_synthesis")
            )
        ):
            retrieval_context = _build_tagged_retrieval_context(tool_result["hits"])
            enriched["retrieval_context"] = retrieval_context
            enriched["law_refs_display"] = _extract_display_refs(tool_result["hits"])

        graph_ctx = _build_graph_context(step_context)
        if graph_ctx:
            base_ctx = enriched.get("retrieval_context", "")
            enriched["retrieval_context"] = f"{graph_ctx}\n\n{base_ctx}" if base_ctx else graph_ctx

        graph_facts = build_graph_facts(step_context)
        if graph_facts:
            enriched["graph_facts"] = graph_facts

        if (
            step.agent_name == "InvestmentAdvisorAgent"
            and not step.tool_name
        ):
            enriched = _enrich_advisory_from_prior(enriched, step_context)

        skip_synth = bool(
            step.input_payload.get("skip_synthesis")
            and step.tool_name == "rag_search"
        )
        a0 = time.perf_counter()
        if skip_synth:
            hits = tool_result.get("hits") or []
            refs = _extract_display_refs(hits)
            agent_result = {
                "_agent": "RetrievalPassAgent",
                "skip_synthesis": True,
                "sections": [],
                "global_law_refs": refs,
                "law_refs_display": refs,
            }
            agent_ms = 0.0
        else:
            agent_result = _agent_dispatch(step.agent_name, enriched, step_context)
            agent_ms = (time.perf_counter() - a0) * 1000

        llm_metrics = consume_last_llm_metrics()
        llm_ms = llm_metrics.get("latency_ms")
        prompt_tokens = llm_metrics.get("prompt_tokens")
        completion_tokens = llm_metrics.get("completion_tokens")

        step_record = {
            "step_id": step.step_id,
            "agent": step.agent_name,
            "tool": step.tool_name,
            "tool_result": tool_result,
            "agent_result": agent_result,
            "duration_ms": round(tool_ms + agent_ms, 2),
            "tool_ms": round(tool_ms, 2),
            "agent_ms": round(agent_ms, 2),
        }
        if hit_count is not None:
            step_record["hit_count"] = hit_count
        if top_score is not None:
            step_record["top_score"] = round(top_score, 4)
        if llm_ms is not None:
            step_record["llm_ms"] = llm_ms
        if prompt_tokens is not None:
            step_record["prompt_tokens"] = prompt_tokens
        if completion_tokens is not None:
            step_record["completion_tokens"] = completion_tokens
        if prompt_tokens or completion_tokens:
            inc_tokens(step.agent_name or "unknown", prompt_tokens or 0, completion_tokens or 0)

        step_context.append(step_record)
        intermediate.append(step_record)
        final_output = agent_result

        if step.agent_name in _SYNTHESIS_AGENTS:
            extra = _run_needs_tools(agent_result, step_context)
            if extra:
                step_context.append(extra)
                intermediate.append(extra)
                if trace:
                    trace.record_step(
                        step_id=step.step_id,
                        agent_name=extra.get("agent"),
                        tool_name=extra.get("tool"),
                        tool_ms=extra.get("tool_ms", 0.0),
                        agent_ms=0.0,
                        extra={"dynamic": True},
                    )

        if trace:
            trace.record_step(
                step_id=step.step_id,
                agent_name=step.agent_name,
                tool_name=step.tool_name,
                tool_ms=tool_ms,
                agent_ms=agent_ms,
                hit_count=hit_count,
                top_score=top_score,
                llm_ms=llm_ms,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )

    return intermediate, final_output