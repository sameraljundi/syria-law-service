#!/usr/bin/env python3
"""
Batch-queries the live backend (SSE streaming endpoint) with FAQ sample questions
and writes a side-by-side comparison to faq_comparison.md
"""
import json, socket, time, textwrap

API_HOST = "localhost"
API_PORT = 8000
API_PATH = "/api/query"
CORPUS   = "data/faqs/faq_corpus.json"
OUT      = "data/faqs/faq_comparison.md"

SAMPLE_IDS = [
    "FAQ_ACT_FI_TRADE_001",
    "FAQ_ACT_FI_FACTORY_001",
    "FAQ_ACT_FI_FARM_001",
    "FAQ_ACT_SYR_TRADE_001",
    "FAQ_ACT_SYR_CARPENTRY_001",
    "FAQ_ACT_SYR_ALUMINIUM_001",
    "FAQ_HLP_002",
    "FAQ_INV_003",
    "FAQ_ACT_COMPARE_001",
]

with open(CORPUS, encoding="utf-8") as f:
    corpus = json.load(f)
faq_map = {e["id"]: e for e in corpus["faqs"]}


def query_sse(question: str, timeout: int = 90) -> str:
    """Consume an SSE stream, collect all 'content' fields, return the final answer."""
    body = json.dumps({"text": question, "thread_id": "", "user_id": "faq-test"})
    http_req = (
        f"POST {API_PATH} HTTP/1.1\r\n"
        f"Host: {API_HOST}:{API_PORT}\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"Accept: text/event-stream\r\n"
        f"Connection: close\r\n\r\n"
        f"{body}"
    )
    try:
        s = socket.create_connection((API_HOST, API_PORT), timeout=timeout)
        s.sendall(http_req.encode())

        raw = b""
        s.settimeout(timeout)
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            raw += chunk
        s.close()

        text = raw.decode("utf-8", errors="replace")
        # Strip HTTP headers
        if "\r\n\r\n" in text:
            text = text.split("\r\n\r\n", 1)[1]

        # Collect all SSE data lines; accumulate content from non-supervisor nodes
        final_content = ""
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            try:
                event = json.loads(line[5:].strip())
                node = event.get("node", "")
                content = event.get("content", "")
                # Skip supervisor routing events and END
                if content and node not in ("supervisor", "init", "END", "error"):
                    final_content = content  # take the last substantive content
            except Exception:
                pass

        return final_content.strip() if final_content else "[No content returned]"
    except Exception as ex:
        return f"[ERROR]: {ex}"


lines = [
    "# FAQ System Comparison — Live vs Curated\n",
    f"*Generated: {time.strftime('%Y-%m-%d %H:%M')} UTC*\n",
    "---\n",
]

for faq_id in SAMPLE_IDS:
    faq = faq_map.get(faq_id)
    if not faq:
        print(f"  SKIP (not found): {faq_id}")
        continue

    question = faq.get("question_en", "")
    curated  = faq.get("answer_en", "")
    activity = faq.get("activity") or faq.get("category", "")
    persona  = faq.get("persona", "")

    print(f"  [{faq_id}] {question[:70]}...")
    system_answer = query_sse(question)
    print(f"    → {len(system_answer)} chars received")
    time.sleep(3)

    lines += [
        f"## {faq_id} — {activity}",
        f"**Persona:** `{persona}` | **Risk:** `{faq.get('risk_level')}` | **Confidence:** `{faq.get('confidence')}`\n",
        f"**Question:** {question}\n",
        "### ✅ Curated FAQ Answer\n",
        curated[:3000],
        "\n",
        "### 🤖 System Answer (Live)\n",
        system_answer[:3000],
        "\n---\n",
    ]

with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))

print(f"\nDone → {OUT}")
