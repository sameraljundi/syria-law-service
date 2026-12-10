"""Read-only HTTP routes (`/v1/laws/*`, `/v1/releases/*`, `/health`, `/ready`)."""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from law_service.domain import ConsumerPrincipal, LawSearchFilter
from law_service.interfaces.http.dependencies import (
    LawServiceContainer,
    get_container,
    get_read_principal,
)
from law_service.interfaces.http.middleware import compute_strong_etag, etag_matches
from law_service.interfaces.http.schemas import (
    ArticleVersionModel,
    ChangeFeedResponse,
    CheckImpactsRequest,
    CheckImpactsResponse,
    ConsolidatedLawResponse,
    ImpactCheckResultModel,
    LatestReleaseResponse,
    LawHistoryResponse,
    LawSearchHitModel,
    SearchLawsRequest,
    SearchLawsResponse,
    VerifyCitationRequest,
)

read_router = APIRouter(tags=["National Law Read Plane"])

_CACHE_CONTROL_LAW = "private, max-age=30, must-revalidate"


def _respond_with_etag(
    request: Request,
    payload_model,
    *,
    salt: str = "",
) -> Response:
    body_bytes = payload_model.model_dump_json().encode("utf-8")
    etag = compute_strong_etag(body_bytes, salt=salt)
    headers = {
        "ETag": etag,
        "Cache-Control": _CACHE_CONTROL_LAW,
    }
    if etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(
        content=body_bytes,
        status_code=200,
        media_type="application/json",
        headers=headers,
    )


# ── Health & Readiness ───────────────────────────────────────────────────────


@read_router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "national-law-service"}


@read_router.get("/ready")
def ready(container: LawServiceContainer = Depends(get_container)) -> Response:
    ok, details = container.check_ready()
    if not ok:
        raise HTTPException(status_code=503, detail=details)
    return {"status": "ready", **details}


# ── National Law Search & Point-in-Time Projections ──────────────────────────


@read_router.post("/v1/laws/search", response_model=SearchLawsResponse)
def search_laws(
    req: SearchLawsRequest,
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> SearchLawsResponse:
    effective_as_of = req.as_of or date.today()
    hits = container.query_service.search_laws(
        LawSearchFilter(
            query=req.query,
            as_of_date=effective_as_of,
            domains=req.normalized_domains(),
            entity_id=req.entity_id,
            instrument_types=tuple(req.instrument_types),
            include_inactive=req.include_inactive,
            include_drafts=req.include_drafts,
            limit=req.limit,
        ),
        principal=principal,
    )
    models = [LawSearchHitModel.from_domain(h) for h in hits]
    return SearchLawsResponse(
        query=req.query,
        as_of_date=effective_as_of,
        count=len(models),
        hits=models,
    )


@read_router.get("/v1/laws/{law_id}", response_model=ConsolidatedLawResponse)
def get_law_as_of(
    law_id: str,
    request: Request,
    as_of: Optional[date] = Query(default=None),
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> Response:
    effective_as_of = as_of or date.today()
    view = container.query_service.get_law_as_of(
        law_id,
        as_of_date=effective_as_of,
        principal=principal,
    )
    if view is None:
        raise HTTPException(status_code=404, detail=f"Law '{law_id}' not found or not accessible")
    model = ConsolidatedLawResponse.from_domain(view)
    return _respond_with_etag(request, model, salt=f"{view.version}:{effective_as_of.isoformat()}")


@read_router.get(
    "/v1/laws/{law_id}/articles/{article_number}",
    response_model=ArticleVersionModel,
)
def get_article_as_of(
    law_id: str,
    article_number: str,
    request: Request,
    as_of: Optional[date] = Query(default=None),
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> Response:
    effective_as_of = as_of or date.today()
    art = container.query_service.get_article_as_of(
        law_id,
        article_number,
        as_of_date=effective_as_of,
        principal=principal,
    )
    if art is None:
        raise HTTPException(
            status_code=404,
            detail=f"Article '{article_number}' of Law '{law_id}' not in force on {effective_as_of}",
        )
    model = ArticleVersionModel.from_domain(art)
    return _respond_with_etag(request, model, salt=str(art.content_hash))


@read_router.get("/v1/laws/{law_id}/history", response_model=LawHistoryResponse)
def get_law_history(
    law_id: str,
    request: Request,
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> Response:
    hist = container.query_service.get_law_history(law_id, principal=principal)
    if hist is None:
        raise HTTPException(status_code=404, detail=f"Law '{law_id}' not found or not accessible")
    model = LawHistoryResponse.from_domain(hist)
    tip_seq = hist.events[-1].seq if hist.events else 0
    return _respond_with_etag(request, model, salt=f"hist:{tip_seq}")


# ── Citation Verification & Module B Cascade Impact Detection ────────────────


@read_router.post("/v1/laws/verify-citation", response_model=ImpactCheckResultModel)
def verify_citation(
    req: VerifyCitationRequest,
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> ImpactCheckResultModel:
    res = container.query_service.verify_citation(
        req.citation.to_domain(),
        as_of_date=req.as_of or date.today(),
        principal=principal,
    )
    return ImpactCheckResultModel.from_domain(res)


@read_router.post("/v1/laws/check-impacts", response_model=CheckImpactsResponse)
def check_impacts(
    req: CheckImpactsRequest,
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> CheckImpactsResponse:
    effective_as_of = req.as_of or date.today()
    results = container.query_service.check_citation_impacts(
        [c.to_domain() for c in req.citations],
        as_of_date=effective_as_of,
        principal=principal,
    )
    models = [ImpactCheckResultModel.from_domain(r) for r in results]
    return CheckImpactsResponse(
        as_of_date=effective_as_of,
        needs_review_count=sum(1 for m in models if m.needs_legal_review),
        results=models,
    )


# ── Releases & Incremental Change Feed (Online Sync + Offline Watermark) ─────


@read_router.get("/v1/releases/latest", response_model=LatestReleaseResponse)
def latest_release(
    request: Request,
    _principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> Response:
    info = container.get_latest_release_row() or {"tip_seq": 0, "tip_hash": "0" * 64, "release": None}
    rel = info.get("release") or {}
    model = LatestReleaseResponse(
        release_id=rel.get("release_id"),
        schema_version=rel.get("schema_version"),
        ledger_tip_seq=int(info["tip_seq"]),
        ledger_tip_hash=str(info["tip_hash"]),
        manifest_sha256=rel.get("manifest_sha256"),
        signature_ed25519=rel.get("signature_ed25519"),
        signer_key_id=rel.get("signer_key_id"),
        created_at=rel.get("created_at"),
    )
    return _respond_with_etag(request, model, salt=f"tip:{model.ledger_tip_seq}")


@read_router.get("/v1/releases/changes", response_model=ChangeFeedResponse)
def list_changes(
    since_seq: int = Query(default=0, ge=0),
    entity_id: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> ChangeFeedResponse:
    page = container.query_service.list_changes_since(
        since_seq,
        entity_id=entity_id,
        limit=limit,
        principal=principal,
    )
    return ChangeFeedResponse.from_domain(page)
