from __future__ import annotations
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

from orchestrator.schemas import Intent, OrchestratorRequest, PlannerStep, LanguageMode
from tools.collection_router import COLLECTION_GUIDES, route_query
from tools.rag_search import detect_law_ref
from tools.graph_config import article_regex, force_graph_on_status, graph_tool_specs_for_query, status_regex
from tools.domain_config import detect_domain
from tools.retrieval_config import resolve_profile

# Full law catalog sync: python ingestion/sync_laws_to_pg.py --incremental
# Set ENABLE_PG_LAW_LOOKUP=1 after PG sync; auto-detect still applies for law-number queries.
_LAW_REF_RE = re.compile(
    r"(?:"
    r"(?:law|decree|legislative\s+decree|legislation|قانون|مرسوم|قرار)\s*[#№]?\s*(\d+)\s*(?:/|لعام|\s+of\s+|\s*[/\\]\s*)?\s*(\d{4})"
    r"|(?:LAW|DECREE)-(\d+)-(\d{4})"
    r")",
    re.I,
)
_ARTICLE_RE = article_regex()
_STATUS_RE = status_regex()

PlanProfile = Literal["light", "heavy"]
LIGHT_TOP_SCORE = float(os.getenv("PLAN_LIGHT_TOP_SCORE", "0.65"))
LIGHT_MIN_HITS = int(os.getenv("PLAN_LIGHT_MIN_HITS", "3"))

# Advisory / multi-step reasoning signals (force heavy when present).
# Note: do not treat bare "penalty/عقوبة" as heavy — tax lookups should stay light.
_ADVISORY_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:explain|compare|requirements?|guarantees?|obligations?|advisory|risks?|"
    r"procedure|steps?\s+to|how\s+(?:do|can|to)|what\s+are\s+all)\b"
    r"|ضمانات|التزامات|متطلبات|إجراءات|كيف\s+(?:يمكن|أسجل)|اشرح|قارن"
    r")"
)
# Multi-part analysis only (keeps simple tax/penalty questions on the light path).
_HEAVY_TAX_RE = re.compile(
    r"(?i)(?:compare|requirements?|all\s+penalt|procedure|متطلبات|قارن|جميع\s+العقوب)"
)


def _use_pg_law_lookup(query: str) -> bool:
    if os.getenv("ENABLE_PG_LAW_LOOKUP", "0").lower() in ("1", "true", "yes"):
        return True
    return bool(_LAW_REF_RE.search(query))


def _is_guide_only_query(query: str) -> bool:
    return route_query(query) == [COLLECTION_GUIDES]


def _is_status_query(query: str) -> bool:
    return bool(_STATUS_RE.search(query or ""))


def _is_guide_doc_id(doc_id: str) -> bool:
    return str(doc_id).upper().startswith("SYR_GUIDE_")


def select_plan_profile(
    intent: Intent,
    query: str,
    retrieval_hits: Optional[List[Dict[str, Any]]] = None,
) -> PlanProfile:
    """Choose light vs heavy plan from retrieval confidence and query signals."""
    guide_only = _is_guide_only_query(query)
    if guide_only:
        return "light"

    # Status / in-force / amendment metadata → light (tools + cheap format).
    if _is_status_query(query):
        return "light"

    # Single-article lookup without advisory language → light.
    if _ARTICLE_RE.search(query or "") and not _ADVISORY_RE.search(query or ""):
        return "light"

    # Tax penalty / rate lookups: light by default (avoid 3 LLM calls for عقوبة/penalty).
    if intent == Intent.TAX_QUERY:
        if _HEAVY_TAX_RE.search(query or ""):
            return "heavy"
        return "light"

    if intent == Intent.LEGAL_ANALYSIS:
        return "heavy"

    if _ADVISORY_RE.search(query or ""):
        return "heavy"

    hits = retrieval_hits or []
    scores = [float(h.get("score", 0)) for h in hits if isinstance(h, dict) and "error" not in h]
    top_score = max(scores) if scores else 0.0
    if top_score >= LIGHT_TOP_SCORE and len(hits) >= LIGHT_MIN_HITS:
        return "light"

    # Investment / compliance advisory defaults to heavy unless retrieval is strong.
    if intent in (
        Intent.INVESTMENT_QUERY,
        Intent.OPPORTUNITY_ASSESSMENT,
        Intent.COMPLIANCE_CHECK,
    ):
        return "heavy"

    return "heavy"


@dataclass
class Plan:
    intent:  Intent
    query:   str                    = ""
    persona: str                    = ""
    language_mode: LanguageMode     = LanguageMode.BILINGUAL
    user_id:   str | None           = None
    memory_context: str             = ""
    memories:  List[dict]           = field(default_factory=list)
    conversation_context: str       = ""
    plan_profile: PlanProfile       = "heavy"
    retrieval_hits: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any]        = field(default_factory=dict)
    correlation_id: str | None      = None
    steps:   List[PlannerStep]      = field(default_factory=list)


def _step(
    step_id: int,
    description: str,
    agent_name: str,
    tool_name: str | None,
    input_payload: dict,
) -> PlannerStep:
    return PlannerStep(
        step_id=step_id,
        description=description,
        agent_name=agent_name,
        tool_name=tool_name,
        input_payload=input_payload,
    )


def _doc_id_from_hits(hits: Optional[List[Dict[str, Any]]]) -> str:
    """First non-guide document_id from retrieval hits."""
    for hit in hits or []:
        if not isinstance(hit, dict):
            continue
        pl = hit.get("payload") or {}
        did = pl.get("document_id") or pl.get("doc_id")
        if did and not _is_guide_doc_id(str(did)):
            return str(did)
    return ""


def _resolve_graph_doc_id(
    query: str,
    retrieval_hits: Optional[List[Dict[str, Any]]],
) -> str:
    """Prefer manifest alias / canonical law id over guide retrieval hits."""
    try:
        from tools.alias_resolver import resolve_canonical_id

        alias_id = resolve_canonical_id(query) or ""
        if alias_id and not _is_guide_doc_id(alias_id):
            return alias_id
    except Exception:
        pass
    return _doc_id_from_hits(retrieval_hits)


def _maybe_graph_steps(
    query: str,
    retrieval_hits: Optional[List[Dict[str, Any]]],
    *,
    intent: Optional[Intent] = None,
    domain: Optional[str] = None,
) -> List[PlannerStep]:
    """Proactive graph tool steps from graph_triggers.yaml + retrieval profile."""
    steps: List[PlannerStep] = []
    doc_id = _resolve_graph_doc_id(query, retrieval_hits)

    intent_name = intent.value if intent and hasattr(intent, "value") else None
    profile = resolve_profile(intent=intent_name, domain=domain, query=query)

    specs = graph_tool_specs_for_query(query, doc_id)
    if (profile.require_graph or force_graph_on_status()) and doc_id and not specs and _STATUS_RE.search(query):
        specs = [{"tool": "check_law_status"}, {"tool": "get_amendment_chain"}]

    for spec in specs:
        tool = spec.get("tool", "")
        if tool == "get_article_by_id" and spec.get("article_number"):
            steps.append(_step(
                0,
                f"Fetch article {spec['article_number']}",
                "LawGraphAgent",
                "get_article_by_id",
                {"document_id": doc_id, "article_number": spec["article_number"], "query": query},
            ))
        elif tool == "check_law_status":
            steps.append(_step(
                0,
                "Check law status",
                "LawGraphAgent",
                "check_law_status",
                {"document_id": doc_id},
            ))
        elif tool == "get_amendment_chain":
            steps.append(_step(
                0,
                "Amendment chain",
                "LawGraphAgent",
                "get_amendment_chain",
                {"document_id": doc_id},
            ))
    return steps


def _maybe_case_law_step(query: str, domain: str | None) -> List[PlannerStep]:
    from tools.case_law import should_retrieve_case_law
    from tools.graph_config import relationship_regex
    compliance_domains = ("labor", "criminal", "financial", "commercial")
    if (
        domain not in compliance_domains
        and not should_retrieve_case_law(query)
        and not relationship_regex().search(query or "")
    ):
        return []
    return [_step(
        0,
        "Search case law judgments",
        "LawGraphAgent",
        "search_case_law",
        {"query": query, "domain": domain},
    )]


def _renumber(steps: List[PlannerStep]) -> List[PlannerStep]:
    for i, step in enumerate(steps, start=1):
        step.step_id = i
    return steps


def _pg_law_step(query: str, *, scope: list[str] | None = None) -> PlannerStep:
    payload: dict = {"query": query}
    if scope:
        payload["scope"] = scope
    return _step(
        0,
        "Postgres: match law by number/title",
        "LawGraphAgent",
        "pg_law_lookup",
        payload,
    )


def _maybe_pg_step(query: str, *, scope: list[str] | None = None) -> List[PlannerStep]:
    if not _use_pg_law_lookup(query):
        return []
    return [_pg_law_step(query, scope=scope)]


def _rag_step(
    query: str,
    domain: str | None,
    *,
    guide_only: bool = False,
    skip_synthesis: bool = False,
) -> PlannerStep:
    payload: dict = {"query": query, "domain": domain, "use_prefetch": True}
    if guide_only:
        payload["force_collections"] = [COLLECTION_GUIDES]
    if skip_synthesis:
        payload["skip_synthesis"] = True
    agent = "RetrievalPassAgent" if skip_synthesis else "LegalResearchAgent"
    desc = "Qdrant: RAG retrieve (format-only)" if skip_synthesis else "Qdrant: RAG retrieve"
    return _step(0, desc, agent, "rag_search", payload)


def _citation_step() -> PlannerStep:
    return _step(0, "Validate citations", "CitationGuardAgent", None, {})


def _maybe_citation_steps(
    profile: PlanProfile,
    *,
    has_graph_tools: bool = False,
) -> List[PlannerStep]:
    """Skip CitationGuard on light plans or when graph tools already supply status/refs."""
    if profile == "light" or has_graph_tools:
        return []
    return [_citation_step()]


def _format_step(per: str, *, light: bool = False) -> PlannerStep:
    payload: dict = {"persona": per}
    if light:
        payload["light_format"] = True
    return _step(0, "Format answer", "OutputFormatterAgent", None, payload)


def _detect_domain(query: str) -> str | None:
    return detect_domain(query)


def build_plan(
    intent: Intent,
    req: OrchestratorRequest,
    *,
    retrieval_hits: Optional[List[Dict[str, Any]]] = None,
    plan_profile: Optional[PlanProfile] = None,
) -> Plan:
    q      = req.query
    per    = req.persona.value
    domain = _detect_domain(q)
    profile = plan_profile or select_plan_profile(intent, q, retrieval_hits)

    # UI language drives answer language (natural AR for /ar, natural EN for /en).
    req_lang = (getattr(req, "lang", None) or "en").lower()
    if req_lang.startswith("ar"):
        language_mode = LanguageMode.AR
    else:
        language_mode = LanguageMode.EN

    guide_only = _is_guide_only_query(q)
    graph_prefix = _maybe_graph_steps(q, retrieval_hits, intent=intent, domain=domain)
    case_prefix = _maybe_case_law_step(q, domain)
    tool_prefix = graph_prefix + case_prefix
    has_graph = bool(graph_prefix)
    guide_rag = {
        "query": q,
        "domain": domain,
        "force_collections": [COLLECTION_GUIDES],
        "use_prefetch": True,
        "skip_synthesis": True,
    }

    # Status / metadata: tools only + cheap format (no research/advisor stack).
    if _is_status_query(q) and graph_prefix:
        profile = "light"
        steps = _renumber([
            *_maybe_pg_step(q),
            *graph_prefix,
            _format_step(per, light=True),
        ])

    elif intent == Intent.LAW_LOOKUP and guide_only:
        steps = [
            _step(1, "Qdrant: RAG over business guides", "RetrievalPassAgent", "rag_search", guide_rag),
            _format_step(per, light=True),
        ]
        steps = _renumber(steps)

    elif intent == Intent.LAW_LOOKUP:
        if profile == "light":
            steps = _renumber([
                *_maybe_pg_step(q),
                *tool_prefix,
                _rag_step(q, domain, skip_synthesis=True),
                _format_step(per, light=True),
            ])
        else:
            steps = _renumber([
                *_maybe_pg_step(q),
                *tool_prefix,
                _rag_step(q, domain),
                *_maybe_citation_steps(profile, has_graph_tools=has_graph),
                _format_step(per),
            ])

    elif intent == Intent.LEGAL_ANALYSIS:
        if profile == "light":
            steps = _renumber([
                *_maybe_pg_step(q),
                *tool_prefix,
                _rag_step(q, domain),
                _step(0, "Draft legal memo", "LegalResearchAgent", None, {}),
                _format_step(per, light=True),
            ])
        else:
            steps = _renumber([
                *_maybe_pg_step(q),
                *tool_prefix,
                _rag_step(q, domain),
                _step(0, "Draft legal memo", "LegalResearchAgent", None, {}),
                *_maybe_citation_steps(profile, has_graph_tools=has_graph),
                _format_step(per),
            ])

    elif intent in {Intent.INVESTMENT_QUERY, Intent.OPPORTUNITY_ASSESSMENT} and guide_only:
        steps = _renumber([
            _step(0, "Qdrant: RAG over investor guide", "RetrievalPassAgent", "rag_search", guide_rag),
            _format_step(per, light=True),
        ])

    elif intent in {Intent.INVESTMENT_QUERY, Intent.OPPORTUNITY_ASSESSMENT}:
        if profile == "light":
            steps = _renumber([
                *_maybe_pg_step(q, scope=["investment", "commercial"]),
                *tool_prefix,
                _rag_step(q, domain, skip_synthesis=True),
                _format_step(per, light=True),
            ])
        else:
            # Tools only + single advisor LLM (no ImpactCheck / double advisor / CitationGuard).
            steps = _renumber([
                *_maybe_pg_step(q, scope=["investment", "commercial"]),
                *tool_prefix,
                _rag_step(q, domain, skip_synthesis=True),
                _step(0, "Load opportunity cards", "InvestmentAdvisorAgent", "investment_catalog", {"query": q}),
                _step(0, "Generate advisory + risk classification", "InvestmentAdvisorAgent", None, {"persona": per, "query": q}),
                _format_step(per),
            ])

    elif intent == Intent.TAX_QUERY:
        if profile == "light":
            steps = _renumber([
                *_maybe_pg_step(q, scope=["tax"]),
                *tool_prefix,
                _rag_step(q, domain, skip_synthesis=True),
                _format_step(per, light=True),
            ])
        else:
            steps = _renumber([
                *_maybe_pg_step(q, scope=["tax"]),
                *tool_prefix,
                _rag_step(q, domain),
                *_maybe_citation_steps(profile, has_graph_tools=has_graph),
                _format_step(per),
            ])

    elif intent == Intent.COMPLIANCE_CHECK and guide_only:
        steps = _renumber([
            _step(0, "Qdrant: RAG over business guides", "RetrievalPassAgent", "rag_search", guide_rag),
            _format_step(per, light=True),
        ])

    elif intent == Intent.COMPLIANCE_CHECK:
        if profile == "light":
            steps = _renumber([
                *_maybe_pg_step(q),
                *tool_prefix,
                _rag_step(q, domain, skip_synthesis=True),
                _format_step(per, light=True),
            ])
        else:
            # Tools only + single advisor LLM (no ImpactCheck / CitationGuard by default).
            steps = _renumber([
                *_maybe_pg_step(q),
                *tool_prefix,
                _rag_step(q, domain, skip_synthesis=True),
                _step(0, "Generate compliance advisory", "InvestmentAdvisorAgent", None, {"persona": per, "query": q}),
                _format_step(per),
            ])

    else:
        steps = _renumber([
            _step(0, "Qdrant: general search", "RetrievalPassAgent", "rag_search",
                  {"query": q, "domain": domain, "use_prefetch": True, "skip_synthesis": True}),
            _format_step(per, light=True),
        ])

    return Plan(
        intent=intent,
        query=q,
        persona=per,
        steps=steps,
        language_mode=language_mode,
        plan_profile=profile,
        retrieval_hits=list(retrieval_hits or []),
        metadata=dict(req.metadata or {}),
        correlation_id=(req.metadata or {}).get("correlation_id"),
    )
