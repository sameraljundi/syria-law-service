#!/usr/bin/env python3
"""Create a password-protected Ed25519 signing key for National Law releases.

Writes authority_private.pem and authority_public.pem, and never overwrites a file.

Example:
  python scripts/create_signing_key.py --output-dir /Volumes/LAW-KEY-1
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from _signing_key_io import ask_password  # noqa: E402
from law_service.distribution import (  # noqa: E402
    compute_signer_key_id,
    generate_ed25519_keypair,
)

# PKCS#8 encryption slows password guessing only a little, so the length has to protect the key
MIN_PASSWORD_LENGTH = 16


def _write_new_file(path: Path, data: bytes, mode: int) -> None:
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create a password-protected Ed25519 signing key."
    )
    parser.add_argument("--output-dir", required=True, help="Existing folder, such as a USB drive")
    args = parser.parse_args(argv)

    out_dir = Path(args.output_dir)
    priv_path = out_dir / "authority_private.pem"
    pub_path = out_dir / "authority_public.pem"
    try:
        # Not created here: a missing folder usually means the drive is not plugged in
        if not out_dir.is_dir():
            print(f"Error: folder not found: {out_dir}", file=sys.stderr)
            return 2
        for path in (priv_path, pub_path):
            if path.exists():
                print(f"Error: {path} already exists; nothing was changed", file=sys.stderr)
                return 2

        password = ask_password("New key password: ")
        if len(password.decode("utf-8")) < MIN_PASSWORD_LENGTH:
            print(
                f"Error: use at least {MIN_PASSWORD_LENGTH} characters; no key was created",
                file=sys.stderr,
            )
            return 2
        if ask_password("Repeat the password: ") != password:
            print("Error: the passwords differ; no key was created", file=sys.stderr)
            return 2

        priv_pem, pub_pem = generate_ed25519_keypair(password)
        _write_new_file(priv_path, priv_pem, 0o600)
        _write_new_file(pub_path, pub_pem, 0o644)
    except Exception as exc:
        print(f"Key creation failed: {exc}", file=sys.stderr)
        return 1

    print(f"Private key: {priv_path}")
    print(f"Public key:  {pub_path}")
    print(f"Key ID:      {compute_signer_key_id(pub_pem)}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        raise SystemExit(130)
