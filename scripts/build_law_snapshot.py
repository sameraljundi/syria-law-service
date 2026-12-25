#!/usr/bin/env python3
"""CLI tool to export an air-gapped National Law Service snapshot bundle, signed or ready to sign.

Examples:
  python scripts/build_law_snapshot.py \
      --sqlite-db data/national_law_service.sqlite \
      --output-dir dist/snapshot-2026-12 \
      --release-id rel-2026-12-10 \
      --private-key keys/authority_ed25519.pem

With --public-key instead of --private-key, the bundle is left unsigned for the holder of that
key, who signs it with scripts/sign_law_snapshot.py.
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

from _signing_key_io import read_private_key  # noqa: E402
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
        description="Build an offline National Law snapshot bundle, signed or ready to sign."
    )
    src = parser.add_mutually_exclusive_group(required=False)
    src.add_argument("--sqlite-db", help="Source SQLite database path")
    src.add_argument("--postgres-url", help="Source PostgreSQL URL (or POSTGRES_URL env)")

    parser.add_argument("--output-dir", required=True, help="Target snapshot bundle directory; refused if it already holds a release")
    parser.add_argument("--release-id", required=True, help="Immutable release identifier; refused if already recorded in the source")
    key = parser.add_mutually_exclusive_group(required=False)
    key.add_argument(
        "--private-key",
        help="Path to Ed25519 private key PEM (asks for its password if it has one)",
    )
    key.add_argument(
        "--public-key",
        help="Leave the bundle unsigned, for the holder of this Ed25519 public key PEM to sign",
    )
    key.add_argument(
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

    if args.public_key and args.record_release:
        print("Error: an unsigned release cannot be recorded (--record-release)", file=sys.stderr)
        return 2

    try:
        priv_pem = pub_pem = password = None
        if args.generate_keypair_dir:
            priv_pem, new_pub_pem = generate_ed25519_keypair()
        elif args.private_key:
            priv_pem, password = read_private_key(args.private_key)
        elif args.public_key:
            pub_pem = Path(args.public_key).read_bytes()
        else:
            print("Error: supply --private-key, --public-key or --generate-keypair-dir", file=sys.stderr)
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
            private_key_password=password,
            public_key_pem=pub_pem,
            max_clearance=ClearanceLevel(args.max_clearance),
            record_release_in_source=bool(args.record_release),
        )

        # Written only now, so a refused build cannot replace the key of an existing release
        if args.generate_keypair_dir:
            key_dir = Path(args.generate_keypair_dir)
            key_dir.mkdir(parents=True, exist_ok=True)
            (key_dir / "authority_private.pem").write_bytes(priv_pem)
            (key_dir / "authority_public.pem").write_bytes(new_pub_pem)

        summary = {
            "status": "ok",
            "signed": built.signature_ed25519 is not None,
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
