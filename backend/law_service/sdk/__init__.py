"""Consumer SDK package for plugging `national-law-service` into any Gov, Semi-Gov, or Private AI."""
from __future__ import annotations

from law_service.sdk.client import create_law_client
from law_service.sdk.composer import (
    AnnotatedEntityDecree,
    ComposedLegalContext,
    EntityAdminDecree,
    EntityDecreePort,
    NormPrecedenceComposer,
)
from law_service.sdk.http_adapter import HttpNationalLawAdapter

__all__ = [
    "AnnotatedEntityDecree",
    "ComposedLegalContext",
    "EntityAdminDecree",
    "EntityDecreePort",
    "HttpNationalLawAdapter",
    "NormPrecedenceComposer",
    "create_law_client",
]
