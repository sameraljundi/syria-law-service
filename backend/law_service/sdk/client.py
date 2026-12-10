"""Unified Python plug-in client factory switching cleanly between Connected HTTP API and Offline Snapshot."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from law_service.domain import NationalLawPort
from law_service.sdk.http_adapter import HttpNationalLawAdapter


def create_law_client(
    *,
    mode: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    snapshot_dir: Optional[str | Path] = None,
    public_key_path: Optional[str | Path] = None,
) -> NationalLawPort:
    """Create a read-only `NationalLawPort` adapter based on deployment mode ('http' or 'snapshot')."""
    selected = (mode or os.getenv("LAW_SERVICE_MODE", "http")).strip().lower()
    if selected == "http":
        return HttpNationalLawAdapter(
            base_url=base_url or os.getenv("LAW_SERVICE_API_URL", "http://localhost:8015"),
            api_key=api_key or os.getenv("LAW_SERVICE_API_KEY"),
        )
    if selected == "snapshot":
        from law_service.distribution.snapshot_adapter import SnapshotNationalLawAdapter

        resolved_dir = Path(
            snapshot_dir or os.getenv("LAW_SERVICE_SNAPSHOT_DIR", "data/law_snapshot")
        )
        resolved_pub = (
            Path(public_key_path)
            if public_key_path
            else (
                Path(os.environ["LAW_SERVICE_PUBLIC_KEY_PATH"])
                if os.getenv("LAW_SERVICE_PUBLIC_KEY_PATH")
                else None
            )
        )
        return SnapshotNationalLawAdapter.load(
            resolved_dir,
            public_key_path=resolved_pub,
        )
    raise ValueError(f"Unsupported LAW_SERVICE_MODE: {selected!r}; expected 'http' or 'snapshot'")
