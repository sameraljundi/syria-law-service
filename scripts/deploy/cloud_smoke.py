#!/usr/bin/env python3
"""Phase 3/4 cloud smoke — health, ready, EN/AR query, optional multi-turn."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid

try:
    import httpx
except ImportError:
    print("pip install httpx", file=sys.stderr)
    sys.exit(1)


def parse_sse_events(body: str) -> list[dict]:
    events = []
    for line in body.splitlines():
        if line.startswith("data:"):
            try:
                events.append(json.loads(line[5:].strip()))
            except json.JSONDecodeError:
                pass
    return events


def query(api: str, text: str, lang: str, thread_id: str = "") -> tuple[int, list[dict], float]:
    t0 = time.perf_counter()
    with httpx.Client(timeout=300.0) as client:
        r = client.post(
            f"{api.rstrip('/')}/api/query",
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            json={"text": text, "lang": lang, "thread_id": thread_id, "user_id": "guest"},
        )
        body = r.text
    elapsed = time.perf_counter() - t0
    return r.status_code, parse_sse_events(body), elapsed


def main() -> int:
    p = argparse.ArgumentParser(description="Cloud deploy smoke test")
    p.add_argument("--api", default=os.getenv("ORCHESTRATOR_URL", "http://localhost:8010"))
    p.add_argument("--multiturn", action="store_true", help="Run mem_t1→mem_t2 sequence")
    args = p.parse_args()
    api = args.api
    ok = True

    with httpx.Client(timeout=30.0) as client:
        hr = client.get(f"{api}/health")
        print(f"health: {hr.status_code}")
        ok &= hr.status_code == 200

        rr = client.get(f"{api}/ready")
        print(f"ready: {rr.status_code} {rr.text[:200]}")
        ok &= rr.status_code == 200
        if rr.status_code == 200:
            data = rr.json()
            checks = data.get("checks", {})
            ok &= all(c.get("ok") for c in checks.values() if isinstance(c, dict))

    for label, text, lang in [
        ("en_smoke", "Is Investment Law 18 of 2021 still in force?", "en"),
        ("ar_smoke", "هل قانون الاستثمار 18 لعام 2021 لا يزال سارياً؟", "ar"),
    ]:
        status, events, elapsed = query(api, text, lang)
        has_answer = any(e.get("content") for e in events)
        print(f"{label}: status={status} events={len(events)} elapsed={elapsed:.1f}s answer={has_answer}")
        ok &= status == 200 and has_answer

    if args.multiturn:
        status, events, _ = query(api, "What does Investment Law 18 say about foreign investor guarantees?", "en")
        thread = next((e.get("thread_id") for e in events if e.get("thread_id")), "")
        print(f"mem_t1: status={status} thread={thread}")
        ok &= status == 200 and bool(thread)
        time.sleep(1)
        status, events, elapsed = query(
            api, "What are the penalties if those guarantees are violated?", "en", thread_id=thread
        )
        has_answer = any(e.get("content") for e in events)
        print(f"mem_t2: status={status} elapsed={elapsed:.1f}s answer={has_answer}")
        ok &= status == 200 and has_answer

    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
