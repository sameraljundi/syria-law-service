from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, Header, HTTPException, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import json
import uuid

from app.auth import verify_google_token, get_or_create_user, create_session_token, verify_session_token
from app.agents.graph import get_workflow
from app.agents.utils import resolve_user_lang
from app.memory import (
    ensure_collection,
    retrieve_memories,
    write_interaction,
    consolidate_async,
    format_memory_block,
)
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg_pool import ConnectionPool
import os
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    yield

app = FastAPI(title="Syrian Legal AI", lifespan=lifespan)

app = FastAPI(title="Sovereign Legal AI Gateway")

DB_URI = os.getenv("DATABASE_URL", "postgresql://postgres:securepassword123@postgres:5432/sovereign_legal_db")
connection_pool = None
checkpointer = None

@app.on_event("startup")
def _startup():
    global connection_pool, checkpointer
    try:
        connection_pool = ConnectionPool(
            conninfo=DB_URI,
            max_size=10,
            kwargs={"autocommit": True, "prepare_threshold": 0},
        )
        checkpointer = PostgresSaver(connection_pool)
        checkpointer.setup() # Initialize langgraph tables

        # Initialize our custom user_sessions tracking table
        with connection_pool.connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS user_sessions (
                    thread_id VARCHAR(255) PRIMARY KEY,
                    user_id VARCHAR(255) NOT NULL,
                    title VARCHAR(255) NOT NULL,
                    lang VARCHAR(10) DEFAULT 'en',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            
            # Create users table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id VARCHAR(255) PRIMARY KEY,
                    email VARCHAR(255) UNIQUE,
                    name VARCHAR(255),
                    picture TEXT,
                    provider VARCHAR(50),
                    provider_id VARCHAR(255),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_login_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(provider, provider_id)
                );
            """)
            # Safely add lang column if it doesn't exist (for migration)
            try:
                conn.execute("ALTER TABLE user_sessions ADD COLUMN lang VARCHAR(10) DEFAULT 'en';")
            except Exception:
                pass # Column already exists
            conn.execute("CREATE INDEX IF NOT EXISTS idx_user_sessions_user_id ON user_sessions(user_id);")
            print(">>> [STARTUP] Session Tracking DB initialized.")

    except Exception as e:
        print(f">>> [STARTUP] DB checkpointer init skipped or failed: {e}")

    try:
        ensure_collection()
    except Exception as e:
        print(f">>> [STARTUP] Memory collection init skipped: {e}")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class QueryPayload(BaseModel):
    text: str
    thread_id: str = ""  # one conversation (short-term checkpointer memory)
    user_id: str = ""    # persistent identity across sessions (long-term memory)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    import os
    import urllib.request
    qdrant = os.getenv("QDRANT_URL", "http://qdrant:6333")
    try:
        req = urllib.request.Request(f"{qdrant}/collections/sovereign_legal_nodes")
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            info = json.loads(resp.read().decode())
        count = info.get("result", {}).get("points_count", 0)
        if count < 1:
            return {"status": "not_ready", "reason": "empty corpus", "points": count}
        return {"status": "ready", "points": count}
    except Exception as e:
        return {"status": "not_ready", "reason": str(e)}

class GoogleAuthPayload(BaseModel):
    id_token: str

@app.post("/api/auth/google")
async def auth_google(payload: GoogleAuthPayload):
    """
    DEPRECATED — use orchestrator on port 8010 (/api/auth/google).
    """
    try:
        user_info = verify_google_token(payload.id_token)
        user = await get_or_create_user(connection_pool, user_info)
        session_token = create_session_token(user["id"])
        return {
            "token": session_token,
            "user": user
        }
    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

def get_current_user(authorization: str = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization.split(" ")[1]
    try:
        user_id = verify_session_token(token)
        return user_id
    except ValueError:
        return None

@app.get("/api/auth/me")
async def auth_me(user_id: str = Depends(get_current_user)):
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    with connection_pool.connection() as conn:
        row = conn.execute("SELECT id, email, name, picture FROM users WHERE id = %s;", (user_id,))
        user_row = row.fetchone()
        if not user_row:
            raise HTTPException(status_code=404, detail="User not found")
        return {
            "id": user_row[0],
            "email": user_row[1],
            "name": user_row[2],
            "picture": user_row[3],
        }

@app.post("/api/auth/logout")
def logout():
    # Session destruction is handled client-side since JWT is stateless
    return {"status": "logged_out"}

@app.get("/api/sessions/{user_id}")
def get_user_sessions(user_id: str):
    """DEPRECATED — use orchestrator :8010 /api/sessions/{user_id}."""
    if not connection_pool:
        return []
    try:
        with connection_pool.connection() as conn:
            rows = conn.execute(
                "SELECT thread_id, title, lang, created_at, updated_at FROM user_sessions WHERE user_id = %s ORDER BY updated_at DESC", 
                (user_id,)
            ).fetchall()
            sessions = [{"thread_id": r[0], "title": r[1], "lang": r[2], "created_at": r[3].isoformat(), "updated_at": r[4].isoformat()} for r in rows]
            return sessions
    except Exception as e:
        print(f">>> [DB ERROR] get_user_sessions: {e}")
        return []

@app.get("/api/sessions/thread/{thread_id}")
def get_thread_history(thread_id: str):
    """DEPRECATED — use orchestrator :8010 /api/sessions/thread/{thread_id}."""
    if not checkpointer:
        return {"messages": []}
    
    config = {"configurable": {"thread_id": thread_id}}
    state = checkpointer.get(config)
    if not state or "channel_values" not in state or "messages" not in state["channel_values"]:
        return {"messages": []}
    
    # Extract only the role and content for the frontend
    # Filter out system messages, only return human/ai
    formatted_messages = []
    for msg in state["channel_values"]["messages"]:
        if msg.type in ["human", "ai"]:
            formatted_messages.append({"role": "user" if msg.type == "human" else "system", "content": msg.content})
            
    return {"messages": formatted_messages}

@app.delete("/api/sessions/{thread_id}")
def delete_session(thread_id: str):
    """Delete a session from the user_sessions tracking table (not deeply deleting langgraph state for audit purposes)"""
    if not connection_pool:
        return {"status": "error"}
    try:
        with connection_pool.connection() as conn:
            conn.execute("DELETE FROM user_sessions WHERE thread_id = %s", (thread_id,))
        return {"status": "deleted"}
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.post("/api/query", deprecated=True)
async def process_query(payload: QueryPayload, accept_language: str = Header("en")):
    """
    DEPRECATED — use orchestrator on port 8010 (/api/query).
    Stack B LangGraph path; retained for transitional compatibility only.
    """
    user_lang = resolve_user_lang(payload.text, accept_language)
    thread_id = payload.thread_id or str(uuid.uuid4())
    user_id = payload.user_id or "anonymous"
    print(f"Incoming Request -> lang={user_lang} | user={user_id} | thread={thread_id} | query={payload.text[:80]}")

    # Retrieve long-term memories for this user and build the injection block
    memories = retrieve_memories(user_id, payload.text, k=5)
    memory_context = format_memory_block(memories, user_lang)
    if memories:
        print(f">>> [MEMORY] Injected {len(memories)} memory item(s) for user {user_id}")

    initial_state = {
        "messages": [HumanMessage(content=payload.text)],
        "user_lang": user_lang,
        "active_node": "Analyzing Regulatory Perimeter...",
        "active_agent": "None",
        "next_node": "",
        "capital_size_usd": 0.0,
        "target_sector": "",
        "target_zone": "",
        "is_incorporated": False,
        "company_type": "",
        "investor_nationality": "",
        "structured_data": {},
        "user_id": user_id,
        "memory_context": memory_context,
    }

    # thread_id scopes the checkpointer so each browser session has its own memory
    config = {"configurable": {"thread_id": thread_id}}

    # Record the session if it's new
    if connection_pool:
        try:
            with connection_pool.connection() as conn:
                # Check if it exists
                exists = conn.execute("SELECT 1 FROM user_sessions WHERE thread_id = %s", (thread_id,)).fetchone()
                if not exists:
                    # Use truncation for speed
                    title = payload.text[:40] + "..." if len(payload.text) > 40 else payload.text
                    conn.execute(
                        "INSERT INTO user_sessions (thread_id, user_id, title, lang) VALUES (%s, %s, %s, %s)",
                        (thread_id, user_id, title, user_lang)
                    )
                else:
                    # Update the updated_at timestamp
                    conn.execute("UPDATE user_sessions SET updated_at = CURRENT_TIMESTAMP WHERE thread_id = %s", (thread_id,))
        except Exception as e:
            print(f">>> [DB ERROR] user_sessions insert/update failed: {e}")

    # NOTE: This is a SYNCHRONOUS generator (def, not async def).
    # LangGraph's .stream() and the underlying Ollama LLM calls are blocking.
    # Starlette runs sync generators in a threadpool, which keeps the event loop
    # free and flushes each SSE chunk immediately. An async generator here would
    # block the event loop for the entire LLM generation and starve the stream.
    def event_generator():
        final_state = dict(initial_state)
        final_route = ""
        final_reply = ""
        try:
            yield f"data: {json.dumps({'node': 'init', 'status': 'Session started', 'content': '', 'thread_id': thread_id, 'user_id': user_id})}\n\n"

            for output in get_workflow(checkpointer).stream(initial_state, config=config):
                for node_name, state_update in output.items():
                    ui_status = state_update.get("active_node", f"Processing inside {node_name}...")
                    content = ""
                    if state_update.get("messages"):
                        content = state_update["messages"][-1].content

                    # Track state for post-run memory write
                    final_state.update({k: v for k, v in state_update.items() if k != "messages"})
                    if node_name == "supervisor":
                        final_route = state_update.get("next_node", "")
                    elif content:
                        final_reply = content

                    print(f">>> [STREAM] Emitting node={node_name} content_len={len(content)}")
                    event = {
                        "node": node_name,
                        "status": ui_status,
                        "content": content,
                    }
                    if state_update.get("translation_quality"):
                        event["translation_quality"] = state_update["translation_quality"]
                    if state_update.get("structured_data"):
                        event["structured_data"] = state_update["structured_data"]
                    yield f"data: {json.dumps(event)}\n\n"

            end_event = {"node": "END", "status": "Execution Complete", "content": ""}
            if final_state.get("translation_quality"):
                end_event["translation_quality"] = final_state["translation_quality"]
            yield f"data: {json.dumps(end_event)}\n\n"

            # ── Persist memory after the response has fully streamed ──
            # 1. Deterministic episodic + structured capture (cheap, synchronous)
            write_interaction(user_id, payload.text, final_route or "unknown", final_state)
            # 2. LLM fact extraction + dedup (background daemon thread, non-blocking)
            if final_reply:
                consolidate_async(user_id, payload.text, final_reply)

        except Exception as e:
            print(f">>> [STREAM] ERROR: {e}")
            yield f"data: {json.dumps({'node': 'error', 'status': 'System Fault', 'content': str(e)})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",   # disables nginx/proxy buffering
            "Connection": "keep-alive",
        },
    )
