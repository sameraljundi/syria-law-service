"""Persistent ELI-style resolver routes (`/eli/sy/{type}/{year}/{number}`) and Pillar 4 feed."""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from law_service.domain import ConsumerPrincipal, InstrumentType
from law_service.interfaces.http.dependencies import (
    LawServiceContainer,
    get_container,
    get_read_principal,
)
from law_service.interfaces.http.schemas import ChangeFeedResponse, ConsolidatedLawResponse

eli_router = APIRouter(prefix="/eli/sy", tags=["ELI Persistent Identifiers"])

_ELI_TYPE_TO_ID_PREFIX: dict[str, tuple[InstrumentType, str]] = {
    "constitution": (InstrumentType.CONSTITUTION, "CONST"),
    "law": (InstrumentType.PARLIAMENTARY_LAW, "LAW"),
    "legislative-decree": (InstrumentType.LEGISLATIVE_DECREE, "LEG-DECREE"),
    "presidential-decree": (InstrumentType.PRESIDENTIAL_DECREE, "PRES-DEC"),
    "cabinet-resolution": (InstrumentType.CABINET_RESOLUTION, "CAB-RES"),
    "regulation": (InstrumentType.NATIONAL_REGULATION, "NAT-REG"),
}


@eli_router.get("/feed", response_model=ChangeFeedResponse)
def eli_pillar4_change_feed(
    since_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=1000),
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> ChangeFeedResponse:
    """ELI Pillar 4 incremental change synchronization feed."""
    page = container.query_service.list_changes_since(
        since_seq,
        limit=limit,
        principal=principal,
    )
    return ChangeFeedResponse.from_domain(page)


@eli_router.get("/{eli_type}/{year}/{number}", response_model=ConsolidatedLawResponse)
def resolve_eli_uri(
    eli_type: str,
    year: int,
    number: str,
    as_of: Optional[date] = Query(default=None),
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> ConsolidatedLawResponse:
    """Resolve `/eli/sy/{type}/{year}/{number}` to the canonical National Law record."""
    mapping = _ELI_TYPE_TO_ID_PREFIX.get(eli_type.strip().lower())
    if mapping is None:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown ELI instrument type '{eli_type}'",
        )
    _, prefix = mapping
    clean_num = number.strip().upper()
    canonical_id = f"{prefix}-{clean_num}-{year}" if prefix != "CONST" else f"{prefix}-{year}"
    view = container.query_service.get_law_as_of(canonical_id, as_of, principal)
    if view is None:
        raise HTTPException(
            status_code=404,
            detail=f"No law found for ELI /eli/sy/{eli_type}/{year}/{number}",
        )
    return ConsolidatedLawResponse.from_domain(view)
