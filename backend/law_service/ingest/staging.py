"""Persistent non-destructive pre-Gazette staging queue (SQLite).

Replaces directory-wiping review queues so Tier 2/3 feeds (e.g. JARD, Jihat) can collect
candidates safely without ever losing pending human reviews or auto-committing to Module A.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

_STAGING_SCHEMA = """
CREATE TABLE IF NOT EXISTS staging_candidates (
    candidate_id        TEXT PRIMARY KEY,
    source_tier         INTEGER NOT NULL CHECK (source_tier IN (1, 2, 3)),
    source_name         TEXT NOT NULL,
    source_url          TEXT,
    source_sha256       TEXT,
    proposed_law_id     TEXT,
    title_ar            TEXT NOT NULL,
    instrument_lane     TEXT NOT NULL DEFAULT 'unclassified' CHECK (
        instrument_lane IN ('module_a', 'module_b', 'admin_notice', 'unclassified')
    ),
    status              TEXT NOT NULL DEFAULT 'pre_gazette_unverified' CHECK (
        status IN ('pre_gazette_unverified', 'pending_review', 'approved', 'rejected', 'duplicate_quarantined')
    ),
    payload_json        TEXT NOT NULL,
    collected_at        TEXT NOT NULL,
    reviewed_by         TEXT,
    reviewed_at         TEXT,
    review_note         TEXT
);
CREATE INDEX IF NOT EXISTS idx_staging_status ON staging_candidates(status);
"""


@dataclass(frozen=True)
class StagingCandidate:
    candidate_id: str
    source_tier: int
    source_name: str
    title_ar: str
    payload: Mapping[str, Any]
    source_url: Optional[str] = None
    source_sha256: Optional[str] = None
    proposed_law_id: Optional[str] = None
    instrument_lane: str = "unclassified"
    status: str = "pre_gazette_unverified"


class StagingQueue:
    """Append/upsert-only staging queue; re-fetching never deletes or resets reviewed items."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_STAGING_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def enqueue(self, item: StagingCandidate) -> bool:
        """Insert a candidate if absent. Returns True if newly added, False if already queued."""
        now = datetime.now(timezone.utc).isoformat()
        initial_status = "pending_review" if item.source_tier == 1 else item.status
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO staging_candidates (
                    candidate_id, source_tier, source_name, source_url, source_sha256,
                    proposed_law_id, title_ar, instrument_lane, status, payload_json, collected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.candidate_id,
                    int(item.source_tier),
                    item.source_name,
                    item.source_url,
                    item.source_sha256,
                    item.proposed_law_id,
                    item.title_ar,
                    item.instrument_lane,
                    initial_status,
                    json.dumps(dict(item.payload), ensure_ascii=False, sort_keys=True),
                    now,
                ),
            )
            conn.commit()
            return cur.rowcount == 1

    def list_by_status(self, status: Optional[str] = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM staging_candidates WHERE status = ? ORDER BY collected_at DESC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM staging_candidates ORDER BY collected_at DESC"
                ).fetchall()
        return [dict(r) for r in rows]

    def record_review(
        self,
        candidate_id: str,
        *,
        status: str,
        reviewer: str,
        note: str = "",
    ) -> None:
        if status not in ("approved", "rejected", "duplicate_quarantined", "pending_review"):
            raise ValueError(f"Invalid review status: {status!r}")
        if not reviewer or not reviewer.strip():
            raise ValueError("A non-empty reviewer identity is required")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE staging_candidates
                SET status = ?, reviewed_by = ?, reviewed_at = ?, review_note = ?
                WHERE candidate_id = ?
                """,
                (status, reviewer.strip(), now, note, candidate_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise KeyError(f"Staging candidate '{candidate_id}' not found")
