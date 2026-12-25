"""Password prompts and key file reading shared by the snapshot signing scripts."""
from __future__ import annotations

import getpass
import warnings
from pathlib import Path
from typing import Optional

from law_service.distribution import SnapshotIntegrityError, is_encrypted_private_key


def ask_password(prompt: str) -> bytes:
    """Ask for a password without showing it, and refuse if the terminal cannot hide it."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt).encode("utf-8")
        except (getpass.GetPassWarning, EOFError) as exc:
            raise SnapshotIntegrityError(
                "Cannot ask for the password safely; run this in a normal terminal window"
            ) from exc


def read_private_key(path: str | Path) -> tuple[bytes, Optional[bytes]]:
    """Read a private key PEM, and ask for its password if it has one."""
    pem = Path(path).read_bytes()
    return pem, ask_password("Key password: ") if is_encrypted_private_key(pem) else None
