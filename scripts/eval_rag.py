#!/usr/bin/env python3
"""
Golden-set RAG evaluation for Syrian legal corpus.

Usage (inside backend container):
  python /app/scripts/eval_rag.py
  python /app/scripts/eval_rag.py --live   # also call LLM (slow)

Optional Ragas metrics (pip install ragas datasets):
  python /app/scripts/eval_rag.py --ragas
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

# Allow running from repo root or container (/app)
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BACKEND = os.path.join(ROOT, "backend")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

GOLDEN = [
    {
        "query": "Foreign Ownership",
        "lang": "en",
        "expect_doc": "SYR_LAW_11_2011_FOREIGN_OWNERSHIP",
        "forbid_docs": ["SYR_LAW_18_2021"],
    },
    {
        "query": "Foreign Ownership Law",
        "lang": "en",
        "expect_doc": "SYR_LAW_11_2011_FOREIGN_OWNERSHIP",
        "forbid_docs": ["SYR_LAW_18_2021"],
    },
    {
        "query": "الملكية الأجنبية",
        "lang": "ar",
        "expect_doc": "SYR_LAW_11_2011_FOREIGN_OWNERSHIP",
        "forbid_docs": [],
    },
    {
        "query": "قانون تملك غير السوريين للعقارات",
        "lang": "ar",
        "expect_doc": "SYR_LAW_11_2011_FOREIGN_OWNERSHIP",
        "forbid_docs": [],
    },
    {
        "query": "Investment Law 18/2021 foreign investor land",
        "lang": "en",
        "expect_doc": "SYR_LAW_18_2021",
        "forbid_docs": [],
    },
    {
        "query": "Civil Code contracts",
        "lang": "en",
        "expect_doc": "SYR_LAW_84_1949_CIVIL",
        "forbid_docs": [],
    },
]


def _retrieve_top_doc(query: str, lang: str) -> tuple[str | None, list]:
    from app.agents.nodes.legal_research import _detect_domain, _retrieve
    from app.memory.embeddings import get_embedder
    from app.rag.query_rewrite import rewrite_query

    rewritten = rewrite_query(query, lang)
    domain = _detect_domain(rewritten.search_query)
    vec = get_embedder().encode(rewritten.search_query).tolist()
    hits = _retrieve(rewritten.search_query, vec, domain, rewritten.law_hint)
    if not hits:
        return None, []
    doc_id = hits[0].get("payload", {}).get("document_id")
    return doc_id, hits


def _live_answer(query: str, lang: str) -> str:
    payload = json.dumps({"text": query, "thread_id": "eval"}).encode()
    req = urllib.request.Request(
        "http://localhost:8000/api/query",
        data=payload,
        headers={"Content-Type": "application/json", "Accept-Language": lang},
    )
    content = ""
    with urllib.request.urlopen(req, timeout=180) as resp:
        for line in resp.read().decode().splitlines():
            if line.startswith("data: "):
                evt = json.loads(line[6:])
                if evt.get("node") == "legal_research" and evt.get("content"):
                    content = evt["content"]
    return content


def run_retrieval_eval() -> tuple[int, int]:
    passed = failed = 0
    for case in GOLDEN:
        doc_id, hits = _retrieve_top_doc(case["query"], case["lang"])
        ok = doc_id == case["expect_doc"]
        for bad in case.get("forbid_docs", []):
            if doc_id == bad:
                ok = False
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {case['query'][:50]!r} → {doc_id} (expected {case['expect_doc']})")
        if ok:
            passed += 1
        else:
            failed += 1
    return passed, failed


def run_ragas_subset(cases: list) -> None:
    try:
        from ragas import evaluate
        from ragas.metrics import answer_relevancy, faithfulness
        from datasets import Dataset
    except ImportError:
        print("Ragas not installed. Run: pip install ragas datasets")
        return

    rows = []
    for case in cases[:3]:
        _, hits = _retrieve_top_doc(case["query"], case["lang"])
        contexts = []
        for h in hits:
            p = h["payload"]
            contexts.append(p.get("text_english") or p.get("text_arabic") or "")
        answer = _live_answer(case["query"], case["lang"]) if os.getenv("EVAL_LIVE") else ""
        rows.append({"question": case["query"], "contexts": contexts, "answer": answer})

    ds = Dataset.from_list(rows)
    result = evaluate(ds, metrics=[faithfulness, answer_relevancy])
    print(result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Hit /api/query for live LLM answers")
    parser.add_argument("--ragas", action="store_true", help="Run Ragas on a small subset")
    args = parser.parse_args()

    print("=== Retrieval golden set ===")
    passed, failed = run_retrieval_eval()
    print(f"\nSummary: {passed} passed, {failed} failed / {passed + failed}")

    if args.live:
        print("\n=== Live API spot check ===")
        for case in GOLDEN[:2]:
            ans = _live_answer(case["query"], case["lang"])
            print(f"\n--- {case['query']} ---\n{ans[:400]}...\n")

    if args.ragas:
        if args.live:
            os.environ["EVAL_LIVE"] = "1"
        print("\n=== Ragas (subset) ===")
        run_ragas_subset(GOLDEN)

    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
