"""Shared query-journey validation — used by API and browser (Playwright) paths."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent

ORCHESTRATOR = os.getenv("ORCHESTRATOR_URL", "http://localhost:8010").rstrip("/")
QDRANT = os.getenv("QDRANT_URL", "http://localhost:6333").rstrip("/")
OLLAMA = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
TIMEOUT = int(os.getenv("QUERY_JOURNEY_TIMEOUT", "300"))

try:
    from tests.golden_cases_expanded import expanded_case_tuples
except ImportError:
    from golden_cases_expanded import expanded_case_tuples

ARCHITECTURE_PIPELINE = [
    {
        "order": 1,
        "stage": "ingress",
        "file": "backend/main_orchestrator.py",
        "procedure": "query",
        "api": f"POST {ORCHESTRATOR}/query",
    },
    {
        "order": 2,
        "stage": "orchestration",
        "file": "backend/orchestrator/agent_orchestrator.py",
        "procedure": "handle_query",
        "api": None,
    },
    {
        "order": 3,
        "stage": "intent_routing",
        "file": "backend/orchestrator/intent_router.py",
        "procedure": "route_intent",
        "api": None,
    },
    {
        "order": 4,
        "stage": "planning",
        "file": "backend/orchestrator/planner.py",
        "procedure": "build_plan",
        "api": None,
    },
    {
        "order": 5,
        "stage": "execution",
        "file": "backend/orchestrator/executor.py",
        "procedure": "execute_plan",
        "api": None,
    },
    {
        "order": 6,
        "stage": "guardrails",
        "file": "backend/orchestrator/guardrails.py",
        "procedure": "validate_final_output",
        "api": None,
    },
]

TOOL_CATALOG: dict[str, dict[str, Any]] = {
    "pg_law_lookup": {
        "file": "backend/tools/pg_law_lookup.py",
        "procedure": "_pg_law_lookup",
        "registry": "backend/orchestrator/executor.py::TOOL_REGISTRY",
        "apis": ["PostgreSQL POSTGRES_URL → laws table"],
        "data_files": ["data/legislation_master.json (indirect via DB)"],
    },
    "rag_search": {
        "file": "backend/tools/rag_search.py",
        "procedure": "rag_search.search",
        "registry": "backend/orchestrator/executor.py::TOOL_REGISTRY",
        "apis": [
            f"POST {OLLAMA}/api/embeddings",
            f"POST {QDRANT}/collections/sovereign_legal_nodes/points/search",
            f"POST {QDRANT}/collections/business_guides/points/search",
        ],
        "routing": "backend/tools/collection_router.py::route_query",
    },
    "investment_catalog": {
        "file": "backend/orchestrator/executor.py",
        "procedure": "_investment_catalog",
        "registry": "backend/orchestrator/executor.py::TOOL_REGISTRY",
        "data_files": ["data/opportunities.json"],
    },
    "mem0_query": {
        "file": "backend/orchestrator/memory_store.py",
        "procedure": "retrieve_memories",
        "registry": "backend/orchestrator/executor.py::TOOL_REGISTRY",
        "apis": [
            os.getenv("QDRANT_URL", "http://localhost:6333") + "/collections/user_memories",
            os.getenv("OLLAMA_BASE_URL", "http://localhost:11434") + " (embeddings)",
        ],
    },
}

AGENT_CATALOG: dict[str, dict[str, str]] = {
    "LawGraphAgent": {
        "file": "backend/orchestrator/executor.py",
        "procedure": "_agent_dispatch",
        "llm": "backend/orchestrator/llm_client.py::structured_output",
    },
    "LegalResearchAgent": {
        "file": "backend/orchestrator/executor.py",
        "procedure": "_agent_dispatch",
        "llm": "backend/orchestrator/llm_client.py::structured_output",
    },
    "InvestmentAdvisorAgent": {
        "file": "backend/orchestrator/executor.py",
        "procedure": "_agent_dispatch",
        "llm": "backend/orchestrator/llm_client.py::structured_output",
    },
    "ImpactCheckAgent": {
        "file": "backend/orchestrator/executor.py",
        "procedure": "_agent_dispatch",
        "llm": "backend/orchestrator/llm_client.py::structured_output",
    },
    "CitationGuardAgent": {
        "file": "backend/orchestrator/executor.py",
        "procedure": "_agent_dispatch",
        "llm": "backend/orchestrator/llm_client.py::structured_output",
    },
    "OutputFormatterAgent": {
        "file": "backend/orchestrator/executor.py",
        "procedure": "_dispatch_output_formatter",
        "llm": "backend/orchestrator/llm_client.py::complete_text",
    },
    "MemoryAgent": {
        "file": "backend/orchestrator/executor.py",
        "procedure": "_agent_dispatch",
        "llm": "backend/orchestrator/llm_client.py::structured_output",
    },
}


@dataclass
class Result:
    query: str
    passed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)
    journey: dict = field(default_factory=dict)

    @property
    def score(self) -> float:
        return len(self.passed) / max(len(self.passed) + len(self.failed), 1)

    def ok(self) -> bool:
        return len(self.failed) == 0


@dataclass
class TestCase:
    category: str
    name: str
    query: str
    kwargs: dict[str, Any] = field(default_factory=dict)


def _has_arabic(text: str) -> bool:
    return any("\u0600" <= c <= "\u06FF" for c in text)


def infer_case_lang(case: TestCase) -> str:
    cat = case.category.lower()
    if "arabic" in cat or " guides ar" in cat or cat.endswith(" ar)"):
        return "ar"
    if _has_arabic(case.query) and "english" not in cat:
        return "ar"
    return "en"


def case_to_export_dict(case: TestCase) -> dict[str, Any]:
    kw = dict(case.kwargs)
    out: dict[str, Any] = {
        "category": case.category,
        "name": case.name,
        "query": case.query,
        "lang": infer_case_lang(case),
        "session": kw.pop("session", "test-auto"),
    }
    for key in (
        "expect_intent",
        "expect_no_answer",
        "expect_retrieval_id",
        "expect_graph_tool",
        "expect_graph_facts",
        "sleep_before",
        "persona",
    ):
        if key in kw:
            out[key] = kw[key]
    return out


def _build_graph_facts_from_intermediate(intermediate: list) -> list:
    import sys

    sys.path.insert(0, str(ROOT / "backend"))
    from tools.legal_graph import build_graph_facts

    return build_graph_facts(intermediate or [])


def _graph_facts_valid(facts: list) -> bool:
    if not facts:
        return False
    return any(
        isinstance(f, dict) and (f.get("status") is not None or f.get("in_force") is not None)
        for f in facts
    )


def _preview(value: Any, max_len: int = 200) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= max_len else value[:max_len] + f"…({len(value)} chars)"
    if isinstance(value, list):
        if len(value) > 8:
            return [_preview(v, 120) for v in value[:8]] + [f"…+{len(value) - 8} more"]
        return [_preview(v, 120) for v in value]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in list(value.items())[:20]:
            out[k] = _preview(v, 120)
        if len(value) > 20:
            out["…"] = f"+{len(value) - 20} keys"
        return out
    return str(value)[:max_len]


def _summarize_tool_result(tool_name: Optional[str], tool_result: dict) -> dict:
    if not isinstance(tool_result, dict):
        return {"raw": _preview(tool_result)}

    summary: dict[str, Any] = {"tool": tool_result.get("tool", tool_name)}
    catalog = TOOL_CATALOG.get(tool_name or "", {})

    if tool_name == "rag_search":
        hits = tool_result.get("hits") or []
        collections = sorted({
            c
            for h in hits
            if isinstance(h, dict) and (c := h.get("collection")) is not None
        })
        summary.update({
            "hit_count": len(hits),
            "collections": collections,
            "dense_count": tool_result.get("dense_count"),
            "sparse_count": tool_result.get("sparse_count"),
            "fused_count": tool_result.get("fused_count"),
            "top_scores": [
                round(h.get("score", 0), 4)
                for h in hits[:5]
                if isinstance(h, dict)
            ],
            "sample_doc_ids": [
                (h.get("payload") or {}).get("doc_id")
                for h in hits[:3]
                if isinstance(h, dict)
            ],
            "error": tool_result.get("error"),
        })
    elif tool_name == "pg_law_lookup":
        laws = tool_result.get("laws") or tool_result.get("selected_laws") or []
        summary.update({
            "law_count": len(laws) if isinstance(laws, list) else 0,
            "sample_law_ids": [
                (l.get("law_id") if isinstance(l, dict) else str(l))
                for l in (laws[:5] if isinstance(laws, list) else [])
            ],
            "error": tool_result.get("error"),
        })
    elif tool_name == "investment_catalog":
        opps = tool_result.get("opportunities") or []
        summary.update({
            "opportunity_count": len(opps) if isinstance(opps, list) else 0,
            "error": tool_result.get("error"),
        })
    elif tool_name == "mem0_query":
        mems = tool_result.get("memories") or []
        summary.update({
            "memory_count": len(mems) if isinstance(mems, list) else 0,
            "error": tool_result.get("error"),
        })
    else:
        summary["payload_preview"] = _preview(tool_result)

    summary["catalog"] = catalog
    return summary


def _summarize_agent_result(agent_name: str, agent_result: Any) -> dict:
    if not isinstance(agent_result, dict):
        return {"raw": _preview(agent_result)}

    keys = list(agent_result.keys())
    body_preview = None
    for key in ("sections", "answer_en", "answer_ar", "body", "formatted_answer"):
        if key in agent_result:
            body_preview = _preview(agent_result.get(key), 180)
            break

    return {
        "agent": agent_name,
        "catalog": AGENT_CATALOG.get(agent_name, {}),
        "keys": keys[:15],
        "has_error": "error" in agent_result,
        "error": agent_result.get("error"),
        "section_count": len(agent_result.get("sections", [])) if isinstance(agent_result.get("sections"), list) else 0,
        "law_ref_count": len(agent_result.get("global_law_refs", [])) if isinstance(agent_result.get("global_law_refs"), list) else 0,
        "output_preview": body_preview,
    }


def build_journey_trace(
    *,
    case: TestCase,
    session: str,
    response: Optional[dict],
    http_status: Optional[int],
    elapsed_ms: float,
    error: Optional[str] = None,
    request_url: Optional[str] = None,
    path: str = "api",
) -> dict:
    """Build full query→result journey for test_results.json."""
    if request_url is None:
        request_url = (
            f"{ORCHESTRATOR}/api/query" if path == "browser" else f"{ORCHESTRATOR}/query"
        )
    journey: dict[str, Any] = {
        "test_name": case.name,
        "category": case.category,
        "session_id": session,
        "path": path,
        "architecture_pipeline": ARCHITECTURE_PIPELINE,
        "client_request": {
            "method": "POST",
            "url": request_url,
            "file": "tests/test_query_journey.py" if path == "api" else "frontend/e2e/journey.spec.ts",
            "procedure": "query",
            "body": {"query": case.query, "session_id": session},
            "timeout_seconds": TIMEOUT,
        },
        "client_response": {
            "http_status": http_status,
            "elapsed_ms": round(elapsed_ms, 1),
            "error": error,
        },
        "executed_steps": [],
        "planned_steps": [],
        "touchpoints": [],
        "apis_called": [request_url],
        "files_touched": [
            "tests/test_query_journey.py" if path == "api" else "frontend/e2e/journey.spec.ts",
            "backend/main_orchestrator.py",
            "backend/orchestrator/agent_orchestrator.py",
        ],
    }

    if not response:
        return journey

    journey["intent"] = response.get("intent")
    journey["persona"] = response.get("persona")
    journey["response_warnings"] = response.get("warnings", [])
    journey["correlation_id"] = response.get("correlation_id")
    journey["plan_profile"] = response.get("plan_profile")
    journey["confidence"] = response.get("confidence")
    journey["timing_summary"] = response.get("timing_summary")
    journey["refinement_rounds"] = [
        {
            "round": item.get("round"),
            "query": _preview(item.get("query"), 120),
            "confidence": item.get("confidence"),
            "stop_reason": item.get("stop_reason"),
            "hit_count": item.get("hit_count"),
            "retrieval_profile": item.get("retrieval_profile"),
            "dense_count": item.get("dense_count"),
            "sparse_count": item.get("sparse_count"),
        }
        for item in (response.get("intermediate") or [])
        if isinstance(item, dict) and item.get("step") == "refinement_round"
    ]
    journey["graph_facts"] = _build_graph_facts_from_intermediate(response.get("intermediate") or [])
    journey["retrieval_profile"] = response.get("retrieval_profile")
    journey["hybrid_stats"] = response.get("hybrid_stats")

    for step in response.get("steps") or []:
        if not isinstance(step, dict):
            continue
        tool_name = step.get("tool_name")
        agent_name = step.get("agent_name")
        entry = {
            "step_id": step.get("step_id"),
            "description": step.get("description"),
            "agent": agent_name,
            "agent_catalog": AGENT_CATALOG.get(agent_name or "", {}),
            "tool": tool_name,
            "tool_catalog": TOOL_CATALOG.get(tool_name or "", {}) if tool_name else None,
            "input_payload": _preview(step.get("input_payload", {}), 300),
        }
        journey["planned_steps"].append(entry)
        journey["files_touched"].append("backend/orchestrator/planner.py")
        if tool_name:
            journey["files_touched"].append(TOOL_CATALOG.get(tool_name, {}).get("file", ""))
            for api in TOOL_CATALOG.get(tool_name, {}).get("apis", []):
                journey["apis_called"].append(api)
        if agent_name:
            journey["files_touched"].append(AGENT_CATALOG.get(agent_name, {}).get("file", ""))

    for item in response.get("intermediate") or []:
        if not isinstance(item, dict):
            continue
        step_id = item.get("step_id")
        agent = item.get("agent")
        tool = item.get("tool")
        tool_result = item.get("tool_result") or {}
        agent_result = item.get("agent_result")

        executed = {
            "step_id": step_id,
            "step": item.get("step", "execute"),
            "agent": agent,
            "tool": tool,
            "duration_ms": item.get("duration_ms"),
            "tool_ms": item.get("tool_ms"),
            "agent_ms": item.get("agent_ms"),
            "hit_count": item.get("hit_count"),
            "top_score": item.get("top_score"),
            "llm_ms": item.get("llm_ms"),
            "prompt_tokens": item.get("prompt_tokens"),
            "completion_tokens": item.get("completion_tokens"),
            "query": _preview(item.get("query"), 120) if item.get("query") else None,
            "language_mode": item.get("language_mode"),
            "tool_summary": _summarize_tool_result(tool, tool_result) if tool else None,
            "agent_summary": _summarize_agent_result(agent or "", agent_result) if agent else None,
        }
        journey["executed_steps"].append(executed)

        journey["touchpoints"].append({
            "order": len(journey["touchpoints"]) + 1,
            "stage": "tool" if tool else "init" if step_id == 0 else "agent",
            "file": TOOL_CATALOG.get(tool or "", {}).get("file") if tool else AGENT_CATALOG.get(agent or "", {}).get("file"),
            "procedure": TOOL_CATALOG.get(tool or "", {}).get("procedure") if tool else AGENT_CATALOG.get(agent or "", {}).get("procedure"),
            "agent": agent,
            "tool": tool,
        })

    safe = response.get("safe_output") or {}
    journey["guardrails"] = {
        "file": "backend/orchestrator/guardrails.py",
        "procedure": "validate_final_output",
        "safe_output_keys": list(safe.keys()) if isinstance(safe, dict) else [],
        "section_count": len(safe.get("sections", [])) if isinstance(safe, dict) else 0,
        "global_law_ref_count": len(safe.get("global_law_refs", [])) if isinstance(safe, dict) else 0,
        "has_error": isinstance(safe, dict) and "error" in safe,
        "error": safe.get("error") if isinstance(safe, dict) else None,
    }
    journey["files_touched"].append("backend/orchestrator/guardrails.py")
    journey["files_touched"].append("backend/orchestrator/executor.py")

    journey["files_touched"] = sorted({f for f in journey["files_touched"] if f})
    journey["apis_called"] = list(dict.fromkeys(journey["apis_called"]))

    journey["outcome"] = {
        "intent": response.get("intent"),
        "body_chars": len(((safe.get("sections") or [{}])[0]).get("body", "")) if safe.get("sections") else 0,
        "law_refs": len(safe.get("global_law_refs", [])) if isinstance(safe, dict) else 0,
    }

    return journey


def journey_assert_to_response(journey_assert: dict, content: str = "") -> dict:
    """Rebuild orchestrator-shaped response from SSE journey_assert payload."""
    body = content or journey_assert.get("body") or ""
    return {
        "intent": journey_assert.get("intent"),
        "persona": journey_assert.get("persona"),
        "warnings": journey_assert.get("warnings", []),
        "correlation_id": journey_assert.get("correlation_id"),
        "plan_profile": journey_assert.get("plan_profile"),
        "confidence": journey_assert.get("confidence"),
        "timing_summary": journey_assert.get("timing_summary"),
        "intermediate": journey_assert.get("intermediate") or [],
        "steps": journey_assert.get("steps") or [],
        "retrieval_profile": journey_assert.get("retrieval_profile"),
        "hybrid_stats": journey_assert.get("hybrid_stats"),
        "safe_output": {
            "sections": [{"body": body}] if body else [],
            "global_law_refs": journey_assert.get("global_law_refs") or [],
            "warnings": journey_assert.get("safe_warnings") or [],
            **({"error": journey_assert["safe_error"]} if journey_assert.get("safe_error") else {}),
        },
    }


def validate_orchestrator_response(
    response: dict[str, Any],
    *,
    expect_intent: Optional[str] = None,
    expect_no_answer: bool = False,
    expect_retrieval_id: Optional[str] = None,
    expect_graph_tool: bool = False,
    expect_graph_facts: bool = False,
    http_status: Optional[int] = 200,
) -> Result:
    """Apply journey pass/fail rules to an orchestrator JSON or journey_assert-shaped response."""
    r = Result(query=response.get("_query", ""))
    r.raw = response

    if http_status != 200:
        r.failed.append(f"HTTP {http_status}")
        return r

    r.passed.append("HTTP 200")

    d = response
    safe = d.get("safe_output", {})
    intent = d.get("intent", "")
    secs = safe.get("sections", [])
    grefs = safe.get("global_law_refs", [])
    warns = safe.get("warnings", [])

    if intent:
        r.passed.append(f"intent={intent}")
    else:
        r.failed.append("intent missing")

    if expect_intent and intent != expect_intent:
        r.failed.append(f"intent mismatch: got {intent}, want {expect_intent}")
    elif expect_intent:
        r.passed.append(f"intent match ({expect_intent})")

    if secs and secs[0].get("body"):
        body = secs[0]["body"]
        r.passed.append(f"body present ({len(body)} chars)")
    else:
        r.failed.append("empty body")

    if secs and "{'" in str(secs[0].get("body", "")):
        r.failed.append("body contains raw dict string")
    elif secs:
        r.passed.append("body is clean text")

    legal_intents = {"law_lookup", "legal_analysis", "tax_query", "compliance_check"}
    if intent in legal_intents:
        if grefs:
            r.passed.append(f"law_refs present ({len(grefs)})")
        else:
            r.warnings.append("no global_law_refs (may be OK if corpus empty)")

    if not warns:
        r.passed.append("no guardrail warnings")
    else:
        r.warnings.append(f"guardrail warnings: {warns}")

    if "error" in safe:
        r.failed.append(f"safe_output.error={safe['error']}")
    else:
        r.passed.append("no error field")

    if expect_no_answer:
        if not grefs:
            r.passed.append("out-of-scope: no law_refs (correct)")
        else:
            r.warnings.append("out-of-scope query returned law_refs")

    if expect_retrieval_id:
        found_ids: list[str] = []
        for step in d.get("intermediate") or []:
            tr = (step or {}).get("tool_result") or {}
            for hit in tr.get("hits") or []:
                pl = (hit or {}).get("payload") or {}
                did = pl.get("document_id") or pl.get("doc_id") or ""
                if did:
                    found_ids.append(str(did))
        if any(expect_retrieval_id in fid for fid in found_ids):
            r.passed.append(f"retrieval_id match ({expect_retrieval_id})")
        else:
            r.failed.append(f"retrieval_id {expect_retrieval_id} not in top hits")

    if expect_graph_tool:
        graph_tools = {"get_article_by_id", "get_amendment_chain", "check_law_status"}
        found_graph = any(
            (step or {}).get("tool") in graph_tools
            or ((step or {}).get("tool_result") or {}).get("tool") in graph_tools
            for step in d.get("intermediate") or []
        )
        if found_graph:
            r.passed.append("graph tool step present")
        else:
            r.warnings.append("expected graph tool step not in intermediate")

    if expect_graph_facts:
        facts = _build_graph_facts_from_intermediate(d.get("intermediate") or [])
        if _graph_facts_valid(facts):
            r.passed.append("graph_facts present with status")
        else:
            r.failed.append("expected graph_facts with status/in_force not found")

    if d.get("correlation_id"):
        r.passed.append("correlation_id present")
    if d.get("timing_summary"):
        r.passed.append("timing_summary present")

    return r


def validate_ui_dom(
    dom: dict[str, Any],
    *,
    lang: str,
    sse_had_extraction: bool,
    sse_had_sources: bool,
) -> tuple[list[str], list[str]]:
    """Browser-only checks. Returns (passed, failed) lists."""
    passed: list[str] = []
    failed: list[str] = []

    content_len = dom.get("answer_length") or 0
    if content_len > 0:
        passed.append(f"ui answer visible ({content_len} chars)")
    else:
        failed.append("ui answer empty")

    if dom.get("system_error"):
        failed.append(f"ui system error: {dom['system_error']}")

    if sse_had_extraction:
        steps = dom.get("extraction_step_count") or 0
        if steps >= 1:
            passed.append(f"ui extraction panel ({steps} steps)")
        else:
            failed.append("ui extraction panel missing despite SSE extraction")

    if sse_had_sources:
        src = dom.get("sources_count") or 0
        if src >= 1:
            passed.append(f"ui sources panel ({src} sources)")
        else:
            failed.append("ui sources panel missing despite SSE sources")

    if lang == "ar":
        if dom.get("markdown_dir") == "rtl":
            passed.append("ui rtl markdown")
        else:
            failed.append(f"ui expected rtl markdown, got dir={dom.get('markdown_dir')}")

    return passed, failed


def build_test_cases() -> list[TestCase]:
    sid = "memory-test-001"
    cases = [
        TestCase("CAT 1 — Pure Legal (Arabic)", "tax_evasion_ar", "ما هي عقوبة التهرب الضريبي في سوريا؟", {"session": "cat1", "expect_intent": "tax_query"}),
        TestCase("CAT 1 — Pure Legal (Arabic)", "invest_art5_ar", "ما نص المادة الخامسة من قانون الاستثمار رقم 18؟", {"session": "cat1", "expect_intent": "law_lookup"}),
        TestCase("CAT 1 — Pure Legal (Arabic)", "foreign_property", "هل يجوز للأجنبي تملك عقار في سوريا؟", {"session": "cat1"}),
        TestCase("CAT 1 — Pure Legal (Arabic)", "worker_rights", "ما هي حقوق العامل عند الفصل التعسفي؟", {"session": "cat1"}),
        TestCase("CAT 1 — Pure Legal (Arabic)", "decree_vs_law", "ما الفرق بين المرسوم والقانون في التشريع السوري؟", {"session": "cat1"}),
        TestCase("CAT 1 — Pure Legal (Arabic)", "jsc_conditions", "ما هي شروط تأسيس شركة مساهمة في سوريا؟", {"session": "cat1"}),
        TestCase("CAT 1 — Pure Legal (Arabic)", "penal_code_date", "متى صدر قانون العقوبات السوري وما آخر تعديل عليه؟", {"session": "cat1"}),
        TestCase("CAT 2 — Pure Legal (English)", "contract_breach", "What are the penalties for breach of contract under Syrian civil law?", {"session": "cat2"}),
        TestCase("CAT 2 — Pure Legal (English)", "tax_exempt_en", "What does Investment Law 18/2010 say about tax exemptions?", {"session": "cat2", "expect_intent": "law_lookup"}),
        TestCase("CAT 2 — Pure Legal (English)", "constitution", "Which articles of the Syrian constitution protect property rights?", {"session": "cat2"}),
        TestCase("CAT 2 — Pure Legal (English)", "limitations", "What is the statute of limitations for commercial disputes in Syria?", {"session": "cat2"}),
        TestCase("CAT 2 — Pure Legal (English)", "labor_amended", "Has the labor law been amended since 2011?", {"session": "cat2"}),
        TestCase("CAT 2 — Pure Legal (English)", "inv_court", "What court has jurisdiction over investment disputes?", {"session": "cat2"}),
        TestCase("CAT 3 — Business Guides (Arabic)", "register_co_ar", "كيف أسجل شركة في سوريا؟", {"session": "cat3"}),
        TestCase("CAT 3 — Business Guides (Arabic)", "banking_lic_ar", "ما هي خطوات الحصول على ترخيص مصرفي؟", {"session": "cat3"}),
        TestCase("CAT 3 — Business Guides (Arabic)", "oil_invest_ar", "كيف يمكن الاستثمار في قطاع النفط السوري؟", {"session": "cat3"}),
        TestCase("CAT 3 — Business Guides (Arabic)", "realestate_ar", "ما هي متطلبات الاستثمار العقاري للأجانب؟", {"session": "cat3"}),
        TestCase("CAT 3 — Business Guides (Arabic)", "telecom_ar", "ما الإجراءات المطلوبة لإنشاء شركة اتصالات؟", {"session": "cat3"}),
        TestCase("CAT 4 — Business Guides (English)", "register_co_en", "What are the steps to register a company in Syria?", {"session": "cat4"}),
        TestCase("CAT 4 — Business Guides (English)", "banking_lic_en", "How do I obtain a banking license in Syria?", {"session": "cat4"}),
        TestCase("CAT 4 — Business Guides (English)", "electricity_inv", "What incentives exist for foreign investors in the electricity sector?", {"session": "cat4"}),
        TestCase("CAT 4 — Business Guides (English)", "realestate_en", "What is the process for acquiring real estate as a foreign investor?", {"session": "cat4"}),
        TestCase("CAT 4 — Business Guides (English)", "telecom_permits", "What permits are required to operate in the telecom sector?", {"session": "cat4"}),
        TestCase("CAT 5 — Cross-Domain (both collections)", "cross_invest_en", "What laws govern foreign investment and what are the registration steps?", {"session": "cat5"}),
        TestCase("CAT 5 — Cross-Domain (both collections)", "cross_invest_ar", "ما القوانين الناظمة للاستثمار الأجنبي وما إجراءات التسجيل؟", {"session": "cat5"}),
        TestCase("CAT 5 — Cross-Domain (both collections)", "unlicensed_bank", "What are the legal penalties for operating a bank without a license?", {"session": "cat5"}),
        TestCase("CAT 5 — Cross-Domain (both collections)", "jsc_define", "How does Syrian law define a joint-stock company and how is one formed?", {"session": "cat5"}),
        TestCase("CAT 6 — Bilingual / Code-Switching", "codemix_tax", "What does قانون الاستثمار say about tax exemptions?", {"session": "cat6"}),
        TestCase("CAT 6 — Bilingual / Code-Switching", "codemix_art5", "مادة 5 of Investment Law 18 — ما هو نصها؟", {"session": "cat6"}),
        TestCase("CAT 6 — Bilingual / Code-Switching", "codemix_labor", "Syrian labor law — متى يحق للعامل التعويض؟", {"session": "cat6"}),
        TestCase("CAT 7 — Amended / Repealed Laws", "inv18_amended", "Has Investment Law 18/2010 been amended?", {"session": "cat7", "expect_graph_tool": True, "expect_graph_facts": True}),
        TestCase("CAT 7 — Amended / Repealed Laws", "companies_old", "What replaced the old companies law in Syria?", {"session": "cat7"}),
        TestCase("CAT 7 — Amended / Repealed Laws", "civil_code_1949", "Is the 1949 civil code still in force?", {"session": "cat7", "expect_graph_tool": True, "expect_graph_facts": True}),
        TestCase("CAT 7 — Amended / Repealed Laws", "inv10_status_ar", "ما هو الوضع الحالي لقانون الاستثمار رقم 10 لعام 1991؟", {"session": "cat7", "expect_graph_tool": True, "expect_graph_facts": True}),
        TestCase("CAT 7 — Amended / Repealed Laws", "labor_amended", "Has the labor law been amended since 2011?", {"session": "cat7", "expect_graph_tool": True, "expect_graph_facts": True}),
        TestCase("CAT 8 — Multi-Turn Memory", "mem_t1", "What does Investment Law 18 say about foreign investor guarantees?", {"session": sid}),
        TestCase("CAT 8 — Multi-Turn Memory", "mem_t2", "What are the penalties if those guarantees are violated?", {"session": sid, "sleep_before": 1}),
        TestCase("CAT 8 — Multi-Turn Memory", "mem_t3", "And which court handles such cases?", {"session": sid, "sleep_before": 1}),
        TestCase("CAT 8 — Multi-Turn Memory", "mem_t4", "Can you summarize everything you told me in this session?", {"session": sid, "sleep_before": 1}),
        TestCase("CAT 9 — Edge Cases", "crypto_oos", "What is the Syrian law on cryptocurrency?", {"session": "edge", "expect_no_answer": True}),
        TestCase("CAT 9 — Edge Cases", "very_short", "عقوبات", {"session": "edge"}),
        TestCase("CAT 9 — Edge Cases", "non_syrian", "What does Lebanese commercial law say about this?", {"session": "edge"}),
        TestCase(
            "CAT 9 — Edge Cases",
            "complex_long",
            "What are all the legal requirements, procedural steps, tax implications, "
            "and dispute resolution mechanisms for a foreign company wishing to establish "
            "a wholly-owned subsidiary in Syria's banking sector under current Syrian law as of 2026?",
            {"session": "edge"},
        ),
    ]
    for cat, name, q, kw in expanded_case_tuples():
        cases.append(TestCase(cat, name, q, kw))
    return cases


def result_to_dict(r: Result, case: Optional[TestCase] = None) -> dict:
    d = {
        "query": r.query,
        "ok": r.ok(),
        "score": round(r.score, 2),
        "passed": r.passed,
        "failed": r.failed,
        "warnings": r.warnings,
        "journey": r.journey,
    }
    if case:
        d["test_name"] = case.name
        d["category"] = case.category
    elif r.journey:
        d["test_name"] = r.journey.get("test_name")
        d["category"] = r.journey.get("category")
    return d


def merge_results(existing: list[dict], new_results: list[tuple[TestCase, Result]]) -> list[dict]:
    by_query = {item["query"]: item for item in existing}
    for case, r in new_results:
        by_query[r.query] = result_to_dict(r, case)
    return list(by_query.values())


def write_report(
    results: list[tuple[TestCase, Result]],
    report_path: Path,
    *,
    merge_from: Optional[Path] = None,
    path_label: str = "api",
) -> None:
    result_dicts = [result_to_dict(r, case) for case, r in results]
    if merge_from and merge_from.is_file():
        existing = json.loads(merge_from.read_text(encoding="utf-8")).get("results", [])
        result_dicts = merge_results(existing, results)

    total = len(result_dicts)
    passed = sum(1 for item in result_dicts if item.get("ok"))
    failed = total - passed
    avg = sum(item.get("score", 0) for item in result_dicts) / max(total, 1)

    report = {
        "total": total,
        "passed": passed,
        "failed": failed,
        "avg_score": round(avg, 3),
        "timeout_seconds": TIMEOUT,
        "orchestrator_url": ORCHESTRATOR,
        "qdrant_url": QDRANT,
        "path": path_label,
        "architecture_pipeline": ARCHITECTURE_PIPELINE,
        "tool_catalog": TOOL_CATALOG,
        "agent_catalog": AGENT_CATALOG,
        "results": result_dicts,
    }
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
