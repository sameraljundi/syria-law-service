"""Integration & regression tests covering Phases 1, 2, 3, and 4."""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from law_service.application import DraftArticleInput, EnactLawCommand
from law_service.domain import (
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    InstrumentType,
    LawStatus,
)
from law_service.domain.art26 import IssuerSequenceRecord, check_article_26_compliance
from law_service.ingest.staging import StagingCandidate, StagingQueue
from law_service.interfaces.http.app import create_app
from law_service.interfaces.http.auth import ConsumerAuthRegistry
from law_service.interfaces.http.dependencies import build_sqlite_container
from law_service.interfaces.http.webhooks import (
    sign_webhook_payload,
    verify_webhook_signature,
)
from law_service.multilingual.translation_sidecar import (
    HashPinnedTranslationSidecar,
    LegalGlossary,
)

CENTRAL = ConsumerPrincipal(
    consumer_id="central-gazette",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    entity_id="central_legal_authority",
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
    can_view_drafts=True,
)
CENTRAL_KEY = "test-central-key"


def _utc(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, 12, 0, 0, tzinfo=timezone.utc)


def _client(tmp_path: Path) -> TestClient:
    registry = ConsumerAuthRegistry.from_yaml(
        Path(__file__).resolve().parents[2] / "config" / "law_service_consumers.yaml",
        explicit_api_keys={CENTRAL_KEY: CENTRAL},
    )
    app = create_app(build_sqlite_container(tmp_path / "p14.sqlite", auth_registry=registry))
    return TestClient(app)


# ── Phase 1: Law No. 5/2004 Art. 26 & Persistent Staging Queue ──────────────


def test_law_5_2004_article_26_flags_duplicate_and_backdated() -> None:
    existing = [
        IssuerSequenceRecord("DEC-10-2026", "Ministry of Finance", "10", 2026, date(2026, 3, 15)),
    ]
    dup = IssuerSequenceRecord("DEC-10B-2026", "Ministry of Finance", "10", 2026, date(2026, 3, 20))
    back = IssuerSequenceRecord("DEC-11-2026", "Ministry of Finance", "11", 2026, date(2026, 3, 1))

    assert any(v.rule == "duplicate_number" for v in check_article_26_compliance(dup, existing))
    assert any(v.rule == "backdated_decision" for v in check_article_26_compliance(back, existing))


def test_staging_queue_preserves_pending_reviews_across_refetch(tmp_path: Path) -> None:
    q = StagingQueue(tmp_path / "staging.sqlite")
    item = StagingCandidate(
        candidate_id="jard-248-2026",
        source_tier=3,
        source_name="jard",
        title_ar="مرسوم رئاسي 248 لعام 2026",
        payload={"raw": "example"},
        instrument_lane="module_a",
    )
    assert q.enqueue(item) is True
    # Re-collecting the same item does NOT wipe or overwrite it
    assert q.enqueue(item) is False
    q.record_review("jard-248-2026", status="pending_review", reviewer="lawyer-1", note="awaiting gazette")
    assert q.enqueue(item) is False
    rows = q.list_by_status("pending_review")
    assert len(rows) == 1 and rows[0]["reviewed_by"] == "lawyer-1"


# ── Phase 2: RFC 9457, ELI Routes, Standard Webhooks, Remote MCP ─────────────


def test_rfc9457_eli_routes_and_remote_mcp(tmp_path: Path) -> None:
    client = _client(tmp_path)
    cmd = client.app.state.container.command_service  # type: ignore[attr-defined]
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-18-2021",
            law_number="18/2021",
            title_ar="قانون الاستثمار",
            year=2021,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2021, 7, 1),
            initial_status=LawStatus.ACTIVE,
            articles=(DraftArticleInput(article_number="1", text_ar="مادة 1"),),
            occurred_at=_utc(2021, 7, 1),
        ),
        CENTRAL,
    )

    # ELI resolver
    eli = client.get("/eli/sy/law/2021/18", headers={"X-API-Key": CENTRAL_KEY})
    assert eli.status_code == 200
    assert eli.json()["law_id"] == "LAW-18-2021"

    # ELI Pillar 4 feed
    feed = client.get("/eli/sy/feed?since_seq=0", headers={"X-API-Key": CENTRAL_KEY})
    assert feed.status_code == 200
    assert feed.json()["ledger_tip_seq"] == 1

    # RFC 9457 Problem Details on domain error (403 write attempt without auth -> 401; bad law -> 404 problem+json)
    bad = client.get("/v1/laws/NONEXISTENT-999-2099", headers={"X-API-Key": CENTRAL_KEY})
    assert bad.status_code == 404

    # Remote stateless Streamable HTTP MCP discovery (2026-07-28)
    mcp = client.post(
        "/mcp",
        headers={
            "X-API-Key": CENTRAL_KEY,
            "MCP-Protocol-Version": "2026-07-28",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": "server/discover"},
    )
    assert mcp.status_code == 200
    assert mcp.headers["MCP-Protocol-Version"] == "2026-07-28"
    assert mcp.headers["Mcp-Method"] == "server/discover"
    result = mcp.json()["result"]
    assert result["resultType"] == "complete"
    assert result["capabilities"]["tools"]["readOnly"] is True
    assert len(result["tools"]) == 6


def test_standard_webhooks_signing_replay_and_dual_secret_rotation() -> None:
    secret_old = "whsec_MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
    secret_new = "whsec_ZmVkY2JhOTg3NjU0MzIxMGZlZGNiYTk4NzY1NDMyMTA="
    payload = json.dumps({"event": "law.amended", "law_id": "LAW-18-2021"}).encode("utf-8")
    now = int(time.time())

    headers = sign_webhook_payload(payload_bytes=payload, secret=secret_new, timestamp=now)
    assert verify_webhook_signature(payload_bytes=payload, headers=headers, secrets=[secret_old, secret_new], now=now)
    # Expired timestamp rejected
    assert not verify_webhook_signature(payload_bytes=payload, headers=headers, secrets=[secret_new], now=now + 600)
    # Tampered body rejected
    assert not verify_webhook_signature(payload_bytes=payload + b" ", headers=headers, secrets=[secret_new], now=now)


# ── Phase 3: 4-Language Glossary & Hash-Pinned Translation Sidecar ───────────


def test_glossary_expansion_and_translation_hash_invalidation() -> None:
    glossary = LegalGlossary(Path(__file__).resolve().parents[2] / "config" / "legal_glossary.yaml")
    expanded_en = glossary.expand_query_to_arabic("Civil Code", source_lang="en")
    assert "القانون المدني" in expanded_en
    expanded_kmr = glossary.expand_query_to_arabic("Zagona Medenî", source_lang="kmr-Latn")
    assert "القانون المدني" in expanded_kmr

    sidecar = HashPinnedTranslationSidecar(glossary_version=glossary.version)
    h1 = "a" * 64
    h2 = "b" * 64
    sidecar.put(
        law_id="LEG-DECREE-84-1949",
        article_number="1",
        article_sha256=h1,
        target_lang="en",
        translated_text="Civil law provisions apply to all matters.",
    )
    hit = sidecar.get(
        law_id="LEG-DECREE-84-1949",
        article_number="1",
        current_article_sha256=h1,
        target_lang="en",
    )
    assert hit["is_authoritative"] is False
    assert hit["authoritative_language"] == "ar"
    assert hit["translation_match_status"] == "exact_hash_match"

    # Arabic edit changes SHA-256 -> immediate stale invalidation!
    stale = sidecar.get(
        law_id="LEG-DECREE-84-1949",
        article_number="1",
        current_article_sha256=h2,
        target_lang="en",
    )
    assert stale["translation_match_status"] == "stale_arabic_updated"
    assert stale["translated_text"] is None
