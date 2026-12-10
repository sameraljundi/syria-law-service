"""Step 1 verification tests: pure-domain isolation, FSM, norm hierarchy, temporal `as_of`, DAG, and WORM hash chain."""
from __future__ import annotations

import ast
import dataclasses
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from law_service.domain import (
    GENESIS_HASH,
    ArticleAction,
    ArticleStatus,
    ArticleVersion,
    AuditChainTamperError,
    AuthorityRank,
    CanonicalLawId,
    CitationRef,
    EffectiveRange,
    GraphCycleError,
    ImpactStatus,
    InstrumentType,
    InvalidStateTransitionError,
    InvalidValueObjectError,
    Law,
    LawAction,
    LawRelation,
    LawStatus,
    LegislationGraph,
    NormHierarchyViolationError,
    RelationType,
    TemporalOverlapError,
    next_article_status,
    next_law_status,
    validate_non_overlapping_versions,
    verify_event_chain,
)


def _utc(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, 12, 0, 0, tzinfo=timezone.utc)


def _sample_active_law() -> Law:
    law = Law.enact_or_draft(
        law_id="LAW-18-2021",
        law_number="Law 18/2021",
        title_ar="قانون الاستثمار رقم ١٨ لعام ٢٠٢١",
        title_en="Investment Law 18/2021",
        year=2021,
        instrument_type=InstrumentType.PARLIAMENTARY_LAW,
        issuing_authority="People's Assembly",
        effective_from=date(2021, 7, 1),
        initial_status=LawStatus.DRAFT,
        domains=("investment", "tax"),
        implementing_entities=("ministry_of_economy", "syrian_investment_agency"),
        actor_id="official-gazette",
        occurred_at=_utc(2021, 5, 20),
    )
    law.add_draft_article(
        article_number="10",
        text_ar="المادة ١٠: حوافز عامة.",
        text_en="Article 10: General incentives.",
    )
    law.add_draft_article(
        article_number="2",
        text_ar="المادة ٢: التعاريف.",
        text_en="Article 2: Definitions.",
    )
    law.add_draft_article(
        article_number="14",
        text_ar="المادة ١٤ (النص الأصلي): إعفاء ضريبي لمدة ٥ سنوات.",
        text_en="Article 14 (v1): 5-year tax exemption.",
    )
    law.schedule(
        effective_from=date(2021, 7, 1),
        actor_id="official-gazette",
        occurred_at=_utc(2021, 6, 1),
    )
    law.activate(
        actor_id="official-gazette",
        occurred_at=_utc(2021, 7, 1),
    )
    return law


# ── 1. Pure-Domain Stdlib-Only Isolation Check ───────────────────────────────


def test_domain_package_has_zero_external_or_orchestrator_imports() -> None:
    domain_dir = (
        Path(__file__).resolve().parents[2] / "backend" / "law_service" / "domain"
    )
    py_files = sorted(domain_dir.glob("*.py"))
    assert len(py_files) >= 9

    stdlib_roots = set(sys.stdlib_module_names)
    forbidden_roots = {
        "fastapi",
        "pydantic",
        "psycopg2",
        "httpx",
        "numpy",
        "qdrant_client",
        "yaml",
        "orchestrator",
        "app",
        "tools",
    }

    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in forbidden_roots, f"Forbidden import {alias.name} in {py_file.name}"
                    assert root in stdlib_roots or alias.name.startswith("law_service.domain"), (
                        f"Non-stdlib import {alias.name} in {py_file.name}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                assert root not in forbidden_roots, f"Forbidden import {node.module} in {py_file.name}"
                assert root in stdlib_roots or node.module.startswith("law_service.domain"), (
                    f"Non-stdlib import {node.module} in {py_file.name}"
                )


# ── 2. Value Objects & Half-Open Temporal Intervals ──────────────────────────


def test_canonical_law_id_and_effective_range_invariants() -> None:
    assert str(CanonicalLawId("  law-18-2021 ")) == "LAW-18-2021"
    with pytest.raises(InvalidValueObjectError):
        CanonicalLawId("bad id with spaces")

    # Empty or inverted intervals rejected
    with pytest.raises(InvalidValueObjectError):
        EffectiveRange(date(2024, 1, 1), date(2024, 1, 1))
    with pytest.raises(InvalidValueObjectError):
        EffectiveRange(date(2024, 5, 1), date(2024, 1, 1))
    # Datetime instead of date rejected
    with pytest.raises(InvalidValueObjectError):
        EffectiveRange(_utc(2024, 1, 1), None)  # type: ignore[arg-type]

    # Half-open adjacency [2021-07-01, 2024-03-15) and [2024-03-15, None) must NOT overlap
    r1 = EffectiveRange(date(2021, 7, 1), date(2024, 3, 15))
    r2 = EffectiveRange(date(2024, 3, 15), None)
    assert not r1.overlaps(r2)
    assert not r2.overlaps(r1)
    assert r1.contains(date(2024, 3, 14))
    assert not r1.contains(date(2024, 3, 15))
    assert r2.contains(date(2024, 3, 15))

    # True overlap detected
    r_overlap = EffectiveRange(date(2024, 3, 14), date(2025, 1, 1))
    assert r1.overlaps(r_overlap)


def test_overlapping_article_versions_rejected() -> None:
    v1 = ArticleVersion(
        law_id="LAW-18-2021",
        article_number="14",
        version=1,
        text_ar="نص ١",
        effective_range=EffectiveRange(date(2021, 7, 1), date(2024, 6, 1)),
        status=ArticleStatus.REPLACED,
        enacted_by_law_id="LAW-18-2021",
    )
    v2_overlapping = ArticleVersion(
        law_id="LAW-18-2021",
        article_number="14",
        version=2,
        text_ar="نص ٢",
        effective_range=EffectiveRange(date(2024, 5, 15), None),
        status=ArticleStatus.ACTIVE,
        enacted_by_law_id="DECREE-9-2024",
    )
    with pytest.raises(TemporalOverlapError):
        validate_non_overlapping_versions([v1, v2_overlapping])


# ── 3. Finite State Machine & Norm-Hierarchy Rules ───────────────────────────


def test_fsm_rejects_illegal_and_terminal_transitions() -> None:
    # Cannot amend a DRAFT law directly
    with pytest.raises(InvalidStateTransitionError):
        next_law_status(
            LawStatus.DRAFT,
            LawAction.AMEND,
            acting_law_id="LAW-99-2024",
        )

    # Terminal CANCELLED and REPLACED laws cannot transition to anything
    for terminal in (LawStatus.CANCELLED, LawStatus.REPLACED):
        for action in LawAction:
            with pytest.raises(InvalidStateTransitionError):
                next_law_status(terminal, action, acting_law_id="LAW-99-2025")

    # Terminal CANCELLED and REPLACED articles cannot transition to anything
    for art_terminal in (ArticleStatus.CANCELLED, ArticleStatus.REPLACED):
        for art_action in ArticleAction:
            with pytest.raises(InvalidStateTransitionError):
                next_article_status(art_terminal, art_action)

    # Enacted law cancellation without acting_law_id fails
    with pytest.raises(InvalidStateTransitionError):
        next_law_status(LawStatus.ACTIVE, LawAction.CANCEL, acting_law_id=None)


def test_norm_hierarchy_guards_prevent_lower_instruments_modifying_higher() -> None:
    law = _sample_active_law()
    assert law.authority_rank == AuthorityRank.PRIMARY_LEGISLATION

    # Cabinet Resolution (rank 70) CANNOT amend or repeal a Parliamentary Law (rank 90)
    with pytest.raises(NormHierarchyViolationError):
        law.amend_article(
            article_number="14",
            new_text_ar="تعديل غير دستوري بقرار مجلس وزراء",
            amending_law_id="CAB-RES-5-2024",
            amending_instrument=InstrumentType.CABINET_RESOLUTION,
            effective_date=date(2024, 3, 15),
            actor_id="official-gazette",
            occurred_at=_utc(2024, 3, 15),
        )

    # Presidential Executive Decree (rank 80) CANNOT repeal a Parliamentary Law (rank 90)
    with pytest.raises(NormHierarchyViolationError):
        law.cancel(
            repealing_law_id="PRES-DEC-12-2024",
            repealing_instrument=InstrumentType.PRESIDENTIAL_DECREE,
            effective_date=date(2024, 4, 1),
            actor_id="official-gazette",
            occurred_at=_utc(2024, 4, 1),
        )

    # Legislative Decree (مرسوم تشريعي, rank 90) CAN amend a Parliamentary Law (rank 90)
    v2 = law.amend_article(
        article_number="14",
        new_text_ar="المادة ١٤ المعدلة: إعفاء ضريبي لمدة ١٠ سنوات.",
        new_text_en="Article 14 (v2): 10-year tax exemption.",
        amending_law_id="LEG-DECREE-9-2024",
        amending_instrument=InstrumentType.LEGISLATIVE_DECREE,
        effective_date=date(2024, 3, 15),
        actor_id="official-gazette",
        occurred_at=_utc(2024, 3, 15),
    )
    assert v2.version == 2
    assert law.status == LawStatus.MODIFIED


# ── 4. Point-in-Time (`as_of_date`) Lifecycle & Cascade Citation Impact ──────


def test_full_point_in_time_lifecycle_and_citation_impacts() -> None:
    law = _sample_active_law()

    # Amend Art 14 on 2024-03-15 via Legislative Decree 9/2024
    law.amend_article(
        article_number="14",
        new_text_ar="المادة ١٤ (المعدلة): إعفاء لمدة ١٠ سنوات.",
        new_text_en="Article 14 (v2): 10-year exemption.",
        amending_law_id="LEG-DECREE-9-2024",
        amending_instrument=InstrumentType.LEGISLATIVE_DECREE,
        effective_date=date(2024, 3, 15),
        actor_id="official-gazette",
        occurred_at=_utc(2024, 3, 15),
    )

    # Suspend on 2025-01-01, resume on 2025-06-01 (must restore MODIFIED, not plain ACTIVE!)
    law.suspend(
        acting_law_id="LAW-3-2025",
        acting_instrument=InstrumentType.PARLIAMENTARY_LAW,
        effective_from=date(2025, 1, 1),
        actor_id="official-gazette",
        occurred_at=_utc(2025, 1, 1),
    )
    assert law.status == LawStatus.SUSPENDED

    law.resume(
        acting_law_id="LAW-8-2025",
        acting_instrument=InstrumentType.PARLIAMENTARY_LAW,
        resume_date=date(2025, 6, 1),
        actor_id="official-gazette",
        occurred_at=_utc(2025, 6, 1),
    )
    assert law.status == LawStatus.MODIFIED

    # Repeal/replace whole law on 2026-08-01 via Law 22/2026
    law.replace(
        superseding_law_id="LAW-22-2026",
        superseding_instrument=InstrumentType.PARLIAMENTARY_LAW,
        effective_date=date(2026, 8, 1),
        actor_id="official-gazette",
        occurred_at=_utc(2026, 8, 1),
    )
    assert law.status == LawStatus.REPLACED

    # Verify exact point-in-time reconstruction across 5 dates:
    # (a) Before effective date (2021-06-15) -> SCHEDULED, 0 active articles
    assert law.status_as_of(date(2021, 6, 15)) == LawStatus.SCHEDULED
    assert law.consolidated_articles_as_of(date(2021, 6, 15)) == []

    # (b) 2023-06-01 -> ACTIVE, Art 14 is v1, natural order is ['2', '10', '14']
    assert law.status_as_of(date(2023, 6, 1)) == LawStatus.ACTIVE
    arts_2023 = law.consolidated_articles_as_of(date(2023, 6, 1))
    assert [a.article_number for a in arts_2023] == ["2", "10", "14"]
    art14_2023 = law.article_as_of("14", date(2023, 6, 1))
    assert art14_2023 is not None and art14_2023.version == 1
    assert "٥ سنوات" in art14_2023.text_ar

    # (c) 2024-06-01 -> MODIFIED, Art 14 is v2
    assert law.status_as_of(date(2024, 6, 1)) == LawStatus.MODIFIED
    art14_2024 = law.article_as_of("14", date(2024, 6, 1))
    assert art14_2024 is not None and art14_2024.version == 2
    assert "١٠ سنوات" in art14_2024.text_ar

    # (d) 2025-03-01 -> SUSPENDED
    assert law.status_as_of(date(2025, 3, 1)) == LawStatus.SUSPENDED
    art14_susp = law.article_as_of("14", date(2025, 3, 1))
    assert art14_susp is not None and art14_susp.status == ArticleStatus.SUSPENDED

    # (e) 2026-10-01 -> REPLACED, 0 active articles
    assert law.status_as_of(date(2026, 10, 1)) == LawStatus.REPLACED
    assert law.article_as_of("14", date(2026, 10, 1)) is None

    # Verify Module B cascade impact checks across timeline:
    anchor_v1 = CitationRef(law_id="LAW-18-2021", article_number="14", pinned_version=1)
    anchor_v2 = CitationRef(law_id="LAW-18-2021", article_number="14", pinned_version=2)

    imp_2023 = law.evaluate_citation_impact(anchor_v1, date(2023, 6, 1))
    assert imp_2023.status == ImpactStatus.ALIGNED and not imp_2023.needs_legal_review

    imp_2024_stale = law.evaluate_citation_impact(anchor_v1, date(2024, 6, 1))
    assert imp_2024_stale.status == ImpactStatus.AMENDED_SUPERIOR
    assert imp_2024_stale.needs_legal_review
    assert imp_2024_stale.affecting_law_id == "LEG-DECREE-9-2024"

    imp_2024_repinned = law.evaluate_citation_impact(anchor_v2, date(2024, 6, 1))
    assert imp_2024_repinned.status == ImpactStatus.ALIGNED and not imp_2024_repinned.needs_legal_review

    imp_2025_susp = law.evaluate_citation_impact(anchor_v2, date(2025, 3, 1))
    assert imp_2025_susp.status == ImpactStatus.SUSPENDED_SUPERIOR

    imp_2026_rep = law.evaluate_citation_impact(anchor_v2, date(2026, 10, 1))
    assert imp_2026_rep.status == ImpactStatus.REPEALED_SUPERIOR
    assert imp_2026_rep.affecting_law_id == "LAW-22-2026"


# ── 5. Amendment DAG Cycle Rejection & Lineage BFS ───────────────────────────


def test_legislation_graph_cycle_rejection_and_lineage() -> None:
    graph = LegislationGraph()

    # Self-loop rejected immediately
    with pytest.raises(GraphCycleError):
        LawRelation(
            source_law_id="LAW-18-2021",
            target_law_id="LAW-18-2021",
            relation_type=RelationType.AMENDS,
            effective_date=date(2021, 7, 1),
        )

    r1 = LawRelation(
        source_law_id="LAW-18-2021",
        target_law_id="LAW-10-2007",
        relation_type=RelationType.SUPERSEDES,
        effective_date=date(2021, 7, 1),
    )
    r2 = LawRelation(
        source_law_id="LEG-DECREE-9-2024",
        target_law_id="LAW-18-2021",
        relation_type=RelationType.AMENDS,
        effective_date=date(2024, 3, 15),
        target_articles=("14",),
    )
    graph.add_relation(
        r1,
        source_instrument=InstrumentType.PARLIAMENTARY_LAW,
        target_instrument=InstrumentType.PARLIAMENTARY_LAW,
    )
    graph.add_relation(
        r2,
        source_instrument=InstrumentType.LEGISLATIVE_DECREE,
        target_instrument=InstrumentType.PARLIAMENTARY_LAW,
    )

    # Multi-hop cycle (LAW-10-2007 -> LEG-DECREE-9-2024) must be rejected
    with pytest.raises(GraphCycleError):
        graph.add_relation(
            LawRelation(
                source_law_id="LAW-10-2007",
                target_law_id="LEG-DECREE-9-2024",
                relation_type=RelationType.AMENDS,
                effective_date=date(2025, 1, 1),
            )
        )

    # Lower norm modifying higher norm in graph rejected
    with pytest.raises(NormHierarchyViolationError):
        graph.add_relation(
            LawRelation(
                source_law_id="CAB-RES-1-2025",
                target_law_id="LAW-18-2021",
                relation_type=RelationType.REPEALS,
                effective_date=date(2025, 1, 1),
            ),
            source_instrument=InstrumentType.CABINET_RESOLUTION,
            target_instrument=InstrumentType.PARLIAMENTARY_LAW,
        )

    assert graph.topological_order() == ["LEG-DECREE-9-2024", "LAW-18-2021", "LAW-10-2007"]
    lineage_2022 = graph.lineage_bfs("LAW-18-2021", as_of=date(2022, 1, 1))
    assert len(lineage_2022) == 1 and lineage_2022[0][0] == r1
    lineage_2025 = graph.lineage_bfs("LAW-18-2021", as_of=date(2025, 1, 1))
    assert len(lineage_2025) == 2


# ── 6. WORM Hash-Chained Audit Ledger Tamper Detection ───────────────────────


def test_worm_lifecycle_event_chain_and_tamper_detection() -> None:
    law = _sample_active_law()
    law.amend_article(
        article_number="14",
        new_text_ar="نص معدل",
        amending_law_id="LAW-9-2024",
        amending_instrument=InstrumentType.PARLIAMENTARY_LAW,
        effective_date=date(2024, 3, 15),
        actor_id="official-gazette",
        occurred_at=_utc(2024, 3, 15),
    )
    pending = law.pull_pending_events()
    assert len(pending) == 4  # created, scheduled, activated, amended

    chain = []
    prev_hash = GENESIS_HASH
    for idx, p_ev in enumerate(pending, start=1):
        ev = p_ev.to_sequenced(seq=idx, prev_hash=prev_hash)
        chain.append(ev)
        prev_hash = ev.event_hash

    assert verify_event_chain(chain) is True

    # 1. Payload field tampering breaks SHA-256 verification
    tampered_event = dataclasses.replace(chain[2], reason="forged backdated reason")
    forged_chain = [chain[0], chain[1], tampered_event, chain[3]]
    with pytest.raises(AuditChainTamperError, match="payload hash mismatch"):
        verify_event_chain(forged_chain)

    # 2. Deleting an intermediate event breaks sequence / prev_hash link
    with pytest.raises(AuditChainTamperError, match="sequence gap"):
        verify_event_chain([chain[0], chain[2], chain[3]])
