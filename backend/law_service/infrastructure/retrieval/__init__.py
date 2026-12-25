"""Temporal-first hybrid retrieval adapters (citation fast-path, FTS, dense vector, and hierarchy RRF)."""
from __future__ import annotations

from law_service.infrastructure.retrieval.alias_index import (
    DatabaseAliasResolver,
    ResolvedExactRef,
    find_laws,
)
from law_service.infrastructure.retrieval.citation_parser import (
    ParsedCitation,
    extract_article_number,
    parse_citations,
    parse_law_name,
)
from law_service.infrastructure.retrieval.embedder_adapter import (
    DeterministicHashEmbedder,
    HttpEmbedderAdapter,
)
from law_service.infrastructure.retrieval.fusion import (
    DEFAULT_HIERARCHY_GAMMA,
    DEFAULT_LEG_WEIGHTS,
    DEFAULT_RRF_K,
    FusedCandidate,
    RankedLegItem,
    fuse_candidates_with_hierarchy,
    hierarchy_multiplier,
)
from law_service.infrastructure.retrieval.numpy_vector_adapter import (
    NumpyVectorSearchAdapter,
    VectorMetadataEntry,
)
from law_service.infrastructure.retrieval.pg_fts_adapter import (
    PostgresFtsSearchAdapter,
)
from law_service.infrastructure.retrieval.qdrant_vector_adapter import (
    QdrantVectorSearchAdapter,
)
from law_service.infrastructure.retrieval.sqlite_fts_adapter import (
    SqliteFtsSearchAdapter,
    build_safe_fts5_match_expr,
)

__all__ = [
    "DEFAULT_HIERARCHY_GAMMA",
    "DEFAULT_LEG_WEIGHTS",
    "DEFAULT_RRF_K",
    "DatabaseAliasResolver",
    "DeterministicHashEmbedder",
    "FusedCandidate",
    "HttpEmbedderAdapter",
    "NumpyVectorSearchAdapter",
    "ParsedCitation",
    "PostgresFtsSearchAdapter",
    "QdrantVectorSearchAdapter",
    "RankedLegItem",
    "ResolvedExactRef",
    "SqliteFtsSearchAdapter",
    "VectorMetadataEntry",
    "build_safe_fts5_match_expr",
    "extract_article_number",
    "find_laws",
    "fuse_candidates_with_hierarchy",
    "hierarchy_multiplier",
    "parse_citations",
    "parse_law_name",
]
