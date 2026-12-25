"""A release that exists is never overwritten, and a recorded release ID is never used twice."""
from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from law_service.distribution import (
    SnapshotBuilder,
    SnapshotIntegrityError,
    generate_ed25519_keypair,
)
from law_service.infrastructure.persistence import SqliteUnitOfWork, init_sqlite_database

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.fixture
def source_db(tmp_path: Path) -> Path:
    db = tmp_path / "source.sqlite"
    init_sqlite_database(db).close()
    return db


def _files(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def test_existing_release_is_left_untouched(source_db: Path, tmp_path: Path) -> None:
    priv_pem, _ = generate_ed25519_keypair()
    builder = SnapshotBuilder(lambda: SqliteUnitOfWork(source_db))
    out = tmp_path / "release"
    builder.build(output_dir=out, release_id="rel-1", private_key_pem=priv_pem)
    before = _files(out)
    with pytest.raises(SnapshotIntegrityError, match="already holds a release"):
        builder.build(output_dir=out, release_id="rel-2", private_key_pem=priv_pem)
    assert _files(out) == before


def test_recorded_release_id_is_refused(source_db: Path, tmp_path: Path) -> None:
    priv_pem, pub_pem = generate_ed25519_keypair()
    builder = SnapshotBuilder(lambda: SqliteUnitOfWork(source_db))
    builder.build(
        output_dir=tmp_path / "first",
        release_id="rel-1",
        private_key_pem=priv_pem,
        record_release_in_source=True,
    )
    second = tmp_path / "second"
    for key in ({"private_key_pem": priv_pem}, {"public_key_pem": pub_pem}):
        with pytest.raises(SnapshotIntegrityError, match="already used"):
            builder.build(output_dir=second, release_id=" rel-1 ", **key)
    assert not second.exists()
    builder.build(output_dir=second, release_id="rel-2", private_key_pem=priv_pem)


def test_refused_build_keeps_the_generated_key(source_db: Path, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    main = importlib.import_module("build_law_snapshot").main
    keys = tmp_path / "keys"
    argv = ["--sqlite-db", str(source_db), "--output-dir", str(tmp_path / "release"),
            "--release-id", "rel-1", "--generate-keypair-dir", str(keys)]
    assert main(argv) == 0
    before = _files(keys)
    assert main(argv) == 1
    assert _files(keys) == before
