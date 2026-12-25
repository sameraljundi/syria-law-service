#!/usr/bin/env python3
"""Build a 20-law signed sample snapshot for format tests.

The sample uses a throwaway Ed25519 key. Only the public key is written next
to the bundle. Law IDs stay unchanged.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from law_service.application import DraftArticleInput, EnactLawCommand, LawCommandService  # noqa: E402
from law_service.domain.models import Law  # noqa: E402
from law_service.distribution import SnapshotBuilder, generate_ed25519_keypair  # noqa: E402
from law_service.domain import (  # noqa: E402
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    LawRelation,
    LawStatus,
)
from law_service.infrastructure.persistence import SqliteUnitOfWork, init_sqlite_database  # noqa: E402

REQUIRED_IDS = (
    "LEG-DECREE-107-2011",
    "LAW-11-2015",
    "LAW-12-2015",
    "LAW-30-2014",
    "LEG-DECREE-84-1949",
    "LAW-1-2016",
    "LEG-DECREE-84-1953",
    "LAW-31-2006",
    "LEG-DECREE-28-2013",
    "LAW-32-2017",
    "LAW-3-2001",
    "LAW-91-1959",
)
MARKER_QUERIES = (
    ("start_date:in_force", "SELECT id FROM laws WHERE instr(keywords_json, 'start_date:in_force') > 0 ORDER BY id LIMIT 1"),
    ("source_status:not_in_force", "SELECT id FROM laws WHERE instr(keywords_json, 'source_status:not_in_force') > 0 ORDER BY id LIMIT 1"),
    ("missing_body", "SELECT id FROM laws WHERE instr(keywords_json, 'missing_body') > 0 AND instr(keywords_json, 'scan_url:') > 0 ORDER BY id LIMIT 1"),
    ("unsplit", "SELECT id FROM laws WHERE instr(keywords_json, '\"unsplit\"') > 0 ORDER BY id LIMIT 1"),
)
_CENTRAL = ConsumerPrincipal(
    consumer_id="sample-builder",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
    can_view_drafts=True,
)


def _latest_articles(law: Law) -> tuple[DraftArticleInput, ...]:
    latest = {}
    for version in law.all_article_versions():
        current = latest.get(version.article_number)
        if current is None or version.version >= current.version:
            latest[version.article_number] = version
    return tuple(
        DraftArticleInput(
            article_number=number,
            text_ar=latest[number].text_ar,
            amendment_note=latest[number].amendment_note,
        )
        for number in latest
    )


def _pick_sample_ids(sqlite_db: Path) -> list[str]:
    conn = sqlite3.connect(str(sqlite_db))
    conn.row_factory = sqlite3.Row
    try:
        chosen: list[str] = []
        for law_id in REQUIRED_IDS:
            row = conn.execute("SELECT id FROM laws WHERE id = ?", (law_id,)).fetchone()
            if row is None:
                raise RuntimeError(f"Required sample law is missing: {law_id}")
            chosen.append(law_id)

        for marker, query in MARKER_QUERIES:
            row = conn.execute(query).fetchone()
            if row is None:
                raise RuntimeError(f"No sample law is available for marker {marker}")
            if row["id"] not in chosen:
                chosen.append(row["id"])

        related = conn.execute(
            """
            SELECT source_law_id, target_law_id
            FROM law_relations
            WHERE source_law_id IN ({ids}) OR target_law_id IN ({ids})
            """.format(ids=",".join("?" * len(chosen))),
            [*chosen, *chosen],
        ).fetchall()
        for row in related:
            for law_id in (row["source_law_id"], row["target_law_id"]):
                if law_id not in chosen:
                    chosen.append(law_id)
                if len(chosen) >= 20:
                    return chosen[:20]

        fillers = conn.execute(
            """
            SELECT l.id
            FROM laws l
            JOIN law_article_versions v ON v.law_id = l.id
            WHERE l.status = 'active'
            GROUP BY l.id
            ORDER BY SUM(LENGTH(v.text_ar)) DESC, l.id
            """
        ).fetchall()
        for row in fillers:
            if row["id"] not in chosen:
                chosen.append(row["id"])
            if len(chosen) >= 20:
                break
        if len(chosen) < 20:
            raise RuntimeError(f"Only {len(chosen)} laws available for the sample")
        return chosen[:20]
    finally:
        conn.close()


def _copy_sample_db(source_db: Path, dest_db: Path, law_ids: list[str]) -> None:
    if dest_db.exists():
        dest_db.unlink()
    init_sqlite_database(dest_db).close()
    cmd = LawCommandService(lambda: SqliteUnitOfWork(dest_db))
    now = datetime.now(timezone.utc)
    with SqliteUnitOfWork(source_db, read_only=True) as src:
        laws = []
        for law_id in law_ids:
            law = src.laws.get_by_id(law_id)
            if law is None:
                raise RuntimeError(f"Sample law disappeared: {law_id}")
            laws.append(law)
        relations = [
            rel
            for rel in src.relations.load_graph().all_relations()
            if rel.source_law_id in law_ids and rel.target_law_id in law_ids
        ]

    for law in laws:
        cmd.enact_law(
            EnactLawCommand(
                law_id=law.id.value,
                law_number=law.law_number,
                title_ar=law.title_ar,
                year=law.year,
                instrument_type=law.instrument_type,
                issuing_authority=law.issuing_authority,
                effective_from=law.effective_range.effective_from,
                effective_to=law.effective_range.effective_to,
                initial_status=LawStatus.ACTIVE,
                articles=_latest_articles(law),
                domains=law.domains,
                keywords=law.keywords,
                aliases=law.aliases,
                reason="Format-test sample re-enactment",
                occurred_at=now,
            ),
            _CENTRAL,
        )

    with SqliteUnitOfWork(dest_db) as dst:
        for rel in relations:
            dst.relations.add_relation(
                LawRelation(
                    source_law_id=rel.source_law_id,
                    target_law_id=rel.target_law_id,
                    relation_type=rel.relation_type,
                    effective_date=rel.effective_date,
                    target_articles=rel.target_articles,
                    note=rel.note,
                )
            )
        dst.commit()


def _write_format_notes(
    output_dir: Path,
    *,
    release_id: str,
    law_ids: list[str],
    public_key_name: str,
    source_sha256: str,
) -> None:
    notes = f"""# Sample law snapshot format notes

This bundle is a 20-law sample for tests. It is not a full release of the national corpus.

Taken from the national database with SHA-256 `{source_sha256}`.

## Files

- `release_manifest.json` — canonical JSON manifest, schema `1.0`
- `release_manifest.json.sig` — Ed25519 signature of the manifest bytes, base64
- `laws.sqlite` — published laws, articles, relations, aliases, and the sample ledger
- `embeddings.npz` — aligned article embedding matrix
- `{public_key_name}` — throwaway public key for this sample
- `FORMAT_NOTES.md` — this note

The private key is not included.

## Release

- `release_id`: `{release_id}`
- Law IDs are unchanged from the national corpus
- Verify with `scripts/verify_law_snapshot.py --snapshot-dir <this dir> --public-key {public_key_name}`

## Sample contents

Required coverage:

- `LEG-DECREE-107-2011` with its articles, including 62, 89, 90, and 133
- `LAW-11-2015`, which amends Decree 107
- `LAW-12-2015` and `LAW-30-2014`, a repeal pair whose link is unconfirmed
- `LAW-1-2016` and `LEG-DECREE-84-1953`, a later unconfirmed repeal pair
- one unsplit law stored as article `unsplit`
- `LEG-DECREE-84-1949`, a very long instrument
- one law marked `start_date:in_force`
- one law marked `source_status:not_in_force`
- one law marked `missing_body`
- `LEG-DECREE-28-2013`, whose end date was moved by four later laws, and `LAW-32-2017`, the last of them
- `LAW-3-2001`, which amends `LAW-91-1959` and stores the quoted articles 11 and 12 of that law as its own articles

Laws in this sample:

{chr(10).join(f"- `{law_id}`" for law_id in law_ids)}

## Start and end dates

The end date is the first day the law no longer applies, not its last day. A law applies on day `d` when start <= d < end. No end date means no end is known. `extended_by:<law id>` in the keywords names each later law that moved the end.

## Status and links

Every ingested law is `active`. Amendment, repeal, and replacement links are recorded with `unconfirmed` in the relation note. An unconfirmed link does not change a target law's status. After the corpus status reset, this sample therefore has no `cancelled` or `replaced` law; the repeal pair is included so the unconfirmed link format can still be tested.

## Source hashes

Each law's keywords include `source_file:` and `source_sha256:` for the ingested source file.

## Markers

- `start_date:in_force` — the stored date is the in-force day taken from the law text
- `source_status:not_in_force` — the parliament page says `غير نافذ`; the law stays active until a person confirms
- `missing_body` — the source has no real law text; `scan_url:` stores the scan address when the PDF contains one
- `unsplit` — the law is stored as article `unsplit`

Decree 107 articles 89 and 90 keep the alternate houmsilaw source on those articles.
"""
    (output_dir / "FORMAT_NOTES.md").write_text(notes, encoding="utf-8")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a 20-law signed sample snapshot.")
    parser.add_argument("--sqlite-db", default="data/national_law_service.sqlite")
    parser.add_argument("--output-dir", default="dist/sample-law-release")
    parser.add_argument("--release-id", default="sample-rel-2026-12-24-import5")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if "sample" not in args.release_id:
        print("Error: sample release id must contain 'sample'", file=sys.stderr)
        return 2
    source_db = Path(args.sqlite_db)
    output_dir = Path(args.output_dir)
    if not source_db.is_file():
        print(f"Error: SQLite database not found at {source_db}", file=sys.stderr)
        return 2

    law_ids = _pick_sample_ids(source_db)
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nls-sample-") as tmp:
        tmp_path = Path(tmp)
        sample_db = tmp_path / "sample_source.sqlite"
        _copy_sample_db(source_db, sample_db, law_ids)
        priv_pem, pub_pem = generate_ed25519_keypair()
        builder = SnapshotBuilder(lambda: SqliteUnitOfWork(sample_db, read_only=True))
        built = builder.build(
            output_dir=output_dir,
            release_id=args.release_id,
            private_key_pem=priv_pem,
        )
        pub_path = output_dir / "authority_public.pem"
        pub_path.write_bytes(pub_pem)
        _write_format_notes(
            output_dir,
            release_id=args.release_id,
            law_ids=law_ids,
            public_key_name=pub_path.name,
            source_sha256=hashlib.sha256(source_db.read_bytes()).hexdigest(),
        )
        summary = {
            "status": "ok",
            "release_id": built.manifest.release_id,
            "output_dir": str(output_dir),
            "law_ids": law_ids,
            "law_count": built.manifest.law_count,
            "article_version_count": built.manifest.article_version_count,
            "signer_key_id": built.manifest.signer_key_id,
            "public_key": str(pub_path),
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    # Temporary directory, including the throwaway private key, is removed here.
    leftover_priv = list(output_dir.glob("*private*"))
    if leftover_priv:
        for path in leftover_priv:
            path.unlink()
        raise RuntimeError("Private key material was written into the sample directory")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
