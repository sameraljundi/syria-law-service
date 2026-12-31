"""Step 5 verification tests: Ed25519 signed snapshots, 1-byte tamper rejection, air-gapped zero-network queries, and CLI tools."""
from __future__ import annotations

import shutil
import socket
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from law_service.application import (
    AmendArticleCommand,
    DraftArticleInput,
    EnactLawCommand,
    LawCommandService,
)
from law_service.distribution import (
    EMBEDDINGS_FILENAME,
    LAWS_DB_FILENAME,
    MANIFEST_FILENAME,
    SIGNATURE_FILENAME,
    SnapshotBuilder,
    SnapshotIntegrityError,
    SnapshotNationalLawAdapter,
    generate_ed25519_keypair,
    verify_snapshot_bundle,
)
from law_service.domain import (
    CitationRef,
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    ImpactStatus,
    InstrumentType,
    LawSearchFilter,
    LawStatus,
    UnauthorizedActionError,
)
from law_service.infrastructure.persistence import (
    SqliteUnitOfWork,
    init_sqlite_database,
)


def _utc(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, 10, 0, 0, tzinfo=timezone.utc)


CENTRAL_ADMIN = ConsumerPrincipal(
    consumer_id="official-gazette",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
    can_view_drafts=True,
)

MINISTRY_FINANCE = ConsumerPrincipal(
    consumer_id="ministry-of-finance",
    tier=ConsumerTier.GOV_MINISTRY,
    entity_id="ministry_of_finance",
    clearance=ClearanceLevel.GOV_INTERNAL,
)


def _seed_source_database(db_path: Path) -> None:
    init_sqlite_database(db_path).close()
    cmd = LawCommandService(lambda: SqliteUnitOfWork(db_path))

    # 1. Published Parliamentary Law
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-18-2021",
            law_number="Law 18/2021",
            title_ar="قانون الاستثمار رقم ١٨ لعام ٢٠٢١",
            title_en="Investment Law 18/2021",
            year=2021,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2021, 7, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("investment", "tax"),
            implementing_entities=("ministry_of_economy", "ministry_of_finance"),
            articles=(
                DraftArticleInput(
                    article_number="14",
                    text_ar="المادة ١٤: إعفاء ضريبي لمدة ٥ سنوات.",
                    text_en="Article 14: 5-year tax exemption.",
                ),
            ),
            occurred_at=_utc(2021, 7, 1),
        ),
        CENTRAL_ADMIN,
    )

    # 2. Unpublished DRAFT bill (must be excluded from offline bundle while keeping global WORM chain intact!)
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-900-2027",
            law_number="Draft Bill 900/2027",
            title_ar="مسودة قانون غير منشور",
            year=2027,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2027, 1, 1),
            initial_status=LawStatus.DRAFT,
            domains=("tax",),
            implementing_entities=("ministry_of_finance",),
            articles=(DraftArticleInput(article_number="1", text_ar="نص مسودة سري."),),
            occurred_at=_utc(2026, 5, 1),
        ),
        CENTRAL_ADMIN,
    )

    # 3. Amend Law 18/2021 Art 14 via Legislative Decree 9/2024
    cmd.enact_law(
        EnactLawCommand(
            law_id="LEG-DECREE-9-2024",
            law_number="Legislative Decree 9/2024",
            title_ar="المرسوم التشريعي رقم ٩ لعام ٢٠٢٤",
            year=2024,
            instrument_type=InstrumentType.LEGISLATIVE_DECREE,
            issuing_authority="President of the Republic",
            effective_from=date(2024, 3, 15),
            initial_status=LawStatus.ACTIVE,
            domains=("investment", "tax"),
            occurred_at=_utc(2024, 3, 15),
        ),
        CENTRAL_ADMIN,
    )
    cmd.amend_article(
        AmendArticleCommand(
            target_law_id="LAW-18-2021",
            article_number="14",
            new_text_ar="المادة ١٤ المعدلة: إعفاء ضريبي لمدة ١٠ سنوات.",
            new_text_en="Article 14 amended: 10-year tax exemption.",
            amending_law_id="LEG-DECREE-9-2024",
            amending_instrument=InstrumentType.LEGISLATIVE_DECREE,
            effective_date=date(2024, 3, 15),
            occurred_at=_utc(2024, 3, 15),
        ),
        CENTRAL_ADMIN,
    )


def _flip_one_byte(file_path: Path, offset: int = 16) -> None:
    raw = bytearray(file_path.read_bytes())
    pos = min(offset, len(raw) - 1)
    raw[pos] ^= 0x01
    file_path.write_bytes(bytes(raw))


def test_ed25519_verification_and_single_byte_tamper_rejection(tmp_path: Path) -> None:
    src_db = tmp_path / "authority.sqlite"
    _seed_source_database(src_db)

    priv_pem, pub_pem = generate_ed25519_keypair()
    _, rogue_pub_pem = generate_ed25519_keypair()

    bundle_dir = tmp_path / "snapshot-v1"
    builder = SnapshotBuilder(lambda: SqliteUnitOfWork(src_db))
    built = builder.build(
        output_dir=bundle_dir,
        release_id="rel-2026-12-10",
        private_key_pem=priv_pem,
        record_release_in_source=True,
    )

    assert built.manifest.law_count == 2  # LAW-18-2021 + LEG-DECREE-9-2024; DRAFT LAW-900-2027 excluded!
    assert built.manifest.article_version_count == 2  # Art 14 v1 + v2
    assert built.manifest.ledger_tip_seq == 4

    # Valid bundle verifies cleanly with trusted public key
    verified = verify_snapshot_bundle(bundle_dir, public_key_pem=pub_pem)
    assert verified == built.manifest

    # Wrong / untrusted public key fails hard
    with pytest.raises(SnapshotIntegrityError, match="signature verification failed"):
        verify_snapshot_bundle(bundle_dir, public_key_pem=rogue_pub_pem)

    # Missing public key fails closed
    with pytest.raises(SnapshotIntegrityError, match="public key is required"):
        SnapshotNationalLawAdapter.load(bundle_dir)

    # 1-byte tamper in EACH bundle file must abort verification BEFORE opening adapter
    for target_filename in (
        LAWS_DB_FILENAME,
        EMBEDDINGS_FILENAME,
        MANIFEST_FILENAME,
        SIGNATURE_FILENAME,
    ):
        tampered_dir = tmp_path / f"tampered-{target_filename}"
        shutil.copytree(bundle_dir, tampered_dir)
        _flip_one_byte(tampered_dir / target_filename, offset=8)

        with pytest.raises(SnapshotIntegrityError):
            SnapshotNationalLawAdapter.load(tampered_dir, public_key_pem=pub_pem)


def test_air_gapped_snapshot_adapter_zero_network_readonly_and_cascade_checks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_db = tmp_path / "authority.sqlite"
    _seed_source_database(src_db)
    priv_pem, pub_pem = generate_ed25519_keypair()
    pub_path = tmp_path / "authority_pub.pem"
    pub_path.write_bytes(pub_pem)

    bundle_dir = tmp_path / "offline-bundle"
    SnapshotBuilder(lambda: SqliteUnitOfWork(src_db)).build(
        output_dir=bundle_dir,
        release_id="rel-airgapped-01",
        private_key_pem=priv_pem,
    )

    # Enforce strict air-gap: any socket connect attempt explodes immediately
    def _block_network(*_args, **_kwargs):
        raise AssertionError("AIR-GAP VIOLATION: outbound network socket attempted!")

    monkeypatch.setattr(socket.socket, "connect", _block_network)

    # Load offline adapter directly from `law_service.distribution` (works even when httpx is uninstalled!)
    adapter = SnapshotNationalLawAdapter.load(
        bundle_dir,
        public_key_path=pub_path,
    )
    assert isinstance(adapter, SnapshotNationalLawAdapter)

    # 1. Temporal search & `as_of` point-in-time queries offline
    hits_2025 = adapter.search_laws(
        LawSearchFilter(query="tax exemption إعفاء ضريبي", as_of_date=date(2025, 1, 1)),
        principal=MINISTRY_FINANCE,
    )
    assert len(hits_2025) == 1
    assert hits_2025[0].law_id == "LAW-18-2021"
    assert hits_2025[0].article_version == 2

    art_2022 = adapter.get_article_as_of(
        "LAW-18-2021", "14", as_of_date=date(2022, 6, 1), principal=MINISTRY_FINANCE
    )
    assert art_2022 is not None and art_2022.version == 1

    # Draft law is completely absent from offline bundle
    assert adapter.get_law_as_of("LAW-900-2027", principal=CENTRAL_ADMIN) is None

    # 2. History & WORM chain verification offline
    hist = adapter.get_law_history("LAW-18-2021", principal=MINISTRY_FINANCE)
    assert hist is not None and hist.chain_verified is True
    assert len(hist.events) == 2

    # 3. Offline `list_changes_since` & `check_citation_impacts` for air-gapped Ministry Module B
    feed = adapter.list_changes_since(
        0, entity_id="ministry_of_finance", principal=MINISTRY_FINANCE
    )
    assert len(feed.events) == 2  # DRAFT event filtered out, both LAW-18-2021 events delivered
    assert all(ev.law_id == "LAW-18-2021" for ev in feed.events)

    impacts = adapter.check_citation_impacts(
        [
            CitationRef(law_id="LAW-18-2021", article_number="14", pinned_version=1),
            CitationRef(law_id="LAW-18-2021", article_number="14", pinned_version=2),
        ],
        as_of_date=date(2025, 1, 1),
        principal=MINISTRY_FINANCE,
    )
    assert impacts[0].status == ImpactStatus.AMENDED_SUPERIOR
    assert impacts[0].needs_legal_review is True
    assert impacts[0].affecting_law_id == "LEG-DECREE-9-2024"
    assert impacts[1].status == ImpactStatus.ALIGNED

    # 4. Mutations strictly rejected on air-gapped snapshot
    with pytest.raises(UnauthorizedActionError):
        adapter.mutate_forbidden("amend_article")
    with adapter.open_readonly_uow() as ro_uow:
        loaded_law = ro_uow.laws.get_by_id("LAW-18-2021")
        assert loaded_law is not None
        with pytest.raises(UnauthorizedActionError):
            ro_uow.laws.save(loaded_law)


def test_cli_build_and_verify_scripts_exit_codes(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    build_script = repo_root / "scripts" / "build_law_snapshot.py"
    verify_script = repo_root / "scripts" / "verify_law_snapshot.py"

    src_db = tmp_path / "cli_src.sqlite"
    _seed_source_database(src_db)
    keys_dir = tmp_path / "keys"
    out_dir = tmp_path / "cli_bundle"

    # 1. Build snapshot via CLI
    res_build = subprocess.run(
        [
            sys.executable,
            str(build_script),
            "--sqlite-db",
            str(src_db),
            "--output-dir",
            str(out_dir),
            "--release-id",
            "cli-rel-001",
            "--generate-keypair-dir",
            str(keys_dir),
            "--record-release",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_build.returncode == 0, res_build.stderr

    pub_key_path = keys_dir / "authority_public.pem"
    assert pub_key_path.is_file()

    # 2. Verify valid snapshot via CLI -> exit code 0
    res_verify_ok = subprocess.run(
        [
            sys.executable,
            str(verify_script),
            "--snapshot-dir",
            str(out_dir),
            "--public-key",
            str(pub_key_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_verify_ok.returncode == 0, res_verify_ok.stderr
    assert '"verified": true' in res_verify_ok.stdout

    # 3. Tamper 1 byte in laws.sqlite -> verify CLI exits non-zero
    _flip_one_byte(out_dir / LAWS_DB_FILENAME, offset=32)
    res_verify_bad = subprocess.run(
        [
            sys.executable,
            str(verify_script),
            "--snapshot-dir",
            str(out_dir),
            "--public-key",
            str(pub_key_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_verify_bad.returncode != 0
    assert "SNAPSHOT VERIFICATION FAILED" in res_verify_bad.stderr
