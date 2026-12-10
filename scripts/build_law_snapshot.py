#!/usr/bin/env python3
"""CLI tool to export and Ed25519-sign an air-gapped National Law Service snapshot bundle.

Examples:
  python scripts/build_law_snapshot.py \
      --sqlite-db data/national_law_service.sqlite \
      --output-dir dist/snapshot-2026-12 \
      --release-id rel-2026-12-10 \
      --private-key keys/authority_ed25519.pem
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from law_service.distribution import (  # noqa: E402
    SnapshotBuilder,
    generate_ed25519_keypair,
)
from law_service.domain import ClearanceLevel  # noqa: E402
from law_service.infrastructure.persistence import (  # noqa: E402
    PostgresUnitOfWork,
    SqliteUnitOfWork,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build and Ed25519-sign an offline National Law snapshot bundle."
    )
    src = parser.add_mutually_exclusive_group(required=False)
    src.add_argument("--sqlite-db", help="Source SQLite database path")
    src.add_argument("--postgres-url", help="Source PostgreSQL URL (or POSTGRES_URL env)")

    parser.add_argument("--output-dir", required=True, help="Target snapshot bundle directory")
    parser.add_argument("--release-id", required=True, help="Immutable release identifier")
    parser.add_argument("--private-key", help="Path to Ed25519 private key PEM")
    parser.add_argument(
        "--generate-keypair-dir",
        help="Optional directory to generate fresh authority_private.pem / authority_public.pem",
    )
    parser.add_argument(
        "--max-clearance",
        type=int,
        default=int(ClearanceLevel.GOV_INTERNAL),
        help="Maximum clearance level to include in snapshot (10=public, 20=semi_gov, 30=gov_internal)",
    )
    parser.add_argument(
        "--record-release",
        action="store_true",
        help="Record release metadata row into source DB snapshot_releases table",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    try:
        if args.generate_keypair_dir:
            key_dir = Path(args.generate_keypair_dir)
            key_dir.mkdir(parents=True, exist_ok=True)
            priv_pem, pub_pem = generate_ed25519_keypair()
            priv_path = key_dir / "authority_private.pem"
            pub_path = key_dir / "authority_public.pem"
            priv_path.write_bytes(priv_pem)
            pub_path.write_bytes(pub_pem)
        elif args.private_key:
            priv_pem = Path(args.private_key).read_bytes()
        else:
            print("Error: supply --private-key or --generate-keypair-dir", file=sys.stderr)
            return 2

        pg_url = args.postgres_url or os.getenv("POSTGRES_URL")
        if args.sqlite_db:
            sqlite_path = Path(args.sqlite_db)
            if not sqlite_path.is_file():
                print(f"Error: SQLite database not found at {sqlite_path}", file=sys.stderr)
                return 2
            uow_factory = lambda: SqliteUnitOfWork(
                sqlite_path, read_only=not args.record_release
            )
        elif pg_url:
            uow_factory = lambda: PostgresUnitOfWork(pg_url)
        else:
            print("Error: supply --sqlite-db or --postgres-url (or POSTGRES_URL)", file=sys.stderr)
            return 2

        builder = SnapshotBuilder(uow_factory)
        built = builder.build(
            output_dir=args.output_dir,
            release_id=args.release_id,
            private_key_pem=priv_pem,
            max_clearance=ClearanceLevel(args.max_clearance),
            record_release_in_source=bool(args.record_release),
        )

        summary = {
            "status": "ok",
            "release_id": built.manifest.release_id,
            "output_dir": str(built.output_dir),
            "signer_key_id": built.manifest.signer_key_id,
            "law_count": built.manifest.law_count,
            "article_version_count": built.manifest.article_version_count,
            "ledger_tip_seq": built.manifest.ledger_tip_seq,
            "ledger_tip_hash": built.manifest.ledger_tip_hash,
            "manifest_sha256": built.manifest_sha256,
        }
        print(json.dumps(summary, indent=2))
        return 0
    except Exception as exc:
        print(f"Snapshot build failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
