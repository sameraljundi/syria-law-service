"""Central Legal Authority write-plane HTTP routes (`/v1/admin/laws/*`)."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from law_service.domain import ConsumerPrincipal
from law_service.interfaces.http.dependencies import (
    LawServiceContainer,
    get_container,
    get_write_principal,
)
from law_service.interfaces.http.schemas import (
    AmendArticleRequest,
    CommandReceiptResponse,
    EnactLawRequest,
    RepealArticleRequest,
    TransitionLawRequest,
)

admin_router = APIRouter(prefix="/v1/admin", tags=["Central Legal Authority Write Plane"])


@admin_router.post("/laws", status_code=201, response_model=CommandReceiptResponse)
def enact_law(
    req: EnactLawRequest,
    principal: ConsumerPrincipal = Depends(get_write_principal),
    container: LawServiceContainer = Depends(get_container),
) -> CommandReceiptResponse:
    receipt = container.command_service.enact_law(req.to_command(), principal)
    return CommandReceiptResponse.from_domain(receipt)


@admin_router.post("/laws/{law_id}/transitions", response_model=CommandReceiptResponse)
def transition_law(
    law_id: str,
    req: TransitionLawRequest,
    principal: ConsumerPrincipal = Depends(get_write_principal),
    container: LawServiceContainer = Depends(get_container),
) -> CommandReceiptResponse:
    receipt = container.command_service.transition_law(req.to_command(law_id), principal)
    return CommandReceiptResponse.from_domain(receipt)


@admin_router.post(
    "/laws/{law_id}/articles/{article_number}/amend",
    response_model=CommandReceiptResponse,
)
def amend_article(
    law_id: str,
    article_number: str,
    req: AmendArticleRequest,
    principal: ConsumerPrincipal = Depends(get_write_principal),
    container: LawServiceContainer = Depends(get_container),
) -> CommandReceiptResponse:
    receipt = container.command_service.amend_article(
        req.to_command(law_id, article_number),
        principal,
    )
    return CommandReceiptResponse.from_domain(receipt)


@admin_router.post(
    "/laws/{law_id}/articles/{article_number}/repeal",
    response_model=CommandReceiptResponse,
)
def repeal_article(
    law_id: str,
    article_number: str,
    req: RepealArticleRequest,
    principal: ConsumerPrincipal = Depends(get_write_principal),
    container: LawServiceContainer = Depends(get_container),
) -> CommandReceiptResponse:
    receipt = container.command_service.repeal_article(
        req.to_command(law_id, article_number),
        principal,
    )
    return CommandReceiptResponse.from_domain(receipt)
