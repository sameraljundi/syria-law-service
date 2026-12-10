"""Static SPA dashboard mount helper for FastAPI."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

_STATIC_DIR = Path(__file__).resolve().parent / "static"


def mount_dashboard(app: FastAPI) -> None:
    """Mount the zero-build SPA dashboard at `/dashboard` and redirect `/` to `/dashboard/`."""
    app.mount(
        "/dashboard",
        StaticFiles(directory=str(_STATIC_DIR), html=True, check_dir=False),
        name="dashboard",
    )

    @app.get("/", include_in_schema=False)
    def _redirect_root() -> RedirectResponse:
        return RedirectResponse(url="/dashboard/")
