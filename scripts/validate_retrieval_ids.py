#!/usr/bin/env python3
"""Smoke-test expect_retrieval_id cases against orchestrator /query."""
from __future__ import annotations

import json
import os
import sys
import urllib.request

ORCHESTRATOR = os.getenv("ORCHESTRATOR_URL", "http://localhost:8010").rstrip("/")

CASES = [
    ("tax_evasion_25", "ما عقوبة التهرب الضريبي بموجب القانون 25؟", "SYR_LAW_25"),
    ("investment_18", "What guarantees does Investment Law 18/2021 provide?", "SYR_LAW_18"),
]


def _query(q: str) -> dict:
    payload = json.dumps({"query": q, "session_id": "validate-retrieval"}).encode()
    req = urllib.request.Request(
        f"{ORCHESTRATOR}/query",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.loads(resp.read().decode())


def _doc_ids(data: dict) -> list[str]:
    ids: list[str] = []
    for step in data.get("intermediate") or []:
        tr = (step or {}).get("tool_result") or {}
        for hit in tr.get("hits") or []:
            pl = (hit or {}).get("payload") or {}
            did = pl.get("document_id") or pl.get("doc_id")
            if did:
                ids.append(str(did))
    return ids


def main() -> int:
    failed = 0
    for name, query, expect_prefix in CASES:
        try:
            data = _query(query)
            ids = _doc_ids(data)
            ok = any(expect_prefix in i for i in ids)
            print(f"[{'PASS' if ok else 'FAIL'}] {name} → {ids[:3]} (want *{expect_prefix}*)")
            failed += int(not ok)
        except Exception as e:
            print(f"[FAIL] {name}: {e}")
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
