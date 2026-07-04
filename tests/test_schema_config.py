"""Tests for config-driven schema and retrieval profiles."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from tools.schema_config import (  # noqa: E402
    allowed_manifest_domains,
    allowed_manifest_statuses,
    build_guide_embed_text,
    build_guide_payload,
    build_law_payload,
    build_vector_body,
    build_vector_prefix,
    load_schema,
    payload_field_names,
    validate_manifest_schema,
    vector_prefix_fields,
)
from tools.retrieval_config import resolve_profile  # noqa: E402
from tools.refinement_config import min_confidence_exit, refinement_limits_from_config  # noqa: E402
from tools.graph_config import status_regex  # noqa: E402


def test_schema_loads():
    schema = load_schema()
    assert schema.get("version")
    assert vector_prefix_fields(schema)
    assert payload_field_names(schema)


def test_build_vector_body():
    body = build_vector_body("نص عربي", "English text")
    assert "Arabic: نص عربي" in body
    assert "English: English text" in body


def test_allowed_manifest_statuses():
    statuses = allowed_manifest_statuses()
    assert "in_force" in statuses
    assert "amended" in statuses


def test_allowed_manifest_domains():
    domains = allowed_manifest_domains()
    assert "tax" in domains
    assert "investment" in domains


def test_build_guide_payload():
    guide = {
        "doc_id": "GUIDE_1",
        "canonical_id": "GUIDE_1",
        "title_en": "Investor Guide",
        "sector": "energy",
        "domain": "investment",
    }
    payload = build_guide_payload(guide, chunk_id="chunk-1", body_text="Guide body")
    assert payload["text_english"] == "Guide body"
    assert payload["doc_id"] == "GUIDE_1"


def test_build_guide_embed_text():
    guide = {"title_en": "Guide", "sector": "tax"}
    text = build_guide_embed_text(guide, body_text="content")
    assert "Guide" in text
    assert "content" in text


def test_min_confidence_exit():
    assert min_confidence_exit("LEGAL_ANALYSIS") == "medium"
    assert min_confidence_exit("LAW_LOOKUP") == "medium"


def test_apply_payload_boosts_status():
    from tools.hybrid_fusion import apply_payload_boosts

    hits = [
        {"payload": {"document_id": "A", "status": "in_force"}, "score": 0.85},
        {"payload": {"document_id": "B", "status": "repealed"}, "score": 0.9},
    ]
    boosted = apply_payload_boosts(hits, ["status"])
    assert boosted[0]["payload"]["document_id"] == "A"


def test_build_vector_prefix_sample():
    doc = {
        "canonical_id": "SYR_LAW_18_2010",
        "title_en": "Investment Law 18",
        "title_ar": "قانون الاستثمار",
        "keywords": ["investment"],
        "query_aliases": ["law 18"],
    }
    prefix = build_vector_prefix(doc)
    assert "Investment Law 18" in prefix
    assert "قانون الاستثمار" in prefix


def test_build_law_payload_article():
    doc = {
        "canonical_id": "SYR_LAW_18_2010",
        "title_en": "Investment Law 18",
        "law_number": "18",
        "year": 2010,
        "domain": "commercial",
        "status": "in_force",
    }
    payload = build_law_payload(
        doc,
        article_number="5",
        text_arabic="نص",
        text_english="text",
    )
    assert payload["document_id"] == "SYR_LAW_18_2010"
    assert payload["article_number"] == "5"
    assert payload["domain"] == "commercial"


def test_resolve_profile_tax():
    prof = resolve_profile(intent="LAW_LOOKUP", domain="tax", query="tax exemption")
    assert prof.name == "tax_query"
    assert "tax" in str(prof.qdrant_filters.get("domain", ""))


def test_refinement_limits_legal():
    rounds, budget = refinement_limits_from_config("LEGAL_ANALYSIS", "heavy", "analysis")
    assert rounds >= 3
    assert budget >= 45000


def test_status_regex_matches():
    rx = status_regex()
    assert rx.search("Has the law been amended?")
    assert rx.search("ما هو الوضع الحالي")


def test_graph_tool_specs_for_status_query():
    from tools.graph_config import graph_tool_specs_for_query

    specs = graph_tool_specs_for_query("Is law 18 amended?", "SYR_LAW_18_2010")
    tools = {s["tool"] for s in specs}
    assert "check_law_status" in tools
    assert "get_amendment_chain" in tools


def test_apply_boost_fields_reorders():
    from tools.hybrid_fusion import apply_boost_fields

    hits = [
        {"payload": {"document_id": "A", "title_en": "Tax Law"}, "score": 0.5},
        {"payload": {"document_id": "B", "title_en": "Other"}, "score": 0.9},
    ]
    boosted = apply_boost_fields("tax law penalty", hits, ["title_en"], boost_per_match=0.5)
    assert boosted[0]["payload"]["document_id"] == "A"


def test_validate_manifest_schema_no_errors():
    import json

    manifest_path = ROOT / "data" / "legislation_master.json"
    if not manifest_path.is_file():
        return
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors, _warnings = validate_manifest_schema(manifest)
    assert errors == []


if __name__ == "__main__":
    test_schema_loads()
    test_build_vector_body()
    test_allowed_manifest_statuses()
    test_allowed_manifest_domains()
    test_build_guide_payload()
    test_build_guide_embed_text()
    test_min_confidence_exit()
    test_apply_payload_boosts_status()
    test_build_vector_prefix_sample()
    test_build_law_payload_article()
    test_resolve_profile_tax()
    test_refinement_limits_legal()
    test_status_regex_matches()
    test_graph_tool_specs_for_status_query()
    test_apply_boost_fields_reorders()
    test_validate_manifest_schema_no_errors()
    print("OK: test_schema_config")
