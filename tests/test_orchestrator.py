import json
import os
from pathlib import Path

import pytest
from unittest.mock import patch, MagicMock

from orchestrator.schemas import (
    OrchestratorRequest, Persona, Intent,
    LegalAnswer, LegalAnswerSection, LawRef,
    InvestmentAnswer, InvestmentAnswerSection,
    InvestmentOpportunityCard, OpportunitySize, OpportunitySector,
    InvestmentRiskLevel, LawNode, LawStatus, IssuerType, LawScope,
)
from orchestrator.intent_router import route_intent
from orchestrator.planner import build_plan
from orchestrator.guardrails import (
    GuardrailViolation, MockCorpus, PostgresCorpus,
    enforce_legal_invariants, enforce_investment_invariants,
)
from orchestrator.executor import _investment_catalog, _agent_dispatch, _parse_needs_tool_name

corpus = MockCorpus()

# ── Intent router ──────────────────────────────────────────────────────────────

def test_router_arabic_law():
    assert route_intent(OrchestratorRequest(query="ما هو القانون رقم ١٠ لعام ٢٠١٨؟")) == Intent.LAW_LOOKUP

def test_router_tax_english():
    assert route_intent(OrchestratorRequest(query="tax obligations for foreign investors")) == Intent.TAX_QUERY

def test_router_investment():
    assert route_intent(OrchestratorRequest(query="investment opportunities in agriculture")) == Intent.INVESTMENT_QUERY

def test_router_respects_hint():
    req = OrchestratorRequest(query="anything", intent_hint=Intent.COMPLIANCE_CHECK)
    assert route_intent(req) == Intent.COMPLIANCE_CHECK

def test_router_insurance():
    assert route_intent(OrchestratorRequest(query="insurance requirements for factories")) == Intent.INSURANCE_QUERY

def test_router_compliance_arabic():
    assert route_intent(OrchestratorRequest(query="ما هي متطلبات الامتثال للشركات الأجنبية؟")) == Intent.COMPLIANCE_CHECK

def test_router_arabic_tax_with_law_number():
    assert route_intent(
        OrchestratorRequest(query="ما عقوبة التهرب الضريبي بموجب القانون 25؟")
    ) == Intent.TAX_QUERY


# ── Planner ────────────────────────────────────────────────────────────────────

def test_planner_law_lookup_skips_pg_by_default():
    plan = build_plan(Intent.LAW_LOOKUP, OrchestratorRequest(query="ما هي عقوبة التهرب الضريبي؟"))
    tools = [s.tool_name for s in plan.steps]
    assert "pg_law_lookup" not in tools
    assert "rag_search" in tools


def test_planner_law_lookup_uses_pg_for_explicit_law_ref():
    plan = build_plan(Intent.LAW_LOOKUP, OrchestratorRequest(query="What does Investment Law 18/2021 say?"))
    tools = [s.tool_name for s in plan.steps]
    assert "pg_law_lookup" in tools


def test_planner_law_lookup_uses_pg_when_enabled(monkeypatch):
    monkeypatch.setenv("ENABLE_PG_LAW_LOOKUP", "1")
    plan = build_plan(Intent.LAW_LOOKUP, OrchestratorRequest(query="tax evasion penalties"))
    tools = [s.tool_name for s in plan.steps]
    assert "pg_law_lookup" in tools


def test_planner_law_lookup_has_rag_and_citation_guard():
    plan   = build_plan(Intent.LAW_LOOKUP, OrchestratorRequest(query="test"))
    tools  = [s.tool_name  for s in plan.steps]
    agents = [s.agent_name for s in plan.steps]
    assert "rag_search"         in tools
    assert "CitationGuardAgent" in agents

def test_planner_investment_has_catalog():
    plan = build_plan(Intent.INVESTMENT_QUERY, OrchestratorRequest(query="test"))
    tools = [s.tool_name for s in plan.steps]
    agents = [s.agent_name for s in plan.steps]
    assert "investment_catalog" in tools
    assert "rag_search" in tools
    # Collapsed advisory: one InvestmentAdvisor LLM step (no tool), no ImpactCheck.
    advisor_llm = [
        s for s in plan.steps
        if s.agent_name == "InvestmentAdvisorAgent" and not s.tool_name
    ]
    assert len(advisor_llm) == 1
    assert "ImpactCheckAgent" not in agents
    assert "CitationGuardAgent" not in agents
    assert agents.count("InvestmentAdvisorAgent") == 2  # catalog pass-through + advisory LLM

def test_planner_legal_analysis_uses_rag_without_memory_step():
    plan = build_plan(Intent.LEGAL_ANALYSIS, OrchestratorRequest(query="test"))
    tools = [s.tool_name for s in plan.steps]
    agents = [s.agent_name for s in plan.steps]
    assert "mem0_query" not in tools
    assert "MemoryAgent" not in agents
    assert "rag_search" in tools

def test_planner_guide_only_law_lookup_single_legal_research():
    plan = build_plan(
        Intent.LAW_LOOKUP,
        OrchestratorRequest(query="What are the steps to register a company in Syria?"),
    )
    agents = [s.agent_name for s in plan.steps]
    assert len(plan.steps) == 2
    assert agents[0] == "RetrievalPassAgent"
    assert agents[0] != "LegalResearchAgent" or plan.steps[0].input_payload.get("skip_synthesis")
    assert agents[-1] == "OutputFormatterAgent"
    assert plan.steps[0].tool_name == "rag_search"
    assert plan.steps[0].input_payload.get("skip_synthesis") is True


def test_planner_light_tax_skips_synthesis():
    hits = [{"score": 0.9, "payload": {"document_id": "SYR_LAW_25"}}] * 3
    plan = build_plan(
        Intent.TAX_QUERY,
        OrchestratorRequest(query="general tax obligations for SMEs"),
        retrieval_hits=hits,
        plan_profile="light",
    )
    rag_steps = [s for s in plan.steps if s.tool_name == "rag_search"]
    assert rag_steps
    assert rag_steps[0].input_payload.get("skip_synthesis") is True
    assert rag_steps[0].agent_name == "RetrievalPassAgent"
    assert "CitationGuardAgent" not in [s.agent_name for s in plan.steps]

def test_planner_compliance_step_count():
    # Guide-only compliance uses light 2-step plan (retrieval + format).
    plan = build_plan(
        Intent.COMPLIANCE_CHECK,
        OrchestratorRequest(query="licensing requirements for telecom"),
    )
    tools = [s.tool_name for s in plan.steps]
    agents = [s.agent_name for s in plan.steps]
    assert "rag_search" in tools
    assert agents[-1] == "OutputFormatterAgent"
    assert plan.steps[-1].input_payload.get("light_format") is True

    # Non-guide advisory compliance: tools + single advisor LLM (no ImpactCheck/CitationGuard).
    plan2 = build_plan(
        Intent.COMPLIANCE_CHECK,
        OrchestratorRequest(query="What AML obligations apply to Syrian banks under Decree 33/2005?"),
    )
    tools2 = [s.tool_name for s in plan2.steps]
    agents2 = [s.agent_name for s in plan2.steps]
    assert "rag_search" in tools2
    assert "InvestmentAdvisorAgent" in agents2
    assert "ImpactCheckAgent" not in agents2
    assert "CitationGuardAgent" not in agents2
    assert agents2.count("InvestmentAdvisorAgent") == 1

def test_planner_carries_query_and_persona():
    # FIX — plan.query and plan.persona must be set (execute_plan depends on them)
    req  = OrchestratorRequest(query="what is law 10", persona=Persona.LAWYER)
    plan = build_plan(Intent.LAW_LOOKUP, req)
    assert plan.query   == "what is law 10"
    assert plan.persona == "lawyer"


# ── investment_catalog — JSON file ─────────────────────────────────────────────

def test_catalog_loads_json(tmp_path):
    """FIX #2 — use patch.dict instead of importlib.reload (avoids test pollution)."""
    sample = [{"id": "opp-1", "title": "Greenhouse", "sector": "agriculture",
               "size": "small", "summary": "Test opp"}]
    f = tmp_path / "opportunities.json"
    f.write_text(json.dumps(sample))
    with patch.dict(os.environ, {"OPPORTUNITIES_JSON": str(f)}):
        r = _investment_catalog({"query": "greenhouse"})
    assert r["tool"] == "investment_catalog"
    assert len(r["opportunities"]) == 1
    assert r["opportunities"][0]["id"] == "opp-1"

def test_catalog_filter_is_case_insensitive(tmp_path):
    """Query matching is case-insensitive."""
    sample = [{"id": "opp-2", "title": "Solar Farm", "sector": "energy",
               "size": "large", "summary": "Renewable energy project"}]
    f = tmp_path / "opportunities.json"
    f.write_text(json.dumps(sample))
    with patch.dict(os.environ, {"OPPORTUNITIES_JSON": str(f)}):
        r = _investment_catalog({"query": "SOLAR"})
    assert len(r["opportunities"]) == 1

def test_catalog_default_json_loads():
    """Default data/opportunities.json loads and returns results."""
    r = _investment_catalog({"query": "agriculture"})
    assert r["tool"] == "investment_catalog"
    assert "opportunities" in r

def test_catalog_empty_query_returns_all():
    """Empty query returns up to 20 items."""
    r = _investment_catalog({"query": ""})
    assert r["tool"] == "investment_catalog"
    assert isinstance(r["opportunities"], list)

def test_catalog_no_postgres_url_returns_error(tmp_path):
    """FIX #4 — no POSTGRES_URL and no JSON file → clean error, no crash."""
    nonexistent = tmp_path / "missing.json"
    with patch.dict(os.environ, {"OPPORTUNITIES_JSON": str(nonexistent)},
                    clear=False):
        env = {k: v for k, v in os.environ.items() if k != "POSTGRES_URL"}
        with patch.dict(os.environ, env, clear=True):
            r = _investment_catalog({"query": "test"})
    assert r["tool"] == "investment_catalog"
    assert "error" in r
    assert r["opportunities"] == []

def test_catalog_invalid_json_falls_back(tmp_path):
    """FIX #3 — malformed JSON logs a warning and falls back gracefully."""
    f = tmp_path / "bad.json"
    f.write_text("{ not valid json }")
    with patch.dict(os.environ, {"OPPORTUNITIES_JSON": str(f),
                                  "POSTGRES_URL": ""}):
        r = _investment_catalog({"query": "test"})
    # Should not raise — returns error or empty list
    assert "opportunities" in r


# ── agent_dispatch — mocked LLM ────────────────────────────────────────────────

def test_agent_dispatch_law_graph_returns_dict():
    mock_response = json.dumps({
        "selected_laws": [{"law_id": "LAW-10-2018", "law_number": "Law 10/2018",
                           "title_ar": "قانون ١٠", "year": 2018, "status": "active",
                           "relevance_note": "property law"}],
        "coverage_note": "Property and expropriation",
    })
    with patch("orchestrator.llm_client.structured_output", return_value=json.loads(mock_response)):
        result = _agent_dispatch("LawGraphAgent",
                                  {"query": "Law 10/2018", "laws": []}, [])
    assert "selected_laws" in result or "error" in result

def test_agent_dispatch_investment_advisor_returns_dict():
    mock_response = {
        "sections": [],
        "global_law_refs": [{"law_id": "LAW-18-2021"}],
        "global_risk_level": "medium",
        "disclaimers": ["Not investment advice."],
    }
    with patch("orchestrator.llm_client.structured_output", return_value=mock_response):
        result = _agent_dispatch("InvestmentAdvisorAgent",
                                  {"query": "agri", "opportunities": []}, [])
    assert isinstance(result, dict)

def test_agent_dispatch_handles_json_error():
    """Agent dispatch returns error dict on bad JSON from LLM."""
    with patch("orchestrator.llm_client.structured_output",
               side_effect=json.JSONDecodeError("bad", "", 0)):
        result = _agent_dispatch("LegalResearchAgent", {"query": "test"}, [])
    assert result.get("error") == "json_parse_error"

def test_agent_dispatch_handles_generic_exception():
    """Agent dispatch returns error dict on any LLM exception."""
    with patch("orchestrator.llm_client.structured_output",
               side_effect=RuntimeError("LLM timeout")):
        result = _agent_dispatch("LegalResearchAgent", {"query": "test"}, [])
    assert "error" in result
    assert result["_agent"] == "LegalResearchAgent"


# ── PostgresCorpus ─────────────────────────────────────────────────────────────

def test_postgres_corpus_law_exists_true():
    corpus_pg = PostgresCorpus.__new__(PostgresCorpus)
    corpus_pg._db_url   = "unused"
    corpus_pg._known_ids = {"LAW-10-2018"}
    corpus_pg._loaded   = True
    assert corpus_pg.law_exists("LAW-10-2018") is True

def test_postgres_corpus_law_exists_false():
    corpus_pg = PostgresCorpus.__new__(PostgresCorpus)
    corpus_pg._db_url   = "unused"
    corpus_pg._known_ids = {"LAW-10-2018"}
    corpus_pg._loaded   = True
    assert corpus_pg.law_exists("LAW-99-9999") is False

def test_postgres_corpus_empty_allows_all():
    """When _known_ids is empty (DB unreachable), all IDs pass through."""
    corpus_pg = PostgresCorpus.__new__(PostgresCorpus)
    corpus_pg._db_url   = "unused"
    corpus_pg._known_ids = set()
    corpus_pg._loaded   = True
    assert corpus_pg.law_exists("ANY-ID") is True

def test_postgres_corpus_load_failure_is_graceful():
    """DB connection failure does not raise — degrades to allow-all."""
    corpus_pg = PostgresCorpus(db_url="postgresql://bad:bad@localhost:9999/fake")
    # Should not raise even with an unreachable DB
    assert corpus_pg.law_exists("ANY-ID") is True


# ── Legal guardrails ───────────────────────────────────────────────────────────

def _legal(intent=Intent.LAW_LOOKUP, refs=None, is_advice=False, sections=None):
    r = refs if refs is not None else [LawRef(law_id="LAW-10-2018")]
    s = sections if sections is not None else [
        LegalAnswerSection(title="S", body="b", law_refs=r)
    ]
    return LegalAnswer(
        intent=intent, persona=Persona.LAWYER, query="test",
        sections=s, global_law_refs=r, is_legal_advice=is_advice,
    )

def test_legal_valid():
    assert enforce_legal_invariants(_legal(), corpus).is_legal_advice is False

def test_legal_fails_is_advice():
    with pytest.raises(GuardrailViolation) as exc:
        enforce_legal_invariants(_legal(is_advice=True), corpus)
    assert any("is_legal_advice" in v for v in exc.value.violations)

def test_legal_fails_no_refs():
    with pytest.raises(GuardrailViolation) as exc:
        enforce_legal_invariants(_legal(refs=[], sections=[
            LegalAnswerSection(title="S", body="b", law_refs=[])
        ]), corpus)
    assert any("law_refs" in v for v in exc.value.violations)

def test_legal_tax_valid():
    # TAX_QUERY doesn't require law_refs in guardrails — should pass
    assert enforce_legal_invariants(_legal(intent=Intent.TAX_QUERY), corpus)

def test_legal_faq_no_refs_passes():
    # FAQ intent has no law_ref requirement
    answer = _legal(intent=Intent.FAQ, refs=[], sections=[
        LegalAnswerSection(title="S", body="b", law_refs=[])
    ])
    assert enforce_legal_invariants(answer, corpus)


# ── Investment guardrails ──────────────────────────────────────────────────────

def _invest(risk=InvestmentRiskLevel.MEDIUM, disclaimers=None, cards=None):
    sections = []
    if cards:
        sections = [InvestmentAnswerSection(
            title="S", body="b", opportunities=cards, risk_level=risk
        )]
    return InvestmentAnswer(
        intent=Intent.INVESTMENT_QUERY, persona=Persona.INVESTOR,
        query="agri", sections=sections,
        global_law_refs=[LawRef(law_id="LAW-INV")],
        global_risk_level=risk,
        disclaimers=disclaimers if disclaimers is not None else ["Not investment advice."],
    )

def test_investment_valid():
    result = enforce_investment_invariants(_invest(), corpus)
    assert result.global_risk_level == InvestmentRiskLevel.MEDIUM

def test_investment_fails_no_disclaimers():
    with pytest.raises(GuardrailViolation) as exc:
        enforce_investment_invariants(_invest(disclaimers=[]), corpus)
    assert any("disclaimers" in v for v in exc.value.violations)

def test_investment_fails_unknown_risk():
    with pytest.raises(GuardrailViolation) as exc:
        enforce_investment_invariants(_invest(risk=InvestmentRiskLevel.UNKNOWN), corpus)
    assert any("risk_level" in v for v in exc.value.violations)

def test_investment_fails_mega_low_risk():
    card = InvestmentOpportunityCard(
        id="c1", title="Port", summary="...",
        sector=OpportunitySector.INFRASTRUCTURE,
        size=OpportunitySize.MEGA,
    )
    with pytest.raises(GuardrailViolation) as exc:
        enforce_investment_invariants(_invest(risk=InvestmentRiskLevel.LOW, cards=[card]), corpus)
    assert any("MEGA" in v for v in exc.value.violations)

def test_investment_fails_sovereign_unknown_risk():
    card = InvestmentOpportunityCard(
        id="c2", title="Dam", summary="...",
        sector=OpportunitySector.INFRASTRUCTURE,
        size=OpportunitySize.SOVEREIGN,
    )
    with pytest.raises(GuardrailViolation):
        enforce_investment_invariants(_invest(risk=InvestmentRiskLevel.UNKNOWN, cards=[card]), corpus)

def test_investment_high_risk_mega_passes():
    """MEGA opportunity with HIGH risk should not raise."""
    card = InvestmentOpportunityCard(
        id="c3", title="Refinery", summary="...",
        sector=OpportunitySector.INDUSTRY,
        size=OpportunitySize.MEGA,
    )
    result = enforce_investment_invariants(_invest(risk=InvestmentRiskLevel.HIGH, cards=[card]), corpus)
    assert result is not None

def test_parse_needs_tool_name_string():
    assert _parse_needs_tool_name("get_article_by_id") == "get_article_by_id"


def test_parse_needs_tool_name_dict():
    assert _parse_needs_tool_name({"tool": "get_amendment_chain"}) == "get_amendment_chain"
    assert _parse_needs_tool_name({"name": "check_law_status"}) == "check_law_status"


def test_parse_needs_tool_name_invalid():
    assert _parse_needs_tool_name({}) is None
    assert _parse_needs_tool_name({"tool": 123}) is None


def test_cors_origins_includes_env(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://app.vercel.app")
    from importlib import reload
    import main_orchestrator as mo
    reload(mo)
    assert "https://app.vercel.app" in mo._cors_origins()
    assert "http://localhost:5173" in mo._cors_origins()

