# Phase 4 — Google OAuth production setup (after Phase 3 cloud demo)

## 1. Google Cloud Console

1. Create or select a project.
2. **APIs & Services → OAuth consent screen** — configure app name, support email, scopes (`email`, `profile`, `openid`).
3. **Credentials → Create OAuth client ID → Web application**
   - **Authorized JavaScript origins:** `https://your-app.vercel.app`, custom domain if any, `http://localhost:5173` for local dev.
   - **Authorized redirect URIs:** same origins (Google One Tap uses origin, not redirect path for this flow).

## 2. Environment variables

| Variable | Where | Value |
|----------|-------|-------|
| `GOOGLE_CLIENT_ID` | Render (orchestrator) | OAuth client ID |
| `SESSION_SECRET` | Render only | Random 32+ char secret |
| `VITE_GOOGLE_CLIENT_ID` | Vercel | Same client ID (public) |

Never put `SESSION_SECRET` in Vercel or frontend code.

## 3. Verify on production URL

1. Open Vercel app → Sign in with Google.
2. `GET /api/auth/me` returns user (check Network tab).
3. Ask a question → open session history sidebar → prior thread listed.
4. Sign out → guest mode still works.

## 4. User memory

With `ENABLE_USER_MEMORY=1` and authenticated `user_id` (email from auth), long-term memory uses the same `bge-m3` embed backend as RAG (`OLLAMA_BASE_URL` or `EMBEDDING_BASE_URL`).

## Related

- [`backend/orchestrator/auth.py`](../../backend/orchestrator/auth.py)
- [`frontend/src/lib/stores/authStore.js`](../../frontend/src/lib/stores/authStore.js)
- Phased deploy scripts: [`scripts/deploy/`](../scripts/deploy/)
