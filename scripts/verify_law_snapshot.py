#!/usr/bin/env python3
"""CLI tool to cryptographically verify an air-gapped National Law snapshot bundle.

Exits 0 iff Ed25519 signature, file SHA-256 digests, and WORM audit chain all pass;
exits non-zero immediately on any tampering or corruption.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from law_service.distribution import (  # noqa: E402
    SnapshotIntegrityError,
    verify_snapshot_bundle,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verify Ed25519 signature, SHA-256 digests, and WORM chain of a National Law snapshot."
    )
    parser.add_argument("--snapshot-dir", required=True, help="Path to unpacked snapshot directory")
    parser.add_argument("--public-key", required=True, help="Path to trusted Ed25519 public key PEM")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        manifest = verify_snapshot_bundle(
            args.snapshot_dir,
            public_key_path=args.public_key,
        )
        print(
            json.dumps(
                {
                    "verified": True,
                    "release_id": manifest.release_id,
                    "signer_key_id": manifest.signer_key_id,
                    "law_count": manifest.law_count,
                    "article_version_count": manifest.article_version_count,
                    "ledger_tip_seq": manifest.ledger_tip_seq,
                    "ledger_tip_hash": manifest.ledger_tip_hash,
                },
                indent=2,
            )
        )
        return 0
    except SnapshotIntegrityError as exc:
        print(f"SNAPSHOT VERIFICATION FAILED: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"SNAPSHOT VERIFICATION ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
