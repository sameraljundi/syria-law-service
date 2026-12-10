"""Dashboard HTTP routes (`/v1/whoami`, `/v1/laws`, `/v1/dashboard/*`, `/v1/entities/*`)."""
from __future__ import annotations

import os
from datetime import date
from typing import Any, Mapping, Optional

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query

from law_service.domain import ConsumerPrincipal, InstrumentType, LawStatus
from law_service.interfaces.http.auth import resolve_consumers_config_path
from law_service.interfaces.http.dashboard_schemas import (
    DashboardSummaryResponse,
    DemoIdentityModel,
    EntityOverviewResponse,
    LawCatalogEntryModel,
    LawCatalogResponse,
    WhoAmIResponse,
)
from law_service.interfaces.http.dependencies import (
    LawServiceContainer,
    get_container,
    get_read_principal,
)

dashboard_router = APIRouter(tags=["Dashboard"])


@dashboard_router.get("/v1/whoami", response_model=WhoAmIResponse)
def whoami(
    principal: ConsumerPrincipal = Depends(get_read_principal),
) -> WhoAmIResponse:
    return WhoAmIResponse.from_principal(principal)


@dashboard_router.get("/v1/laws", response_model=LawCatalogResponse)
def list_laws_catalog(
    as_of: Optional[date] = Query(default=None),
    domain: Optional[str] = Query(default=None),
    entity_id: Optional[str] = Query(default=None),
    instrument_type: Optional[InstrumentType] = Query(default=None),
    status: Optional[LawStatus] = Query(default=None),
    q: Optional[str] = Query(default=None),
    include_drafts: bool = Query(default=False),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> LawCatalogResponse:
    effective_as_of = as_of or date.today()
    entries, total = container.dashboard_service.list_catalog(
        principal,
        as_of=effective_as_of,
        domain=domain,
        entity_id=entity_id,
        instrument_type=instrument_type,
        status=status,
        q=q,
        include_drafts=include_drafts,
        limit=limit,
        offset=offset,
    )
    return LawCatalogResponse(
        as_of_date=effective_as_of,
        total=total,
        limit=limit,
        offset=offset,
        items=[LawCatalogEntryModel.from_domain(e) for e in entries],
    )


@dashboard_router.get("/v1/dashboard/summary", response_model=DashboardSummaryResponse)
def dashboard_summary(
    as_of: Optional[date] = Query(default=None),
    recent_limit: int = Query(default=25, ge=1, le=200),
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> DashboardSummaryResponse:
    summary = container.dashboard_service.summary(
        principal,
        as_of=as_of,
        recent_limit=recent_limit,
    )
    return DashboardSummaryResponse.from_domain(summary)


@dashboard_router.get(
    "/v1/entities/{entity_id}/overview",
    response_model=EntityOverviewResponse,
)
def entity_overview(
    entity_id: str,
    as_of: Optional[date] = Query(default=None),
    recent_limit: int = Query(default=50, ge=1, le=500),
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> EntityOverviewResponse:
    overview = container.dashboard_service.entity_overview(
        principal,
        entity_id,
        as_of=as_of,
        recent_limit=recent_limit,
    )
    return EntityOverviewResponse.from_domain(overview)


@dashboard_router.get(
    "/v1/dashboard/demo-identities",
    response_model=list[DemoIdentityModel],
)
def demo_identities() -> list[DemoIdentityModel]:
    if os.getenv("LAW_SERVICE_DEMO_MODE") != "1":
        raise HTTPException(status_code=404, detail="Demo identities disabled")

    cfg_path = resolve_consumers_config_path()
    if not cfg_path.is_file():
        return []
    raw_cfg: dict[str, Any] = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    out: list[DemoIdentityModel] = []
    for consumer_id, entry in (raw_cfg.get("consumers") or {}).items():
        if not isinstance(entry, Mapping):
            continue
        env_name = entry.get("api_key_env")
        if not env_name:
            continue
        api_key = (os.getenv(str(env_name)) or "").strip()
        if not api_key:
            continue
        tier = str(entry.get("tier") or "private").strip().lower()
        out.append(
            DemoIdentityModel(
                consumer_id=str(consumer_id),
                label=f"{consumer_id} ({tier})",
                tier=tier,
                entity_id=entry.get("entity_id"),
                api_key=api_key,
            )
        )
    return out
