from __future__ import annotations
import asyncio
import hashlib
import json
import logging
import time
import os
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, Response, JSONResponse
from pydantic import BaseModel, Field, ValidationError

from tools.text_clean import clean_display_text
from orchestrator.schemas import OrchestratorRequest, OrchestratorResponse, Persona
from orchestrator.agent_orchestrator import handle_query, EmbedUnavailableError
from orchestrator.guardrails import GuardrailViolation
from orchestrator.tracing import new_correlation_id
from orchestrator.metrics import observe_query, render_metrics
from orchestrator.auth import (
    create_session_token,
    verify_google_token,
    verify_session_token,
)
from orchestrator.db import (
    append_message,
    close_pool,
    delete_session,
    get_pool,
    get_thread_messages,
    get_user_by_id,
    init_db,
    insert_query_audit,
    insert_query_feedback,
    list_user_sessions,
    touch_session,
    upsert_user,
)

logger = logging.getLogger(__name__)

_RATE_BUCKETS: dict[str, list[float]] = defaultdict(list)
_RATE_LIMIT = int(os.getenv("RATE_LIMIT_PER_MINUTE", "60"))
_RATE_WINDOW = 60.0


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        init_db()
    except Exception as e:
        logger.warning("DB init skipped or failed: %s", e)
    yield
    close_pool()


app = FastAPI(title="Syrian Legal AI — Orchestrator", version="2.0.0", lifespan=lifespan)

def _cors_origins() -> list[str]:
    defaults = ["http://localhost:5173", "http://localhost:3000", "http://localhost:4173"]
    extra = os.getenv("CORS_ORIGINS", "")
    if extra.strip():
        defaults.extend(o.strip() for o in extra.split(",") if o.strip())
    return list(dict.fromkeys(defaults))


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    if request.url.path in ("/health", "/ready", "/metrics"):
        return await call_next(request)
    client_key = request.headers.get("x-user-id")
    if not client_key:
        auth = request.headers.get("authorization") or ""
        if auth.startswith("Bearer "):
            try:
                client_key = verify_session_token(auth.split(" ", 1)[1])
            except ValueError:
                client_key = None
    if not client_key:
        client_key = request.client.host if request.client else "unknown"
    now = time.time()
    bucket = _RATE_BUCKETS[client_key]
    _RATE_BUCKETS[client_key] = [t for t in bucket if now - t < _RATE_WINDOW]
    if len(_RATE_BUCKETS[client_key]) >= _RATE_LIMIT:
        from fastapi.responses import JSONResponse
        return JSONResponse(
            status_code=429,
            content={"detail": "Rate limit exceeded"},
            headers={"Retry-After": "60"},
        )
    _RATE_BUCKETS[client_key].append(now)
    return await call_next(request)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.time()
    response = await call_next(request)
    logger.info(
        "%s %s → %d (%.2fs)",
        request.method, request.url.path,
        response.status_code, time.time() - start,
    )
    return response


# ── Health ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok", "service": "orchestrator"}


@app.get("/metrics")
def metrics():
    body, content_type = render_metrics()
    return Response(content=body, media_type=content_type)


@app.get("/ready")
def ready():
    import httpx

    checks: dict = {}
    collection = os.getenv("QDRANT_COLLECTION", "sovereign_legal_nodes")

    try:
        from tools.qdrant_connect import qdrant_http_headers, qdrant_url as _qdrant_base_url

        with httpx.Client(timeout=5.0) as client:
            r = client.get(
                f"{_qdrant_base_url()}/collections/{collection}",
                headers=qdrant_http_headers(),
            )
            r.raise_for_status()
            count = r.json().get("result", {}).get("points_count", 0)
        checks["qdrant"] = {"ok": count >= 1, "points": count}
    except Exception as e:
        checks["qdrant"] = {"ok": False, "error": str(e)}

    try:
        from tools.embeddings import check_embed_ready
        checks["ollama_embed"] = check_embed_ready()
    except Exception as e:
        checks["ollama_embed"] = {"ok": False, "error": str(e)}

    try:
        get_pool()
        checks["postgres"] = {"ok": True}
    except Exception as e:
        checks["postgres"] = {"ok": False, "error": str(e)}

    all_ok = all(v.get("ok") for v in checks.values())
    if not all_ok:
        return {"status": "not_ready", "checks": checks}
    return {"status": "ready", "checks": checks}


# ── Auth (consolidated from Stack B :8000) ────────────────────────────────────

class GoogleAuthPayload(BaseModel):
    id_token: str


def get_current_user(authorization: str | None = Header(None)) -> str | None:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization.split(" ", 1)[1]
    try:
        return verify_session_token(token)
    except ValueError:
        return None


@app.post("/api/auth/google")
def auth_google(payload: GoogleAuthPayload):
    try:
        user_info = verify_google_token(payload.id_token)
        user = upsert_user(user_info)
        session_token = create_session_token(user["id"])
        return {"token": session_token, "user": user}
    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e)) from e
    except Exception as e:
        logger.exception("auth_google failed")
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/api/auth/me")
def auth_me(user_id: str | None = Depends(get_current_user)):
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user = get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@app.post("/api/auth/logout")
def logout():
    return {"status": "logged_out"}


# ── Query API ─────────────────────────────────────────────────────────────────

def _audit_query(req: OrchestratorRequest, result: OrchestratorResponse) -> None:
    try:
        from tools.rag_search import access_tiers_from_metadata

        doc_ids: list[str] = []
        law_ids: list[str] = []
        graph_bits: list[str] = []
        refinement_rounds = 0
        for step in result.intermediate or []:
            if (step or {}).get("step") == "refinement_round":
                refinement_rounds += 1
            tr = (step or {}).get("tool_result") or {}
            for hit in tr.get("hits") or []:
                pl = (hit or {}).get("payload") or {}
                did = pl.get("document_id") or pl.get("doc_id")
                if did:
                    doc_ids.append(str(did))
            if tr.get("tool") in ("check_law_status", "get_amendment_chain"):
                lid = tr.get("law_id") or tr.get("document_id")
                st = tr.get("status")
                if lid:
                    graph_bits.append(f"{lid}:{st or 'unknown'}")
            ar = (step or {}).get("agent_result") or {}
            for ref in (ar.get("law_refs_display") or ar.get("global_law_refs") or [])[:5]:
                if isinstance(ref, dict) and ref.get("law_id"):
                    law_ids.append(str(ref["law_id"]))
        safe = result.safe_output if isinstance(result.safe_output, dict) else {}
        for ref in (safe.get("law_refs_display") or safe.get("global_law_refs") or [])[:10]:
            if isinstance(ref, dict) and ref.get("law_id"):
                law_ids.append(str(ref["law_id"]))
        meta = req.metadata or {}
        qhash = hashlib.sha256(req.query.encode()).hexdigest()
        insert_query_audit(
            user_id=req.user_id,
            session_id=req.session_id,
            correlation_id=result.correlation_id,
            query_hash=qhash,
            source_doc_ids=list(dict.fromkeys(doc_ids))[:20],
            intent=result.intent.value if hasattr(result.intent, "value") else str(result.intent),
            tenant_id=meta.get("tenant_id"),
            access_tiers=access_tiers_from_metadata(meta),
            plan_profile=getattr(result, "plan_profile", None) or meta.get("plan_profile"),
            hybrid_stats=getattr(result, "hybrid_stats", None) or meta.get("hybrid_stats"),
            graph_facts_summary="; ".join(graph_bits[:8]) or None,
            refinement_rounds=refinement_rounds,
            top_law_ids=list(dict.fromkeys(law_ids))[:20],
            risk_tags=list(meta.get("risk_tags") or []),
        )
    except Exception as e:
        logger.warning("query audit failed: %s", e)


@app.post("/query", response_model=OrchestratorResponse)
def query(req: OrchestratorRequest):
    correlation_id = (req.metadata or {}).get("correlation_id") or new_correlation_id()
    if req.metadata is None:
        req.metadata = {}
    req.metadata["correlation_id"] = correlation_id
    t0 = time.perf_counter()
    try:
        result = handle_query(req)
        _audit_query(req, result)
        observe_query(
            result.intent.value if hasattr(result.intent, "value") else str(result.intent),
            result.plan_profile or "unknown",
            time.perf_counter() - t0,
            tenant_id=(req.metadata or {}).get("tenant_id"),
        )
        return result
    except EmbedUnavailableError as e:
        raise HTTPException(
            status_code=503,
            detail={"error": "embedding_unavailable", "message": str(e)},
            headers={"Retry-After": "60"},
        ) from e
    except GuardrailViolation as e:
        raise HTTPException(status_code=422, detail={"guardrail_violations": e.violations})
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=e.errors())
    except Exception:
        logger.exception("Unhandled error in POST /query correlation_id=%s", correlation_id)
        raise HTTPException(status_code=500, detail="Internal server error")


class FeedbackRequest(BaseModel):
    rating: int = Field(..., description="-1 thumbs down, +1 thumbs up")
    comment: str | None = None
    session_id: str | None = None
    correlation_id: str | None = None
    reason: str | None = Field(None, description="wrong_law | incomplete | other")
    query_text: str | None = None


@app.post("/api/feedback")
def api_feedback(
    payload: FeedbackRequest,
    user_id: str | None = Depends(get_current_user),
):
    if payload.rating not in (-1, 1):
        raise HTTPException(status_code=400, detail="rating must be -1 or 1")
    try:
        insert_query_feedback(
            user_id=user_id,
            session_id=payload.session_id,
            correlation_id=payload.correlation_id,
            rating=payload.rating,
            comment=payload.comment,
            reason=payload.reason,
            query_text=payload.query_text,
        )
        return {"status": "ok"}
    except Exception as e:
        logger.exception("feedback insert failed")
        raise HTTPException(status_code=500, detail=str(e)) from e


class FrontendQueryRequest(BaseModel):
    text: str
    lang: str = "en"
    user_id: str = "guest"
    thread_id: str = ""
    persona: str = "general"


def _sse(data: dict) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


def _resolve_persona(raw: str) -> Persona:
    try:
        return Persona(raw)
    except ValueError:
        return Persona.GENERAL


def _extract_answer_content(lang: str, ro: dict, so: dict) -> str:
    """Pick natural-language answer for the active UI language."""
    prefer_ar = (lang or "en").startswith("ar")

    def _from(d: dict) -> str:
        if not isinstance(d, dict):
            return ""
        if prefer_ar:
            primary = d.get("answer_ar") or ""
            fallback = d.get("answer_en") or ""
        else:
            primary = d.get("answer_en") or ""
            fallback = d.get("answer_ar") or ""
        if primary:
            return str(primary)
        if d.get("sections"):
            bodies = [s.get("body", "") for s in d["sections"] if isinstance(s, dict)]
            joined = "\n\n".join(b for b in bodies if b)
            if joined:
                return joined
        return str(fallback or "")

    content = _from(so) or _from(ro)
    return content or ""


def _build_extraction_trace(result, lang: str) -> list[dict]:
    """Human-readable agent/tool steps for UI transparency."""
    prefer_ar = (lang or "en").startswith("ar")
    labels = {
        "pg_law_lookup": ("بحث في فهرس القوانين", "Law catalog lookup"),
        "rag_search": ("استرجاع النصوص", "Document retrieval"),
        "check_law_status": ("فحص حالة القانون", "Law status check"),
        "get_amendment_chain": ("سلسلة التعديلات", "Amendment chain"),
        "get_article_by_id": ("جلب مادة قانونية", "Fetch article"),
        "investment_catalog": ("كتالوج الفرص", "Opportunity catalog"),
        "search_case_law": ("بحث في الاجتهاد", "Case-law search"),
        "InvestmentAdvisorAgent": ("صياغة الرأي الاستشاري", "Advisory synthesis"),
        "LegalResearchAgent": ("البحث القانوني", "Legal research"),
        "OutputFormatterAgent": ("تجميع الإجابة", "Answer assembly"),
        "CitationGuardAgent": ("التحقق من الاستشهادات", "Citation check"),
        "RetrievalPassAgent": ("تمرير النتائج", "Retrieval pass"),
        "LawGraphAgent": ("أدوات الرسم القانوني", "Law graph tools"),
        "ImpactCheckAgent": ("تحليل الأثر", "Impact analysis"),
    }
    steps_out: list[dict] = []
    for step in result.intermediate or []:
        if not isinstance(step, dict):
            continue
        if step.get("step_id") == 0:
            continue
        tool = step.get("tool")
        agent = step.get("agent")
        if not tool and not agent:
            continue
        tr = step.get("tool_result") or {}
        ar = step.get("agent_result") or {}
        key = tool or agent or "step"
        label_ar, label_en = labels.get(key, (key, key))
        label = label_ar if prefer_ar else label_en
        detail = ""
        if tool == "pg_law_lookup":
            n = len([l for l in (tr.get("laws") or []) if isinstance(l, dict) and "error" not in l])
            detail = (f"تمت مطابقة {n} قانون/قوانين" if prefer_ar else f"Matched {n} law(s)")
        elif tool == "rag_search":
            n = len(tr.get("hits") or [])
            detail = (f"تم استرجاع {n} مقطع/مقاطع" if prefer_ar else f"Retrieved {n} passage(s)")
        elif tool == "check_law_status":
            detail = f"{tr.get('document_id') or ''}: {tr.get('status') or ''}".strip(": ")
        elif tool == "get_amendment_chain":
            n = len(tr.get("chain") or [])
            detail = (f"{n} عقدة في السلسلة" if prefer_ar else f"{n} node(s) in chain")
        elif tool == "investment_catalog":
            n = len(tr.get("opportunities") or [])
            detail = (f"{n} فرصة" if prefer_ar else f"{n} opportunity card(s)")
        elif agent == "InvestmentAdvisorAgent" and not tool:
            detail = ("صياغة إجابة من المصادر" if prefer_ar else "Generated answer from sources")
        elif agent == "OutputFormatterAgent":
            if ar.get("light_format"):
                detail = ("تجميع من الحقائق والمصادر دون إعادة صياغة طويلة" if prefer_ar else "Assembled from facts and sources (no long rewrite)")
            else:
                detail = ("تنسيق الإجابة النهائية" if prefer_ar else "Formatted final answer")
        elif agent == "CitationGuardAgent":
            detail = ("التحقق من المراجع" if prefer_ar else "Validated citations")
        elif agent == "LegalResearchAgent":
            detail = ("تلخيص قانوني للمقاطع المسترجعة" if prefer_ar else "Synthesized retrieved passages")

        steps_out.append({
            "step": step.get("step_id"),
            "agent": agent,
            "tool": tool,
            "label": label,
            "detail": detail,
            "duration_ms": step.get("duration_ms"),
            "hits": step.get("hit_count"),
        })
    return steps_out


def _slim_hit(hit: dict) -> dict:
    if not isinstance(hit, dict):
        return {}
    pl = hit.get("payload") or {}
    return {
        "score": hit.get("score"),
        "collection": hit.get("collection"),
        "payload": {
            "document_id": pl.get("document_id"),
            "doc_id": pl.get("doc_id"),
            "law_id": pl.get("law_id"),
        },
    }


def _slim_intermediate(intermediate: list | None) -> list[dict]:
    out: list[dict] = []
    for step in intermediate or []:
        if not isinstance(step, dict):
            continue
        tr = step.get("tool_result") or {}
        slim_tr = dict(tr)
        if isinstance(slim_tr.get("hits"), list):
            slim_tr["hits"] = [_slim_hit(h) for h in slim_tr["hits"][:20]]
        out.append({
            "step_id": step.get("step_id"),
            "step": step.get("step"),
            "agent": step.get("agent"),
            "tool": step.get("tool"),
            "tool_result": slim_tr,
            "agent_result": step.get("agent_result") if isinstance(step.get("agent_result"), dict) else None,
            "duration_ms": step.get("duration_ms"),
            "hit_count": step.get("hit_count"),
        })
    return out


def _build_journey_assert(result, content: str, so: dict, ro: dict) -> dict:
    """Test-only payload for Playwright journey validation (JOURNEY_UI_TEST=1)."""
    intent = result.intent.value if hasattr(result.intent, "value") else str(result.intent)
    steps_raw = getattr(result, "steps", None) or []
    steps_out: list[dict] = []
    for s in steps_raw:
        if hasattr(s, "model_dump"):
            steps_out.append(s.model_dump())
        elif isinstance(s, dict):
            steps_out.append(s)
    return {
        "intent": intent,
        "persona": getattr(result, "persona", None),
        "warnings": getattr(result, "warnings", []) or [],
        "correlation_id": result.correlation_id,
        "plan_profile": result.plan_profile,
        "confidence": result.confidence,
        "timing_summary": getattr(result, "timing_summary", None),
        "intermediate": _slim_intermediate(result.intermediate),
        "steps": steps_out,
        "retrieval_profile": getattr(result, "retrieval_profile", None),
        "hybrid_stats": getattr(result, "hybrid_stats", None),
        "body": content,
        "global_law_refs": (so.get("global_law_refs") or []) if isinstance(so, dict) else [],
        "safe_warnings": (so.get("warnings") or []) if isinstance(so, dict) else [],
        "safe_error": so.get("error") if isinstance(so, dict) else None,
    }


def _build_sse_sources(result, lang: str) -> list[dict]:
    """Merge citation refs with RAG snippet previews for the UI sources panel."""
    ro = result.raw_output if isinstance(result.raw_output, dict) else {}
    so = result.safe_output if isinstance(result.safe_output, dict) else {}

    refs = (
        ro.get("law_refs_display")
        or so.get("law_refs_display")
        or ro.get("global_law_refs")
        or so.get("global_law_refs")
        or []
    )

    snippet_by_doc: dict[str, str] = {}
    title_by_doc: dict[str, str] = {}
    article_by_doc: dict[str, str] = {}
    pg_order: list[str] = []

    import re
    _pub = re.compile(r"ينشر\s*هذا\s*القانون\s*في\s*الجريدة|رئيس\s*الجمهورية", re.I)

    for step in result.intermediate or []:
        if not isinstance(step, dict):
            continue
        tr = step.get("tool_result") or {}
        if tr.get("tool") == "pg_law_lookup":
            for row in tr.get("laws") or []:
                if not isinstance(row, dict) or row.get("error"):
                    continue
                doc_id = str(row.get("id") or "")
                if not doc_id:
                    continue
                if doc_id not in pg_order:
                    pg_order.append(doc_id)
                title_by_doc.setdefault(
                    doc_id,
                    str((row.get("title_ar") if lang == "ar" else row.get("title_en"))
                        or row.get("title_en") or row.get("title_ar") or doc_id),
                )
                summary = (
                    (row.get("summary_ar") if lang == "ar" else row.get("summary_en"))
                    or row.get("summary_en")
                    or row.get("summary_ar")
                    or ""
                )
                if summary:
                    snippet_by_doc[doc_id] = clean_display_text(str(summary)[:500])
            continue
        if tr.get("tool") != "rag_search":
            continue
        for hit in tr.get("hits") or []:
            if not isinstance(hit, dict):
                continue
            pl = hit.get("payload") or {}
            doc_id = str(pl.get("document_id") or pl.get("doc_id") or "")
            if not doc_id:
                continue
            raw_text = (
                (pl.get("text_arabic") or pl.get("summary_ar") or pl.get("text_english") or pl.get("summary_en") or "")
                if lang == "ar"
                else (pl.get("text_english") or pl.get("summary_en") or pl.get("text_arabic") or pl.get("summary_ar") or "")
            )
            text_snip = clean_display_text(raw_text[:500]) if raw_text else ""
            if text_snip and not _pub.search(text_snip):
                if doc_id not in snippet_by_doc or _pub.search(snippet_by_doc.get(doc_id, "") or ""):
                    snippet_by_doc[doc_id] = text_snip
            if doc_id not in title_by_doc:
                t = pl.get("title_ar") if lang == "ar" else (pl.get("title_en") or pl.get("title_ar"))
                title_by_doc[doc_id] = str(t or doc_id)
            art = str(pl.get("article_number") or "")
            if art and art != "overview" and doc_id not in article_by_doc:
                article_by_doc[doc_id] = art

    ordered_ids: list[str] = list(pg_order)
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        lid = str(ref.get("law_id") or ref.get("document_id") or "")
        if lid and lid not in ordered_ids:
            ordered_ids.append(lid)
    for doc_id in snippet_by_doc:
        if doc_id not in ordered_ids:
            ordered_ids.append(doc_id)

    out: list[dict] = []
    seen: set[str] = set()
    has_tax_evasion = any("TAX_EVASION" in x.upper() for x in ordered_ids)
    for lid in ordered_ids:
        if not lid or lid in seen:
            continue
        if has_tax_evasion and "CUSTOMS" in lid.upper():
            continue
        seen.add(lid)
        ref = next((r for r in refs if isinstance(r, dict) and str(r.get("law_id") or "") == lid), {})
        title = ref.get("title_ar") if lang == "ar" else (ref.get("title_en") or ref.get("title_ar"))
        out.append({
            "law_id": lid,
            "law_number": str(ref.get("law_number") or ""),
            "article": str(ref.get("article") or article_by_doc.get(lid, "")),
            "title": str(title or title_by_doc.get(lid) or lid),
            "snippet": clean_display_text(snippet_by_doc.get(lid, "")),
        })

    return out[:5]


def _resolve_request_lang(body_lang: str, accept_language: str | None) -> str:
    """Prefer explicit body lang; fall back to Accept-Language (e.g. from /ar route)."""
    if body_lang and body_lang != "en":
        return body_lang
    if accept_language:
        primary = accept_language.split(",")[0].strip().split("-")[0].lower()
        if primary in ("ar", "en"):
            return primary
    return body_lang or "en"


@app.post("/api/query")
async def api_query_sse(
    req: FrontendQueryRequest,
    accept_language: str | None = Header(None, alias="Accept-Language"),
):
    lang = _resolve_request_lang(req.lang, accept_language)
    thread_id = req.thread_id.strip() or str(uuid.uuid4())
    user_id = req.user_id if req.user_id not in ("guest", "anonymous", "") else "guest"
    title = req.text[:40] + "..." if len(req.text) > 40 else req.text

    try:
        touch_session(thread_id, user_id, title, lang)
        orch_req = OrchestratorRequest(
            query=req.text,
            session_id=thread_id,
            user_id=user_id if user_id != "guest" else None,
            lang=lang,
            persona=_resolve_persona(req.persona),
            metadata={"correlation_id": new_correlation_id()},
        )
        t0 = time.perf_counter()
        result = await asyncio.to_thread(handle_query, orch_req)
    except EmbedUnavailableError as e:
        return JSONResponse(
            status_code=503,
            content={"error": "embedding_unavailable", "message": str(e)},
            headers={"Retry-After": "60"},
        )
    except GuardrailViolation as e:
        return JSONResponse(
            status_code=422,
            content={"detail": {"guardrail_violations": e.violations}},
        )

    observe_query(
        result.intent.value if hasattr(result.intent, "value") else str(result.intent),
        result.plan_profile or "unknown",
        time.perf_counter() - t0,
        tenant_id=(orch_req.metadata or {}).get("tenant_id"),
    )

    async def stream():
        yield _sse({
            "node": "init",
            "status": "Session started",
            "content": "",
            "thread_id": thread_id,
            "user_id": user_id,
        })
        await asyncio.sleep(0)

        yield _sse({"node": "supervisor", "status": "Routing query...", "content": ""})
        await asyncio.sleep(0)

        try:
            ro = result.raw_output if hasattr(result, "raw_output") else {}
            if hasattr(ro, "model_dump"):
                ro = ro.model_dump()
            if not isinstance(ro, dict):
                ro = {}

            so = result.safe_output if hasattr(result, "safe_output") else {}
            if hasattr(so, "model_dump"):
                so = so.model_dump()
            if not isinstance(so, dict):
                so = {}

            content = _extract_answer_content(lang, ro, so)
            append_message(thread_id, "user", req.text)
            if content:
                append_message(thread_id, "assistant", content)

            has_en = bool(ro.get("answer_en"))
            sources = _build_sse_sources(result, lang)
            tq = {
                "tier": "full" if (lang == "ar" or has_en) else "partial",
                "statutory_en_ratio": 0.8 if has_en else 0.3,
                "chunks_retrieved": len(sources),
                "disclaimer": (
                    "تتضمن الإجابة نصوصاً قانونية مستندة إلى المصادر المسترجعة. "
                    "تحقق من النص الأصلي في المصدر قبل الاعتماد عليه."
                    if lang == "ar" else
                    "English statutory text may be incomplete. "
                    "Verify critical points against the Arabic source excerpts below."
                ),
            }

            extraction = _build_extraction_trace(result, lang)
            sse_payload: dict = {
                "node": "legal_research",
                "status": "Draft Complete",
                "content": content,
                "translation_quality": tq,
                "sources": sources,
                "extraction": extraction,
                "correlation_id": result.correlation_id,
                "plan_profile": result.plan_profile,
                "confidence": result.confidence,
            }
            if os.getenv("JOURNEY_UI_TEST", "0").lower() in ("1", "true", "yes"):
                sse_payload["journey_assert"] = _build_journey_assert(result, content, so, ro)
            yield _sse(sse_payload)
            _audit_query(orch_req, result)

        except Exception as e:
            logger.exception("SSE shim error")
            yield _sse({
                "node": "legal_research",
                "status": "Error",
                "content": f"An error occurred: {e}",
            })

        yield _sse({"node": "END", "status": "Execution Complete", "content": ""})

    return StreamingResponse(stream(), media_type="text/event-stream")


# ── Sessions (consolidated from Stack B :8000) ────────────────────────────────

@app.get("/api/sessions/{user_id}")
def get_sessions(user_id: str):
    try:
        return list_user_sessions(user_id)
    except Exception as e:
        logger.error("get_sessions failed: %s", e)
        return []


@app.get("/api/sessions/thread/{thread_id}")
def get_session_thread(thread_id: str):
    try:
        return {"messages": get_thread_messages(thread_id)}
    except Exception as e:
        logger.error("get_session_thread failed: %s", e)
        return {"messages": []}


@app.delete("/api/sessions/{thread_id}")
def remove_session(thread_id: str):
    try:
        delete_session(thread_id)
        return {"status": "deleted"}
    except Exception as e:
        logger.error("delete_session failed: %s", e)
        return {"status": "error", "message": str(e)}
