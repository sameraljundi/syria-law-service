"""Typed domain exceptions for the National Law Service core."""
from __future__ import annotations


class LawDomainError(Exception):
    """Base exception for all National Law Service domain rule violations."""


class InvalidValueObjectError(LawDomainError):
    """Raised when a domain value object violates structural or temporal constraints."""


class InvalidStateTransitionError(LawDomainError):
    """Raised when an illegal lifecycle state transition is attempted on a Law or Article."""


class NormHierarchyViolationError(LawDomainError):
    """Raised when a lower-ranking legal instrument attempts to modify or repeal a superior norm."""


class TemporalOverlapError(LawDomainError):
    """Raised when two versions of the same article have overlapping [effective_from, effective_to) ranges."""


class GraphCycleError(LawDomainError):
    """Raised when a legislative relation introduces a cycle or self-loop in the amendment DAG."""


class AuditChainTamperError(LawDomainError):
    """Raised when the hash-chained WORM lifecycle ledger fails integrity verification."""


class UnauthorizedActionError(LawDomainError):
    """Raised when a consumer principal lacks authority, clearance, or domain scope for an operation."""


class LawNotFoundError(LawDomainError):
    """Raised when a referenced law cannot be found."""


class ArticleNotFoundError(LawDomainError):
    """Raised when a referenced article cannot be found on a law."""


class AmbiguousLawNameError(LawDomainError):
    """Raised when a name or number belongs to several laws, so no single law can be returned."""
