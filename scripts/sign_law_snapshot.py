#!/usr/bin/env python3
"""Check and sign a finished National Law snapshot bundle.

The bundle must have been built for this key with `build_law_snapshot.py --public-key`. Every file is
checked and the release is shown before the key's password is asked for. Nothing is written if a check fails.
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

from _signing_key_io import read_private_key  # noqa: E402
from law_service.distribution import (  # noqa: E402
    SIGNATURE_FILENAME,
    SnapshotIntegrityError,
    sign_snapshot_bundle,
    verify_snapshot_bundle,
    verify_unsigned_snapshot_bundle,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check and sign a finished National Law snapshot bundle."
    )
    parser.add_argument("--snapshot-dir", required=True, help="Path to the unsigned bundle")
    parser.add_argument("--private-key", required=True, help="Path to Ed25519 private key PEM")
    parser.add_argument("--public-key", required=True, help="Path to the matching public key PEM")
    args = parser.parse_args(argv)

    try:
        pub_pem = Path(args.public_key).read_bytes()
        manifest, manifest_bytes = verify_unsigned_snapshot_bundle(
            args.snapshot_dir, public_key_pem=pub_pem
        )
        shown = {
            "release_id": manifest.release_id,
            "generated_at": manifest.generated_at,
            "signer_key_id": manifest.signer_key_id,
            "law_count": manifest.law_count,
            "article_version_count": manifest.article_version_count,
            "manifest_sha256": manifest.manifest_sha256(),
        }
        print("Files checked. You are about to sign this release:")
        print(json.dumps(shown, indent=2), flush=True)

        priv_pem, password = read_private_key(args.private_key)
        sign_snapshot_bundle(
            args.snapshot_dir,
            private_key_pem=priv_pem,
            private_key_password=password,
            expected_manifest_bytes=manifest_bytes,
        )
        verify_snapshot_bundle(args.snapshot_dir, public_key_pem=pub_pem)
    except KeyboardInterrupt:
        signed = (Path(args.snapshot_dir) / SIGNATURE_FILENAME).exists()
        print(f"\nStopped. The release is {'already' if signed else 'not'} signed.", file=sys.stderr)
        return 130
    except SnapshotIntegrityError as exc:
        print(f"NOT SIGNED: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"SIGNING ERROR: {exc}", file=sys.stderr)
        return 2

    print("Signed, and the signature is valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
