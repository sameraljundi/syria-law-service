"""FastAPI HTTP driving adapter for `national-law-service`."""
from __future__ import annotations

from law_service.interfaces.http.app import create_app
from law_service.interfaces.http.auth import AuthError, ConsumerAuthRegistry
from law_service.interfaces.http.dependencies import (
    LawServiceContainer,
    build_postgres_container,
    build_sqlite_container,
)

__all__ = [
    "AuthError",
    "ConsumerAuthRegistry",
    "LawServiceContainer",
    "build_postgres_container",
    "build_sqlite_container",
    "create_app",
]
