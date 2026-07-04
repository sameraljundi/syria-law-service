# backend/app/test_run.py
# CLI smoke test — runs directly inside the backend container or venv.
# Usage: python -m app.test_run

import uuid
from langchain_core.messages import HumanMessage
from agents.graph import get_workflow

DIVIDER = "=" * 60


def run_test_query(query: str, lang: str = "en", thread_id: str = None):
    thread_id = thread_id or str(uuid.uuid4())
    print(f"\n{DIVIDER}")
    print(f"Query  : {query}")
    print(f"Lang   : {lang} | Thread: {thread_id}")
    print(DIVIDER)

    initial_state = {
        "messages": [HumanMessage(content=query)],
        "user_lang": lang,
        "active_node": "Idle",
        "active_agent": "None",
        "next_node": "",
        "capital_size_usd": 0.0,
        "target_sector": "",
        "target_zone": "",
        "is_incorporated": False,
    }
    config = {"configurable": {"thread_id": thread_id}}

    for output in get_workflow().stream(initial_state, config=config):
        for node_name, state_update in output.items():
            print(f"\n--> Node [{node_name}]")
            if "active_node" in state_update:
                print(f"    Status : {state_update['active_node']}")
            if state_update.get("messages"):
                content = state_update["messages"][-1].content
                print(f"    Output :\n{content[:600]}{'...' if len(content) > 600 else ''}")


if __name__ == "__main__":
    # ── 1. Law 18 Specialist ──────────────────────────────────────────────
    run_test_query(
        "What are the foreign ownership rules for setting up a manufacturing company under Law 18?",
        lang="en",
    )

    # ── 2. Financial Specialist ───────────────────────────────────────────
    run_test_query(
        "I want to inject $5 million into a power sector project. What is my tax exposure?",
        lang="en",
    )

    # ── 3. Heavy Infrastructure ───────────────────────────────────────────
    run_test_query(
        "We want to bid on a gas power plant PPP contract in Tartous under Law 5.",
        lang="en",
    )

    # ── 4. Compliance Agent ───────────────────────────────────────────────
    run_test_query(
        "My bank is flagging a Syrian counterparty on the OFAC SDN list. How do I proceed?",
        lang="en",
    )

    # ── 5. Arabic language test ───────────────────────────────────────────
    run_test_query(
        "أريد إنشاء شركة أدوية في دمشق. ما هي الإجراءات القانونية اللازمة؟",
        lang="ar",
    )

    # ── 6. Multi-turn memory test (same thread_id = same conversation) ────
    session = str(uuid.uuid4())
    print(f"\n{'*' * 60}")
    print(f"Multi-turn test — thread: {session}")
    print(f"{'*' * 60}")
    run_test_query(
        "I want to invest $2 million in Syrian agriculture.",
        lang="en",
        thread_id=session,
    )
    run_test_query(
        "What KYC documents will I need for that investment?",  # references prior context
        lang="en",
        thread_id=session,
    )
