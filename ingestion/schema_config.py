"""ETL-facing re-export of schema config (adds backend to path)."""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(_ROOT / "backend"))

from tools.schema_config import (  # noqa: E402
    allowed_manifest_domains,
    allowed_manifest_statuses,
    build_article_metadata_lines,
    build_case_law_embed_text,
    build_case_law_payload,
    build_guide_embed_text,
    build_guide_payload,
    build_law_payload,
    build_official_embed_text,
    build_official_payload,
    build_overview_lines,
    build_vector_body,
    build_vector_prefix,
    load_schema,
    overview_block_spec,
    payload_field_names,
    pg_amendment_sources,
    pg_fts_fields,
    pg_laws_columns,
    pg_status_map,
    schema_version,
    validate_manifest_schema,
    validate_schema_cli,
    vector_prefix_fields,
)

__all__ = [
    "allowed_manifest_domains",
    "allowed_manifest_statuses",
    "build_article_metadata_lines",
    "build_case_law_embed_text",
    "build_case_law_payload",
    "build_guide_embed_text",
    "build_guide_payload",
    "build_law_payload",
    "build_official_embed_text",
    "build_official_payload",
    "build_overview_lines",
    "build_vector_body",
    "build_vector_prefix",
    "load_schema",
    "overview_block_spec",
    "payload_field_names",
    "pg_amendment_sources",
    "pg_fts_fields",
    "pg_laws_columns",
    "pg_status_map",
    "schema_version",
    "validate_manifest_schema",
    "validate_schema_cli",
    "vector_prefix_fields",
]
