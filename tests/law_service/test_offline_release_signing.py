"""Password-protected signing keys, and signing a finished release separately from building it."""
from __future__ import annotations

import getpass
import importlib
import stat
from pathlib import Path

import pytest

from law_service.distribution import (
    LAWS_DB_FILENAME,
    MANIFEST_FILENAME,
    SIGNATURE_FILENAME,
    SnapshotBuilder,
    SnapshotIntegrityError,
    generate_ed25519_keypair,
    sign_snapshot_bundle,
    verify_snapshot_bundle,
)
from law_service.infrastructure.persistence import SqliteUnitOfWork, init_sqlite_database

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
PASSWORD = "correct horse battery"


@pytest.fixture
def scripts(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return lambda name: importlib.import_module(name)


@pytest.fixture
def type_passwords(monkeypatch):
    def _type(*answers: str) -> list[str]:
        remaining = list(answers)
        monkeypatch.setattr(getpass, "getpass", lambda prompt="": remaining.pop(0))
        return remaining

    return _type


@pytest.fixture
def source_db(tmp_path: Path) -> Path:
    db = tmp_path / "source.sqlite"
    init_sqlite_database(db).close()
    return db


def _build_unsigned(source_db: Path, out: Path, pub_pem: bytes) -> Path:
    built = SnapshotBuilder(lambda: SqliteUnitOfWork(source_db)).build(
        output_dir=out, release_id="rel-1", public_key_pem=pub_pem
    )
    assert built.signature_ed25519 is None
    return out


def test_create_build_sign_verify_with_scripts(
    scripts, type_passwords, source_db, tmp_path, capsys, monkeypatch
) -> None:
    drive = tmp_path / "drive"
    drive.mkdir()
    priv, pub = drive / "authority_private.pem", drive / "authority_public.pem"
    type_passwords(PASSWORD, PASSWORD)
    assert scripts("create_signing_key").main(["--output-dir", str(drive)]) == 0
    assert b"ENCRYPTED PRIVATE KEY" in priv.read_bytes()
    assert stat.S_IMODE(priv.stat().st_mode) == 0o600

    out = tmp_path / "release"
    build = ["--sqlite-db", str(source_db), "--output-dir", str(out), "--release-id", "rel-1"]
    assert scripts("build_law_snapshot").main([*build, "--public-key", str(pub)]) == 0
    with pytest.raises(SnapshotIntegrityError, match="Missing release_manifest.json.sig"):
        verify_snapshot_bundle(out, public_key_path=pub)

    sign = ["--snapshot-dir", str(out), "--private-key", str(priv), "--public-key", str(pub)]
    def press_control_c(prompt=""):
        raise KeyboardInterrupt

    monkeypatch.setattr(getpass, "getpass", press_control_c)
    assert scripts("sign_law_snapshot").main(sign) == 130
    assert "The release is not signed" in capsys.readouterr().err

    type_passwords("wrong password")
    assert scripts("sign_law_snapshot").main(sign) == 1
    assert not (out / SIGNATURE_FILENAME).exists()

    type_passwords(PASSWORD)
    assert scripts("sign_law_snapshot").main(sign) == 0
    assert verify_snapshot_bundle(out, public_key_path=pub).release_id == "rel-1"

    signature = (out / SIGNATURE_FILENAME).read_bytes()
    unused = type_passwords(PASSWORD)
    assert scripts("sign_law_snapshot").main(sign) == 1
    assert "already signed" in capsys.readouterr().err
    assert unused == [PASSWORD]
    assert (out / SIGNATURE_FILENAME).read_bytes() == signature


def test_build_script_accepts_password_protected_key(
    scripts, type_passwords, source_db, tmp_path
) -> None:
    priv_pem, pub_pem = generate_ed25519_keypair(PASSWORD.encode())
    key = tmp_path / "key.pem"
    key.write_bytes(priv_pem)
    out = tmp_path / "release"
    argv = ["--sqlite-db", str(source_db), "--output-dir", str(out), "--release-id", "rel-1"]
    type_passwords(PASSWORD)
    assert scripts("build_law_snapshot").main([*argv, "--private-key", str(key)]) == 0
    before = (out / MANIFEST_FILENAME).read_bytes()

    # A mistyped password must not destroy the release that is already there
    type_passwords("wrong password")
    assert scripts("build_law_snapshot").main([*argv, "--private-key", str(key)]) == 1
    assert (out / MANIFEST_FILENAME).read_bytes() == before
    verify_snapshot_bundle(out, public_key_pem=pub_pem)


def test_tampered_or_foreign_release_is_never_signed(source_db, tmp_path) -> None:
    priv_pem, pub_pem = generate_ed25519_keypair()
    other_priv, _ = generate_ed25519_keypair()

    foreign = _build_unsigned(source_db, tmp_path / "foreign", pub_pem)
    with pytest.raises(SnapshotIntegrityError, match="does not match trusted public key"):
        sign_snapshot_bundle(foreign, private_key_pem=other_priv)

    with pytest.raises(SnapshotIntegrityError, match="changed after it was shown"):
        sign_snapshot_bundle(foreign, private_key_pem=priv_pem, expected_manifest_bytes=b"{}")

    tampered = _build_unsigned(source_db, tmp_path / "tampered", pub_pem)
    raw = bytearray((tampered / LAWS_DB_FILENAME).read_bytes())
    raw[100] ^= 1
    (tampered / LAWS_DB_FILENAME).write_bytes(raw)
    with pytest.raises(SnapshotIntegrityError, match="SHA-256 mismatch"):
        sign_snapshot_bundle(tampered, private_key_pem=priv_pem)

    for bundle in (foreign, tampered):
        assert not (bundle / SIGNATURE_FILENAME).exists()


def test_create_key_refuses_bad_input_and_never_overwrites(
    scripts, type_passwords, tmp_path
) -> None:
    create = scripts("create_signing_key").main
    assert create(["--output-dir", str(tmp_path / "missing")]) == 2
    type_passwords("short")
    assert create(["--output-dir", str(tmp_path)]) == 2
    type_passwords(PASSWORD, PASSWORD + "x")
    assert create(["--output-dir", str(tmp_path)]) == 2
    assert list(tmp_path.iterdir()) == []

    (tmp_path / "authority_private.pem").write_text("existing")
    assert create(["--output-dir", str(tmp_path)]) == 2
    assert (tmp_path / "authority_private.pem").read_text() == "existing"


def test_build_needs_exactly_one_key(source_db, tmp_path) -> None:
    priv_pem, pub_pem = generate_ed25519_keypair()
    builder = SnapshotBuilder(lambda: SqliteUnitOfWork(source_db))
    for keys in ({}, {"private_key_pem": priv_pem, "public_key_pem": pub_pem}):
        with pytest.raises(ValueError, match="exactly one"):
            builder.build(output_dir=tmp_path / "out", release_id="rel-1", **keys)
