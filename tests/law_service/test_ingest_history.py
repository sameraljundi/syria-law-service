"""Tests that a new import continues the event log of the accepted database."""
from __future__ import annotations

import shutil
import sqlite3
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from law_service.application import (
    AmendArticleCommand,
    DraftArticleInput,
    EnactLawCommand,
    LawCommandService,
    TransitionLawCommand,
)
from law_service.distribution import (
    SnapshotBuilder,
    generate_ed25519_keypair,
    verify_snapshot_bundle,
)
from law_service.domain import (
    AuditChainTamperError,
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    InstrumentType,
    LawAction,
    LawRelation,
    LawStatus,
    LifecycleEventType,
    RelationType,
    verify_event_chain,
)
from law_service.infrastructure.persistence import SqliteUnitOfWork, init_sqlite_database
from law_service.ingest import history, pipeline
from law_service.ingest.history import HistoryUpdate, continue_history
from law_service.ingest.pipeline import (
    IMPORT_ACTOR_ID,
    IngestReport,
    PreparedLaw,
    enact_prepared_laws,
    write_amendment_links,
)

FIRST = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
SECOND = datetime(2027, 1, 5, 12, tzinfo=timezone.utc)

_KINDS = {
    "LAW": InstrumentType.PARLIAMENTARY_LAW,
    "LEG-DECREE": InstrumentType.LEGISLATIVE_DECREE,
    "PRES-DEC": InstrumentType.PRESIDENTIAL_DECREE,
}


def _law(law_id: str, *texts: str, keywords: tuple[str, ...] = (), **changes) -> PreparedLaw:
    kind, number, year = law_id.rsplit("-", 2)
    prepared = PreparedLaw(
        law_id=law_id,
        law_number=number,
        title_ar=f"نص رقم {number} لعام {year}",
        year=int(year),
        instrument_type=_KINDS[kind],
        issuing_authority="مجلس الشعب",
        effective_from=date(int(year), 3, 1),
        effective_to=None,
        date_precision="day",
        articles=tuple((str(i), text) for i, text in enumerate(texts, start=1)),
        unsplit=False,
        aliases=(),
        keywords=("source:test", *keywords),
        body="\n".join(texts),
        source_path=f"{law_id}.pdf",
        source_tag="test",
        page_active=True,
    )
    return replace(prepared, **changes)


LAWS = (
    _law("LAW-1-2001", "تطبق الرسوم على المستوردات.", "ينشر هذا القانون."),
    _law("LAW-2-2005", "يعفى المزارعون من الرسوم.", "يلغى القانون رقم 1 لعام 2001."),
    _law("LEG-DECREE-2-2022", "يمنح عفو عام."),
    _law("PRES-DEC-2-2022", "يمنح عفو عام."),
)


def _import(path: Path, laws=LAWS) -> Path:
    """Read every law into an empty database, as each import does."""
    path.unlink(missing_ok=True)
    init_sqlite_database(path).close()
    report = IngestReport(started_at="")
    factory = lambda: SqliteUnitOfWork(path)  # noqa: E731
    enact_prepared_laws(list(laws), uow_factory=factory, report=report)
    write_amendment_links(list(laws), uow_factory=factory, report=report)
    assert report.enact_errors == []
    return path


def _swap(law_id: str, *new: PreparedLaw) -> tuple[PreparedLaw, ...]:
    return tuple(law for law in LAWS if law.law_id != law_id) + new


def _events(path: Path):
    with SqliteUnitOfWork(path, read_only=True) as uow:
        return uow.ledger.list_events_since(0, limit=10_000)


def _read(path: Path, law_id: str):
    with SqliteUnitOfWork(path, read_only=True) as uow:
        return uow.laws.get_by_id(law_id)


def _links(path: Path, source: str) -> set[tuple[str, str]]:
    with SqliteUnitOfWork(path, read_only=True) as uow:
        relations = uow.relations.get_relations_for_law(source)
    return {(r.target_law_id, r.relation_type.value) for r in relations if r.source_law_id == source}


@pytest.fixture
def base(tmp_path: Path) -> Path:
    return _import(tmp_path / "base.sqlite")


def _continue(base: Path, laws, name: str = "next") -> tuple[Path, HistoryUpdate]:
    rebuilt = _import(base.with_name(f"{name}.rebuilt.sqlite"), laws)
    target = base.with_name(f"{name}.sqlite")
    update = continue_history(
        base_db=base,
        rebuilt_db=rebuilt,
        target_db=target,
        actor_id=IMPORT_ACTOR_ID,
        occurred_at=SECOND,
    )
    return target, update


def _assert_continues(base: Path, target: Path) -> None:
    before, after = _events(base), _events(target)
    assert after[: len(before)] == before
    assert verify_event_chain(after)


# --- what is added to the log ------------------------------------------------


def test_the_same_import_adds_nothing(base: Path) -> None:
    target, update = _continue(base, LAWS)
    assert not update.has_changes
    assert _events(target) == _events(base)


def test_a_corrected_text_adds_one_event_and_is_not_an_amendment(base: Path) -> None:
    fixed = _law("LAW-1-2001", "لا تطبق الرسوم على المستوردات.", "ينشر هذا القانون.")
    target, update = _continue(base, _swap("LAW-1-2001", fixed))

    assert (update.base_tip_seq, update.tip_seq) == (4, 5)
    assert update.corrected == ("LAW-1-2001",)
    assert update.added == update.withdrawn == update.held_back == ()
    _assert_continues(base, target)

    law = _read(target, "LAW-1-2001")
    article = law.article_as_of("1", date(2010, 1, 1))
    assert article.text_ar == "لا تطبق الرسوم على المستوردات."
    assert (article.version, law.status, law.version) == (1, LawStatus.ACTIVE, 1)

    event = _events(target)[-1]
    old = _read(base, "LAW-1-2001").article_as_of("1", date(2010, 1, 1))
    assert (event.law_id, event.actor_id, event.occurred_at) == (law.id.value, IMPORT_ACTOR_ID, SECOND)
    assert (event.from_status, event.to_status) == ("active", "active")
    assert event.metadata["record_change"] == "corrected"
    assert event.metadata["articles_changed"] == [
        {"article": "1", "before": str(old.content_hash), "after": str(article.content_hash)}
    ]


def test_a_corrected_law_leaves_no_old_article_behind(base: Path) -> None:
    fixed = _law("LAW-1-2001", "تطبق الرسوم على المستوردات.", effective_to=date(2005, 3, 1))
    target, _ = _continue(base, _swap("LAW-1-2001", fixed))
    metadata = _events(target)[-1].metadata
    assert metadata["articles_removed"] == ["2"]
    assert metadata["fields"]["effective_to"] == {"before": None, "after": "2005-03-01"}
    conn = sqlite3.connect(target)
    for table in ("law_articles", "law_article_versions", "law_article_versions_fts"):
        rows = conn.execute(f"SELECT article_number FROM {table} WHERE law_id = 'LAW-1-2001'")
        assert rows.fetchall() == [("1",)], table
    conn.close()


def test_a_new_law_is_added_to_the_end(base: Path) -> None:
    target, update = _continue(base, (*LAWS, _law("LAW-9-2026", "نص جديد.")))
    assert update.added == ("LAW-9-2026",)
    _assert_continues(base, target)
    event = _events(target)[-1]
    assert (event.seq, event.event_type, event.from_status) == (5, LifecycleEventType.LAW_CREATED, None)
    assert "record_change" not in event.metadata


def test_a_merged_duplicate_makes_the_log_longer_not_shorter(base: Path) -> None:
    fewer = _swap("PRES-DEC-2-2022")
    target, update = _continue(base, fewer)
    assert update.withdrawn == ("PRES-DEC-2-2022",)
    assert _read(target, "PRES-DEC-2-2022") is None
    assert len(_events(target)) == 5
    assert len(_events(_import(base.with_name("restart.sqlite"), fewer))) == 3
    _assert_continues(base, target)
    event = _events(target)[-1]
    assert (event.event_type, event.to_status) == (LifecycleEventType.LAW_CANCELLED, "cancelled")
    assert event.metadata["record_change"] == "withdrawn"
    assert "not a repeal" in event.reason


def test_a_corrected_id_names_the_record_that_takes_its_place(base: Path) -> None:
    renamed = _law("PRES-DEC-3-2023", "يمنح عفو عام.", keywords=("id_corrected_from:PRES-DEC-2-2022",))
    target, update = _continue(base, _swap("PRES-DEC-2-2022", renamed))
    assert (update.withdrawn, update.added) == (("PRES-DEC-2-2022",), ("PRES-DEC-3-2023",))
    withdrawn = next(e for e in _events(target) if e.metadata.get("record_change") == "withdrawn")
    assert withdrawn.metadata["replaced_by"] == "PRES-DEC-3-2023"


def test_a_changed_link_is_logged_on_the_law_that_makes_it(base: Path) -> None:
    assert _links(base, "LAW-2-2005") == {("LAW-1-2001", "repeals")}
    fixed = _law("LAW-2-2005", "يعفى المزارعون من الرسوم.", "يلغى القانون رقم 1 لعام 2001.", body="لا شيء")
    target, update = _continue(base, _swap("LAW-2-2005", fixed))
    assert update.corrected == ("LAW-2-2005",)
    assert _links(target, "LAW-2-2005") == set()
    assert _events(target)[-1].metadata["links_removed"] == ["repeals:LAW-1-2001"]


def test_a_name_goes_back_to_the_law_that_lost_it(tmp_path: Path) -> None:
    code = _law("LEG-DECREE-84-1949", "الالتزام سبب صحيح.", aliases=("القانون المدني",))
    wrong = _law("PRES-DEC-187-2025", "يعين مدير الطيران المدني.", aliases=("القانون المدني",))
    base = _import(tmp_path / "base.sqlite", (code, wrong))
    target, _ = _continue(base, (code, replace(wrong, aliases=())))
    with SqliteUnitOfWork(target, read_only=True) as uow:
        assert uow.laws.resolve_alias("القانون المدني") == "LEG-DECREE-84-1949"


def test_several_versions_follow_each_other(base: Path) -> None:
    second, _ = _continue(base, _swap("PRES-DEC-2-2022"), "second")
    third, update = _continue(second, LAWS, "third")
    assert (update.base_tip_seq, update.tip_seq, update.added) == (5, 6, ("PRES-DEC-2-2022",))
    _assert_continues(second, third)


# --- changes that the authority made ---------------------------------------------

AUTHORITY = ConsumerPrincipal(
    consumer_id="central-gazette",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
    can_view_drafts=True,
)


def _enact(base: Path, law_id: str, title: str = "") -> None:
    number, year = law_id.split("-")[1:]
    LawCommandService(lambda: SqliteUnitOfWork(base)).enact_law(
        EnactLawCommand(
            law_id=law_id,
            law_number=number,
            title_ar=title or f"القانون رقم {number} لعام {year}",
            year=int(year),
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="مجلس الشعب",
            effective_from=date(int(year), 12, 1),
            initial_status=LawStatus.ACTIVE,
            articles=(DraftArticleInput(article_number="1", text_ar="نص أدخله شخص."),),
            occurred_at=FIRST,
        ),
        AUTHORITY,
    )


def _amend(base: Path, target: str, by: str, on: date = date(2026, 12, 1)) -> None:
    LawCommandService(lambda: SqliteUnitOfWork(base)).amend_article(
        AmendArticleCommand(
            target_law_id=target,
            article_number="1",
            new_text_ar="تلغى الرسوم.",
            amending_law_id=by,
            amending_instrument=InstrumentType.PARLIAMENTARY_LAW,
            effective_date=on,
            occurred_at=FIRST,
        ),
        AUTHORITY,
    )


def _record_legacy_amendment(base: Path, target: str, by: str, on: date = date(2026, 12, 1)) -> None:
    """Write a pre-existing amendment/relation referencing a law not yet in the database."""
    with SqliteUnitOfWork(base) as uow:
        law = uow.laws.get_by_id(target)
        assert law is not None
        law.amend_article(
            article_number="1",
            new_text_ar="تلغى الرسوم.",
            amending_law_id=by,
            amending_instrument=InstrumentType.PARLIAMENTARY_LAW,
            effective_date=on,
            actor_id=AUTHORITY.consumer_id,
            occurred_at=FIRST,
        )
        uow.laws.save(law)
        uow.relations.add_relation(
            LawRelation(by, target, RelationType.AMENDS, on, ("1",), "")
        )
        uow.commit()


def test_changes_of_the_authority_are_kept_and_reported(base: Path) -> None:
    _enact(base, "LAW-7-2026")
    _amend(base, "LAW-1-2001", "LAW-7-2026")
    fixed = _law("LAW-1-2001", "لا تطبق الرسوم على المستوردات.", "ينشر هذا القانون.")
    target, update = _continue(base, _swap("LAW-1-2001", fixed))

    assert update.held_back == ("LAW-1-2001",)
    assert not update.has_changes
    assert _read(target, "LAW-1-2001") == _read(base, "LAW-1-2001")
    assert _read(target, "LAW-7-2026") == _read(base, "LAW-7-2026")
    assert ("LAW-1-2001", "amends") in _links(target, "LAW-7-2026")


def test_a_repeal_by_the_authority_is_not_undone(base: Path) -> None:
    LawCommandService(lambda: SqliteUnitOfWork(base)).transition_law(
        TransitionLawCommand(
            target_law_id="LAW-1-2001",
            action=LawAction.CANCEL,
            effective_date=date(2005, 3, 1),
            acting_law_id="LAW-2-2005",
            acting_instrument=InstrumentType.PARLIAMENTARY_LAW,
            occurred_at=FIRST,
        ),
        AUTHORITY,
    )
    target, update = _continue(base, LAWS)
    assert update.held_back == ("LAW-1-2001",)
    assert _read(target, "LAW-1-2001").status == LawStatus.CANCELLED


def test_a_law_that_a_person_entered_first_is_not_overwritten(base: Path) -> None:
    _enact(base, "LAW-9-2026")
    target, update = _continue(base, (*LAWS, _law("LAW-9-2026", "نص من المصدر.")))
    assert (update.added, update.held_back) == ((), ("LAW-9-2026",))
    assert _read(target, "LAW-9-2026") == _read(base, "LAW-9-2026")


def test_a_law_named_by_a_person_before_the_import_had_it_is_added(base: Path) -> None:
    _record_legacy_amendment(base, "LAW-1-2001", "LAW-9-2026")
    target, update = _continue(base, (*LAWS, _law("LAW-9-2026", "تلغى الرسوم.")))
    assert update.added == ("LAW-9-2026",)
    assert ("LAW-1-2001", "amends") in _links(target, "LAW-9-2026")


def _link_by_hand(base: Path, source: str, target: str) -> None:
    with SqliteUnitOfWork(base) as uow:
        uow.relations.add_relation(LawRelation(source, target, RelationType.AMENDS, date(2022, 3, 1), (), "checked"))
        uow.commit()


def test_a_link_that_a_person_confirmed_is_kept(base: Path) -> None:
    _link_by_hand(base, "LEG-DECREE-2-2022", "LAW-2-2005")
    fixed = _law("LEG-DECREE-2-2022", "يمنح عفو عام عن الجنح.")
    target, update = _continue(base, _swap("LEG-DECREE-2-2022", fixed))
    assert (update.corrected, update.held_back) == (("LEG-DECREE-2-2022",), ())
    assert _links(target, "LEG-DECREE-2-2022") == {("LAW-2-2005", "amends")}


def _set_link_note(path: Path, source: str, note: str) -> None:
    conn = sqlite3.connect(path)
    changed = conn.execute("UPDATE law_relations SET note = ? WHERE source_law_id = ?", (note, source)).rowcount
    conn.commit()
    conn.close()
    assert changed == 1


@pytest.mark.parametrize("note", ["checked", "checked, it was unconfirmed before"])
def test_an_import_link_that_a_person_confirmed_stays_confirmed(base: Path, note: str) -> None:
    _set_link_note(base, "LAW-2-2005", note)
    same, update = _continue(base, LAWS, "same")
    assert not update.has_changes

    fixed = _law("LAW-2-2005", "يلغى القانون رقم 1 لعام 2001.", "ينشر هذا القانون.")
    for changed in (_swap("LAW-2-2005", fixed), _swap("LAW-2-2005", _law("LAW-2-2005", "نص بلا رابط."))):
        target, update = _continue(same, changed)
        assert update.corrected == ("LAW-2-2005",)
        with SqliteUnitOfWork(target, read_only=True) as uow:
            links = [r for r in uow.relations.load_graph().all_relations() if r.source_law_id == "LAW-2-2005"]
        assert [(r.target_law_id, r.note) for r in links] == [("LAW-1-2001", note)]


def test_a_law_is_added_when_a_person_already_made_its_link(base: Path) -> None:
    late = _law("LAW-9-2026", "تعدل المادة 1 من القانون رقم 1 لعام 2001 وتصبح كما يلي.")
    link = _links(_import(base.with_name("check.sqlite"), (*LAWS, late)), "LAW-9-2026")
    assert link == {("LAW-1-2001", "amends")}
    _record_legacy_amendment(base, "LAW-1-2001", "LAW-9-2026", late.effective_from)

    target, update = _continue(base, (*LAWS, late))
    assert update.added == ("LAW-9-2026",)
    assert _links(target, "LAW-9-2026") == link


def test_a_law_that_a_kept_link_names_is_not_withdrawn(base: Path) -> None:
    _link_by_hand(base, "PRES-DEC-2-2022", "LAW-2-2005")
    # LAW-2-2005 is kept because of that link, and its own link keeps LAW-1-2001
    target, update = _continue(base, (LAWS[2],))
    assert update.held_back == ("LAW-1-2001", "LAW-2-2005", "PRES-DEC-2-2022")
    assert update.withdrawn == ()
    assert _links(target, "LAW-2-2005") == {("LAW-1-2001", "repeals")}


def test_a_link_that_would_make_a_circle_is_left_out_and_reported(base: Path) -> None:
    _enact(base, "LAW-7-2026")
    _amend(base, "LAW-2-2005", "LAW-7-2026")  # LAW-2-2005 keeps its link to LAW-1-2001
    turned = (
        _law("LAW-1-2001", "تطبق الرسوم.", "يلغى القانون رقم 2 لعام 2005."),
        _law("LAW-2-2005", "يعفى المزارعون من الرسوم."),
        *LAWS[2:],
    )
    rebuilt_links = _links(_import(base.with_name("check.sqlite"), turned), "LAW-1-2001")
    assert [target for target, _kind in rebuilt_links] == ["LAW-2-2005"]

    target, update = _continue(base, turned)
    assert (update.corrected, update.held_back) == (("LAW-1-2001",), ("LAW-2-2005",))
    assert [name.split()[::2] for name in update.links_left_out] == [["LAW-1-2001", "LAW-2-2005"]]
    assert _links(target, "LAW-1-2001") == set()

    again, second = _continue(target, turned, "again")
    assert not second.has_changes
    assert _events(again) == _events(target)


def _owner(path: Path, name: str) -> str | None:
    with SqliteUnitOfWork(path, read_only=True) as uow:
        return uow.laws.resolve_alias(name)


def test_a_person_s_law_keeps_a_name_that_a_corrected_law_shares(base: Path) -> None:
    _enact(base, "LAW-7-2026", title="قانون الرسوم")
    renamed = replace(LAWS[0], title_ar="قانون الرسوم")
    target, update = _continue(base, _swap("LAW-1-2001", renamed))
    assert update.corrected == ("LAW-1-2001",)
    assert _owner(target, "قانون الرسوم") == "LAW-7-2026"


def test_names_are_renewed_without_an_event(base: Path) -> None:
    conn = sqlite3.connect(base)
    conn.execute("DELETE FROM law_aliases WHERE law_id = 'LAW-1-2001'")
    conn.commit()
    conn.close()
    target, update = _continue(base, LAWS)
    assert update.has_changes and update.names_changed
    assert update.tip_seq == update.base_tip_seq
    assert _owner(target, "LAW-1-2001") == "LAW-1-2001"


def test_a_law_that_comes_back_has_the_new_text_only(base: Path) -> None:
    second, _ = _continue(base, _swap("PRES-DEC-2-2022"), "second")
    back = _law("PRES-DEC-2-2022", "يمنح عفو خاص.")
    third, _ = _continue(second, _swap("PRES-DEC-2-2022", back), "third")
    conn = sqlite3.connect(third)
    rows = conn.execute("SELECT text_ar FROM law_article_versions_fts WHERE law_id = 'PRES-DEC-2-2022'").fetchall()
    conn.close()
    assert rows == [("يمنح عفو خاص.",)]
    assert [e.event_type.value for e in _events(third) if e.law_id == "PRES-DEC-2-2022"] == [
        "law_created",
        "law_cancelled",
        "law_created",
    ]


def test_a_damaged_log_is_not_continued(base: Path) -> None:
    conn = sqlite3.connect(base)
    conn.execute("DROP TRIGGER trg_worm_events_no_update")
    conn.execute("UPDATE law_lifecycle_events SET reason = 'x' WHERE seq = 2")
    conn.commit()
    conn.close()
    with pytest.raises(AuditChainTamperError):
        _continue(base, LAWS)
    assert not base.with_name("next.sqlite").exists()


# --- releases --------------------------------------------------------------------


def test_a_release_with_fewer_laws_still_has_a_longer_log(base: Path, tmp_path: Path) -> None:
    target, _ = _continue(base, _swap("PRES-DEC-2-2022"))
    private, public = generate_ed25519_keypair()
    manifests = []
    for number, (database, moment) in enumerate(((base, FIRST), (target, SECOND)), start=1):
        output = tmp_path / f"release-{number}"
        SnapshotBuilder(lambda db=database: SqliteUnitOfWork(db, read_only=True)).build(
            output_dir=output, release_id=f"r{number}", private_key_pem=private, generated_at=moment
        )
        manifests.append(verify_snapshot_bundle(output, public_key_pem=public))
    first, second = manifests
    assert (first.law_count, second.law_count) == (4, 3)
    assert (first.ledger_tip_seq, second.ledger_tip_seq) == (4, 5)


# --- the whole import ---------------------------------------------------------------


@pytest.fixture
def run_import(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(pipeline, "require_pdftotext", lambda: None)
    monkeypatch.setattr(pipeline, "require_pypdf", lambda: None)
    monkeypatch.setattr(pipeline, "verify_canonical_db", lambda _path: {"ok": True})
    canonical = tmp_path / "laws.sqlite"

    def run(laws=LAWS, **options) -> IngestReport:
        def prepare(*, report: IngestReport, **_ignored) -> list[PreparedLaw]:
            report.prepare_errors.extend(options.get("errors", []))
            return list(laws)

        monkeypatch.setattr(pipeline, "prepare_corpus", prepare)
        return pipeline.rebuild_canonical_corpus(
            sqlite_db=canonical,
            laws_dir=tmp_path,
            marsoum_dir=tmp_path,
            report_path=tmp_path / "report.json",
            **{name: value for name, value in options.items() if name != "errors"},
        )

    run.canonical = canonical
    return run


def _files(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.glob("laws*"))


def test_the_first_import_starts_the_log(run_import, tmp_path: Path) -> None:
    report = run_import()
    assert len(_events(run_import.canonical)) == 4
    assert report.history["tip_seq"] == 4
    assert _files(tmp_path) == ["laws.sqlite"]


def test_the_next_import_continues_the_log_and_keeps_a_backup(run_import, tmp_path: Path) -> None:
    run_import()
    old = shutil.copy2(run_import.canonical, tmp_path / "old.sqlite")
    report = run_import(_swap("PRES-DEC-2-2022"), accept_losses=True)
    _assert_continues(Path(old), run_import.canonical)
    assert report.history["withdrawn"] == ("PRES-DEC-2-2022",)
    assert len(_events(run_import.canonical)) == 5
    backup = next(tmp_path.glob("laws.pre_reimport.*.bak"))
    assert _events(backup) == _events(Path(old))


def test_an_import_that_read_the_same_laws_leaves_the_database_alone(run_import, tmp_path: Path) -> None:
    run_import()
    before = run_import.canonical.read_bytes()
    report = run_import()
    assert run_import.canonical.read_bytes() == before
    assert report.history["tip_seq"] == report.history["base_tip_seq"] == 4
    assert _files(tmp_path) == ["laws.sqlite"]


@pytest.mark.parametrize(
    "change",
    [
        lambda path: _amend(path, "LAW-1-2001", "LAW-2-2005"),
        lambda path: _link_by_hand(path, "LEG-DECREE-2-2022", "LAW-2-2005"),  # Adds no event
    ],
    ids=["amendment", "link"],
)
def test_a_change_made_during_the_import_is_not_lost(run_import, monkeypatch: pytest.MonkeyPatch, change) -> None:
    run_import()
    review = pipeline.review_corpus

    def change_meanwhile(new: Path, current: Path):
        change(current)
        return review(new, current)

    monkeypatch.setattr(pipeline, "review_corpus", change_meanwhile)
    before = run_import.canonical.with_name("expected.sqlite")
    shutil.copyfile(run_import.canonical, before)
    change(before)
    with pytest.raises(RuntimeError, match="changed during the import"):
        run_import(_swap("LEG-DECREE-2-2022"), accept_losses=True)
    for law_id in ("LAW-1-2001", "LEG-DECREE-2-2022"):
        assert _read(run_import.canonical, law_id) == _read(before, law_id)
        assert _links(run_import.canonical, law_id) == _links(before, law_id)


def test_a_failure_while_adding_the_changes_leaves_the_database_alone(
    run_import, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_import()
    before = run_import.canonical.read_bytes()
    monkeypatch.setattr(history, "_check_result", _fail)
    with pytest.raises(history.HistoryError):
        run_import(_swap("PRES-DEC-2-2022"), accept_losses=True)
    assert run_import.canonical.read_bytes() == before
    assert not (tmp_path / "laws.rebuild.sqlite").exists()


def _fail(*_args) -> None:
    raise history.HistoryError("test")


def test_a_trial_import_does_not_touch_the_database(run_import, tmp_path: Path) -> None:
    run_import()
    before = run_import.canonical.read_bytes()
    run_import(_swap("PRES-DEC-2-2022"), replace_canonical=False)
    assert run_import.canonical.read_bytes() == before
    assert _files(tmp_path) == ["laws.rebuild.sqlite", "laws.sqlite"]
    assert len(_events(tmp_path / "laws.rebuild.sqlite")) == 5


def test_a_limited_import_cannot_replace_a_database(run_import) -> None:
    run_import()
    with pytest.raises(ValueError, match="limit"):
        run_import(LAWS[:1], limit=1)
    assert len(_events(run_import.canonical)) == 4


def test_a_law_that_failed_to_save_is_not_withdrawn(run_import) -> None:
    run_import()
    broken = _law("LAW-1-2001", "نص", effective_to=date(1999, 1, 1))
    with pytest.raises(RuntimeError, match="could not be saved"):
        run_import(_swap("LAW-1-2001", broken), accept_losses=True)
    assert _read(run_import.canonical, "LAW-1-2001") is not None


def test_postgres_with_a_log_is_refused(run_import, base: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline, "_uow_factory_for", lambda _db, _url: lambda: SqliteUnitOfWork(base))
    with pytest.raises(RuntimeError, match="already holds"):
        run_import((*LAWS, _law("LAW-9-2026", "نص جديد.")), postgres_url="postgresql://test")
    assert len(_events(base)) == 4
