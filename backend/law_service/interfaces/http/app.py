"""FastAPI application factory & domain exception mapping for `national-law-service`."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from law_service import __version__
from law_service.domain import (
    AmbiguousLawNameError,
    ArticleNotFoundError,
    AuditChainTamperError,
    GraphCycleError,
    InvalidStateTransitionError,
    InvalidValueObjectError,
    LawNotFoundError,
    NormHierarchyViolationError,
    TemporalOverlapError,
    UnauthorizedActionError,
)
from law_service.interfaces.http.dependencies import (
    LawServiceContainer,
    build_mirrored_container,
    build_postgres_container,
    build_sqlite_container,
)
from law_service.interfaces.http.middleware import CorrelationAndRateLimitMiddleware
from law_service.interfaces.http.routes_admin import admin_router
from law_service.interfaces.http.routes_dashboard import dashboard_router
from law_service.interfaces.http.routes_eli import eli_router
from law_service.interfaces.http.routes_mcp import mcp_router
from law_service.interfaces.http.routes_read import read_router

_EXCEPTION_STATUS_MAP: tuple[tuple[type[Exception], int], ...] = (
    (UnauthorizedActionError, 403),
    (LawNotFoundError, 404),
    (ArticleNotFoundError, 404),
    (AmbiguousLawNameError, 409),
    (InvalidStateTransitionError, 409),
    (NormHierarchyViolationError, 409),
    (TemporalOverlapError, 409),
    (GraphCycleError, 409),
    (InvalidValueObjectError, 422),
    (AuditChainTamperError, 500),
)


def _build_default_container() -> LawServiceContainer:
    pg_url = (os.getenv("POSTGRES_URL") or "").strip()
    storage = os.getenv("LAW_SERVICE_STORAGE", "").strip().lower()
    db_path = Path(os.getenv("LAW_SERVICE_SQLITE_PATH", "data/national_law_service.sqlite"))
    if pg_url and storage == "postgres-mirrored":
        return build_mirrored_container(
            pg_url,
            db_path,
            migrations_dir=os.getenv("LAW_SERVICE_MIGRATIONS_DIR", "migrations"),
        )
    if pg_url and storage != "sqlite":
        return build_postgres_container(
            pg_url,
            qdrant_url=os.getenv("QDRANT_URL"),
            embed_base_url=os.getenv("EMBEDDING_BASE_URL") or os.getenv("OLLAMA_BASE_URL"),
        )
    return build_sqlite_container(db_path)


def create_app(
    container: Optional[LawServiceContainer] = None,
    *,
    enable_dashboard: Optional[bool] = None,
) -> FastAPI:
    """Create the standalone `national-law-service` FastAPI ASGI application."""
    resolved_container = container or _build_default_container()

    app = FastAPI(
        title="National Law Service",
        description=(
            "Segregated, stateful Module A legislative authority API with durable law/article "
            "lifecycle state machines, point-in-time (`as_of`) reconstruction, and Module B cascade checks."
        ),
        version=__version__,
    )
    app.state.container = resolved_container

    # Map domain rule violations to RFC 9457 Problem Details (preserving legacy fields)
    for exc_cls, status_code in _EXCEPTION_STATUS_MAP:

        def _make_handler(code: int):
            async def _handler(request: Request, exc: Exception) -> JSONResponse:
                corr_id = getattr(request.state, "correlation_id", None)
                err_name = type(exc).__name__
                return JSONResponse(
                    status_code=code,
                    media_type="application/problem+json",
                    content={
                        "type": f"https://syria-law-service.local/problems/{err_name}",
                        "title": err_name,
                        "status": code,
                        "detail": str(exc),
                        "instance": str(request.url.path),
                        "error_type": err_name,
                        "correlation_id": corr_id,
                    },
                )

            return _handler

        app.add_exception_handler(exc_cls, _make_handler(status_code))

    app.add_middleware(
        CorrelationAndRateLimitMiddleware,
        auth_registry=resolved_container.auth_registry,
    )
    app.include_router(read_router)
    app.include_router(admin_router)
    app.include_router(dashboard_router)
    app.include_router(eli_router)
    app.include_router(mcp_router)

    should_mount_dashboard = (
        enable_dashboard
        if enable_dashboard is not None
        else os.getenv("LAW_SERVICE_DASHBOARD", "1") != "0"
    )
    if should_mount_dashboard:
        from law_service.interfaces.web import mount_dashboard

        mount_dashboard(app)

    return app
