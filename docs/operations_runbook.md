# National Law Service — Operations Runbook

This runbook covers live database safety, role separation, hosting cleanup, offline Ed25519 release signing, credential rotation, and legal verification steps for `syria-law-service`.

---

## 1. Back Up Live Neon Postgres Before Any Live Edit

Follow [Neon's `pg_dump` backup guide](https://neon.com/docs/manage/backup-pg-dump) using the **direct (non-pooled)** `neondb_owner` connection string (hostname without `-pooler`):

```bash
pg_dump -Fc -v -d "$NEON_DIRECT_URL" -f "law_service_backup_$(date +%Y%m%d).dump"

# Verify archive header and table list without restoring
pg_restore --list "law_service_backup_$(date +%Y%m%d).dump" | head -n 40

# Record checksum
sha256sum "law_service_backup_$(date +%Y%m%d).dump"
```

- Store the `.dump` archive and its SHA-256 checksum in two separate encrypted locations.
- Schedule regular encrypted `pg_dump` backups and test restoring onto a staging Neon branch quarterly.
- Never paste live connection strings or credentials into chat, issues, or PRs.

---

## 2. Neon Database Roles (`neondb_owner` vs `law_service_app`)

- **`law_service_app`** (used by the running Render service via `POSTGRES_URL`) has DML-only privileges (`SELECT`, `INSERT`, `UPDATE`, `DELETE`) on the `law_service` database. It **cannot** run DDL (`CREATE TABLE`, `ALTER TABLE`).
- **`neondb_owner`** owns the live tables and is required for any future schema migration (`migrations/*.sql`).
- Do **not** touch the `neondb` database; the service lives in its own `law_service` database.
- Because `PostgresMirror._is_migrated` checks for existing columns (`laws.aliases`, `law_lifecycle_events.seq`), future migrations added to `migrations/` will **not** auto-apply against the already-initialized live Neon database on app startup. Apply new DDL explicitly with `neondb_owner` after taking a backup.

---

## 3. Render & Vercel Cleanup Checklist

1. **Suspend legacy `syrian-legal-orchestrator` on Render**
   - Render Dashboard → workspace `syr-legal-ai` → `syrian-legal-orchestrator` → **Settings** → **Suspend Service**.
2. **Disconnect legacy Vercel project `syrian-legal-ai`**
   - Vercel Dashboard → project `syrian-legal-ai` → **Settings** → **Git** → **Disconnect**.
3. **Verify `syria-law-service` Environment on Render**
   - Render Dashboard → workspace `syr-legal-ai` → `syria-law-service` → **Environment**.
   - `LAW_SERVICE_DEMO_MODE`: leave absent (defaults to off) or set to `0`.
   - `LAW_SERVICE_STORAGE`: leave unset so the service uses `postgres-mirrored` when `POSTGRES_URL` is configured.
   - Confirm `POSTGRES_URL`, `LAW_SERVICE_CENTRAL_API_KEY`, and consumer API keys are set.

---

## 4. Offline Ed25519 Signing Key Ceremony & Release v1.0

Only the designated signer holds the private key. Developers never see the private key or its password.

### Step A — Create the key on two encrypted USB drives (once)
1. Format two USB drives as encrypted volumes named `LAW-KEY-1` and `LAW-KEY-2`.
2. On the signer's offline machine (from a clean checkout of `main`):
   ```bash
   python scripts/create_signing_key.py --output-dir /Volumes/LAW-KEY-1
   cp /Volumes/LAW-KEY-1/authority_private.pem /Volumes/LAW-KEY-1/authority_public.pem /Volumes/LAW-KEY-2/
   ```
   (On macOS, `scripts/law_signing.command` provides a guided flow.)
3. Store the two USB drives in separate physical locations. Share **only** `authority_public.pem`.

### Step B — Build unsigned Release v1.0
```bash
python scripts/build_law_snapshot.py \
  --sqlite-db data/national_law_service.sqlite \
  --output-dir dist/rel-v1.0 \
  --release-id rel-v1.0 \
  --public-key authority_public.pem
```
Send the `manifest_sha256` printed for `dist/rel-v1.0` to the signer for out-of-band confirmation.

### Step C — Sign & verify Release v1.0
```bash
# Signer (offline machine with LAW-KEY-1 inserted)
python scripts/sign_law_snapshot.py \
  --snapshot-dir dist/rel-v1.0 \
  --private-key /Volumes/LAW-KEY-1/authority_private.pem \
  --public-key authority_public.pem

# Developer / consumer verification (fail-closed)
python scripts/verify_law_snapshot.py \
  --snapshot-dir dist/rel-v1.0 \
  --public-key authority_public.pem
```
- Keep every signed release permanently. Never reuse a `release_id`.
- Never rewrite or restart the WORM event ledger (`#1..#1999`); offline verifiers require monotonic `ledger_tip_seq` and intact `prev_hash` links.

---

## 5. Credential Rotation (Upon Handover)

1. Generate a new `LAW_SERVICE_CENTRAL_API_KEY` (32+ random bytes) and update it in Render → `syria-law-service` → **Environment** → Save.
2. In the Neon console (database `law_service`), rotate the password for role `law_service_app`.
3. Update `POSTGRES_URL` in Render → `syria-law-service` → **Environment** → Save.
4. Verify after deploy:
   - `GET /health` returns OK.
   - `GET /v1/dashboard/summary` shows the expected law count and `chain_verified: true`.
   - Render logs confirm `Connected to Postgres database law_service as law_service_app`.

---

## 6. Legal Verification & Ongoing Gazette / Jard Workflow

Before citing the service as the official legal record, a qualified lawyer must review the unconfirmed ingested links:
1. **158 `repeals` links** (and 1 `supersedes` link) in `law_relations` currently marked `unconfirmed`.
2. **406 `amends` links** in `law_relations` currently marked `unconfirmed`.
3. Records marked `missing_body` (513 laws) or `scan_text_doubtful` (17 laws) require verification against the Official Gazette.

For ongoing decree collection:
- `scripts/fetch_jard_updates.py` collects candidates into a review queue without wiping previously reviewed items.
- Enacting with `--approve` requires both `review_status: "approved"` in the queue JSON **and** `--reviewer <id>` after Gazette verification.
- Do **not** use legacy `scripts/push_sqlite_laws_to_http.py` against production (it drops `effective_to`, relations, and source flags; guarded behind `--allow-lossy-legacy-push`).
