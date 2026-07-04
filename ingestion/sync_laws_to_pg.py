#!/usr/bin/env python3
"""
Sync legislation_master.json → Postgres laws table.

Usage:
  python ingestion/sync_laws_to_pg.py
  python ingestion/sync_laws_to_pg.py --incremental
  python ingestion/sync_laws_to_pg.py --manifest data/legislation_master.json --dry-run
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import psycopg2
import psycopg2.extras

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(_ROOT / "backend"))

from tools.schema_config import (  # noqa: E402
    pg_amendment_sources,
    pg_laws_columns,
    pg_status_map,
    schema_version,
)

DEFAULT_MANIFEST = os.getenv("LEGISLATION_MANIFEST", "data/legislation_master.json")
POSTGRES_URL = os.getenv(
    "POSTGRES_URL",
    "postgresql://postgres:securepassword123@postgres:5432/sovereign_legal_db",
)
STATE_FILE = Path(os.getenv("PG_SYNC_STATE", "data/.pg_sync_state.json"))


def _law_id(doc: Dict[str, Any]) -> str:
    cid = doc.get("canonical_id") or ""
    if cid:
        return cid
    num = doc.get("law_number", "")
    year = doc.get("year", "")
    return f"LAW-{num}-{year}"


def _law_number(doc: Dict[str, Any]) -> str:
    kind = doc.get("instrument_type") or "Law"
    num = doc.get("law_number", "")
    year = doc.get("year", "")
    return f"{kind} {num}/{year}".strip()


def _scope_list(doc: Dict[str, Any]) -> List[str]:
    domain = doc.get("domain")
    if isinstance(domain, str) and domain:
        return [domain]
    scope = doc.get("scope")
    if isinstance(scope, str) and scope:
        return [scope.lower()]
    if isinstance(scope, list):
        return [str(s).lower() for s in scope if s]
    return ["general"]


def _issuer_type(doc: Dict[str, Any]) -> str:
    it = (doc.get("instrument_type") or "").lower()
    if "decree" in it:
        return "decree"
    if "regulation" in it or "ordinance" in it:
        return "regulation"
    if "decision" in it:
        return "ministerial_order"
    return "legislative"


def _parse_date(val: Any) -> Optional[str]:
    if not val:
        return None
    s = str(val).strip()[:10]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return s
    return None


def _doc_hash(doc: Dict[str, Any]) -> str:
    payload = {
        "canonical_id": doc.get("canonical_id"),
        "title_ar": doc.get("title_ar"),
        "title_en": doc.get("title_en"),
        "year": doc.get("year"),
        "status": doc.get("status"),
        "domain": doc.get("domain"),
        "summary_en": (doc.get("summary_en") or "")[:500],
        "amended_by": doc.get("amended_by"),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def load_manifest(path: str) -> List[Dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data.get("documents") or []


def load_state() -> Dict[str, str]:
    if STATE_FILE.exists():
        raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "documents" in raw:
            docs = raw.get("documents")
            return docs if isinstance(docs, dict) else {}
        return raw if isinstance(raw, dict) else {}
    return {}


def save_state(state: Dict[str, str]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": schema_version(),
        "embedding_model": os.getenv("EMBEDDING_MODEL", "bge-m3"),
        "documents": state,
    }
    STATE_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def ensure_schema(conn) -> None:
    mig = _ROOT / "migrations" / "005_laws_catalog_extend.sql"
    if mig.is_file():
        with conn.cursor() as cur:
            cur.execute(mig.read_text(encoding="utf-8"))


def _manifest_value(doc: Dict[str, Any], manifest_key: str) -> Any:
    return doc.get(manifest_key)


def _pg_column_value(doc: Dict[str, Any], pg_col: str, manifest_key: str) -> Any:
    """Map manifest field to Postgres column value (schema-driven)."""
    if pg_col == "id":
        return _law_id(doc)
    if pg_col == "law_number":
        return _law_number(doc)
    if pg_col == "scope":
        return _scope_list(doc)
    if pg_col == "issuer_type":
        return _issuer_type(doc)
    if pg_col == "status":
        status_raw = str(doc.get(manifest_key or "status", "unknown")).lower()
        return pg_status_map().get(status_raw, "unknown")
    if pg_col == "keywords":
        keywords = doc.get(manifest_key or "keywords")
        return json.dumps(keywords) if keywords else None
    if pg_col in ("entry_into_force_date", "end_of_application_date"):
        return _parse_date(doc.get(manifest_key))
    if pg_col == "summary_en":
        val = doc.get(manifest_key) or doc.get("description_en") or ""
        return val[:4000] if val else None
    if pg_col == "year":
        return int(doc.get(manifest_key or "year") or 1920)
    if pg_col == "title_ar":
        return doc.get(manifest_key) or _law_id(doc)
    return doc.get(manifest_key)


def upsert_law(cur, doc: Dict[str, Any]) -> str:
    law_id = _law_id(doc)
    col_map = pg_laws_columns()
    # Ordered PG columns for upsert (dedupe by PG column name)
    pg_cols: List[str] = []
    manifest_keys: List[str] = []
    seen: Set[str] = set()
    for pg_col, manifest_key in col_map.items():
        if pg_col in seen:
            continue
        seen.add(pg_col)
        pg_cols.append(pg_col)
        manifest_keys.append(manifest_key)

    values = [_pg_column_value(doc, pg_col, mkey) for pg_col, mkey in zip(pg_cols, manifest_keys)]
    col_list = ", ".join(pg_cols)
    placeholders = ", ".join(
        "%s::law_status_enum" if c == "status"
        else "%s::issuer_type_enum" if c == "issuer_type"
        else "%s::jsonb" if c == "keywords"
        else "%s"
        for c in pg_cols
    )
    update_set = ", ".join(
        f"{c} = EXCLUDED.{c}" for c in pg_cols if c != "id"
    )
    cur.execute(
        f"""
        INSERT INTO laws ({col_list})
        VALUES ({placeholders})
        ON CONFLICT (id) DO UPDATE SET
            {update_set},
            updated_at = now();
        """,
        tuple(values),
    )
    return law_id


def _normalize_amendment_ref(ref: Any) -> Optional[str]:
    if isinstance(ref, str) and ref.strip():
        return ref.strip()
    if isinstance(ref, dict):
        return ref.get("canonical_id") or ref.get("document_id") or ref.get("id")
    return None


def sync_amendments(cur, doc: Dict[str, Any], parent_id: str) -> int:
    count = 0
    for source_field in pg_amendment_sources():
        raw = doc.get(source_field)
        refs: List[Any]
        if raw is None:
            continue
        refs = raw if isinstance(raw, list) else [raw]
        for ref in refs:
            child = _normalize_amendment_ref(ref)
            if not child or child == parent_id:
                continue
            try:
                cur.execute("SAVEPOINT amend_row")
                cur.execute(
                    """
                    INSERT INTO law_amendments (parent_law_id, amending_law_id, note_en)
                    VALUES (%s, %s, %s)
                    ON CONFLICT DO NOTHING
                    """,
                    (parent_id, child, f"from manifest field {source_field}"),
                )
                cur.execute("RELEASE SAVEPOINT amend_row")
                count += 1
            except Exception as e:
                cur.execute("ROLLBACK TO SAVEPOINT amend_row")
                print(f"WARN amendment {parent_id}->{child}: {e}")
    return count


def sync_manifest(
    manifest_path: str,
    *,
    incremental: bool = False,
    dry_run: bool = False,
    limit: Optional[int] = None,
) -> Dict[str, int]:
    docs = load_manifest(manifest_path)
    if limit:
        docs = docs[:limit]

    state = load_state() if incremental else {}
    stats = {"total": len(docs), "upserted": 0, "skipped": 0, "errors": 0, "amendments": 0}

    conn = psycopg2.connect(POSTGRES_URL)
    try:
        ensure_schema(conn)
        with conn.cursor() as cur:
            for doc in docs:
                lid = _law_id(doc)
                h = _doc_hash(doc)
                if incremental and state.get(lid) == h:
                    stats["skipped"] += 1
                    continue
                try:
                    if not dry_run:
                        upsert_law(cur, doc)
                        stats["amendments"] += sync_amendments(cur, doc, lid)
                        conn.commit()
                        state[lid] = h
                        save_state(state)
                    stats["upserted"] += 1
                except Exception as e:
                    conn.rollback()
                    stats["errors"] += 1
                    print(f"ERROR {lid}: {e}")
        if not dry_run and incremental:
            save_state(state)
    finally:
        conn.close()

    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync legislation_master.json to Postgres laws")
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST)
    parser.add_argument("--incremental", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    stats = sync_manifest(
        args.manifest,
        incremental=args.incremental,
        dry_run=args.dry_run,
        limit=args.limit,
    )
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
