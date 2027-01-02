"""Regression tests for Civil Code alias matching, JARD approval safety, and legacy push guard."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from law_service.infrastructure.persistence import SqliteUnitOfWork, init_sqlite_database
from law_service.ingest import jard
from law_service.ingest.identity import filename_aliases

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_civil_code_alias_not_assigned_to_civil_aviation_decree() -> None:
    aviation_aliases = filename_aliases(
        Path("187_المرسوم رقم 187 لعام 2025 الطيران المدني.txt"),
        "المرسوم رقم 187 لعام 2025 بشأن الهيئة العامة للطيران المدني",
    )
    assert "القانون المدني" not in aviation_aliases

    civil_code_aliases = filename_aliases(
        Path("84_المرسوم التشريعي رقم 84 لعام 1949 القانون المدني.txt"),
        "المرسوم التشريعي رقم 84 لعام 1949 المتضمن القانون المدني",
    )
    assert "القانون المدني" in civil_code_aliases


def test_collect_jard_candidates_preserves_existing_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue_dir = tmp_path / "queue"
    queue_dir.mkdir()
    existing_file = queue_dir / "old-reviewed-decree.json"
    existing_payload = {
        "slug": "old-reviewed-decree",
        "review_status": "approved",
        "reviewed_by": "legal-team",
    }
    existing_file.write_text(json.dumps(existing_payload), encoding="utf-8")

    monkeypatch.setattr(jard, "list_decree_slugs_from_sitemap", lambda: [])
    jard.collect_jard_candidates(existing_ids=(), queue_dir=queue_dir)

    assert existing_file.is_file()
    assert json.loads(existing_file.read_text(encoding="utf-8")) == existing_payload


def test_approve_and_enact_requires_approved_status_and_reviewer(tmp_path: Path) -> None:
    db_path = tmp_path / "laws.sqlite"
    init_sqlite_database(db_path).close()

    queue_file = tmp_path / "candidate.json"
    base_payload = {
        "slug": "presidential-decree-99-2026",
        "law_id": "PRES-DEC-99-2026",
        "number": "99",
        "year": 2026,
        "title_ar": "المرسوم رقم 99 لعام 2026",
        "signing_date": "2026-06-01",
        "jard_url": "https://jard.gov.sy/decisions/presidential-decree-99-2026",
        "archived_text": (
            "رئيس الجمهورية\n"
            "يرسم ما يلي:\n"
            "المادة 1 - يعمل بهذا المرسوم.\n"
            "المادة 2 - ينشر في الجريدة الرسمية.\n"
        ),
        "review_status": "pending_review",
    }
    queue_file.write_text(json.dumps(base_payload, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(RuntimeError, match="review_status='pending_review'"):
        jard.approve_and_enact(queue_file=queue_file, sqlite_db=db_path, reviewer="lawyer-1")

    base_payload["review_status"] = "approved"
    queue_file.write_text(json.dumps(base_payload, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(RuntimeError, match="reviewer"):
        jard.approve_and_enact(queue_file=queue_file, sqlite_db=db_path, reviewer="")

    with SqliteUnitOfWork(db_path, read_only=True) as uow:
        assert uow.laws.get_by_id("PRES-DEC-99-2026") is None

    result = jard.approve_and_enact(queue_file=queue_file, sqlite_db=db_path, reviewer="lawyer-1")
    assert result["law_id"] == "PRES-DEC-99-2026"

    with SqliteUnitOfWork(db_path, read_only=True) as uow:
        enacted = uow.laws.get_by_id("PRES-DEC-99-2026")
        assert enacted is not None
        assert len(enacted.all_article_versions()) == 2

    updated = json.loads(queue_file.read_text(encoding="utf-8"))
    assert updated["review_status"] == "enacted"
    assert updated["reviewed_by"] == "lawyer-1"
    assert updated["reviewed_at"]


def test_legacy_push_script_refuses_without_override(capsys: pytest.CaptureFixture[str]) -> None:
    spec = importlib.util.spec_from_file_location(
        "push_sqlite_laws_to_http", REPO_ROOT / "scripts" / "push_sqlite_laws_to_http.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--base-url", "http://127.0.0.1:8015"]) == 2
    assert "REFUSED" in capsys.readouterr().err
