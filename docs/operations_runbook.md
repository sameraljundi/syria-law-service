# National Law Service — Operations Runbook

## 1. Render & Vercel Cleanup Checklist (Operator Console Actions)

These actions require interactive access to the Render and Vercel dashboards:

1. **Suspend legacy `syrian-legal-orchestrator` on Render**
   - Open Render Dashboard → workspace `syr-legal-ai` → service `syrian-legal-orchestrator` → **Settings** → scroll to **Suspend Service** → confirm.
2. **Disconnect legacy Vercel project `syrian-legal-ai`**
   - Open Vercel Dashboard → project `syrian-legal-ai` → **Settings** → **Git** → **Disconnect**.
3. **Verify `syria-law-service` Environment on Render**
   - Open Render Dashboard → workspace `syr-legal-ai` → service `syria-law-service` → **Environment**.
   - **If `LAW_SERVICE_DEMO_MODE` is absent**, it defaults to **off** (good). If present, delete it or set it to `0`.
   - **If `LAW_SERVICE_STORAGE` is absent**, leave it unset so the container uses its default `postgres-mirrored` mode when `POSTGRES_URL` is set.
   - Verify `POSTGRES_URL`, `LAW_SERVICE_CENTRAL_API_KEY`, and consumer keys are present.

## 2. Offline Ed25519 Signing Key Ceremony & Release v1.0

Only the designated signer holds the private key. Developers never see the private key or its password.

### Step A — Create the key on two encrypted USB drives (once)
1. Format two USB drives as encrypted volumes named `LAW-KEY-1` and `LAW-KEY-2`.
2. On the signer's Mac (from a clean checkout of `main`):
   ```bash
   python scripts/create_signing_key.py --output-dir /Volumes/LAW-KEY-1
   cp /Volumes/LAW-KEY-1/authority_private.pem /Volumes/LAW-KEY-1/authority_public.pem /Volumes/LAW-KEY-2/
   ```
   (Or run `scripts/law_signing.command` on macOS for the guided flow.)
3. Store the two USB drives in separate physical locations. Share **only** `authority_public.pem`.

### Step B — Build unsigned Release v1.0 (developer / release operator)
```bash
python scripts/build_law_snapshot.py \
  --sqlite-db data/national_law_service.sqlite \
  --output-dir dist/rel-v1.0 \
  --release-id rel-v1.0 \
  --public-key authority_public.pem
```
Send the `manifest_sha256` from `dist/rel-v1.0` to the signer for confirmation.

### Step C — Sign & verify Release v1.0
```bash
# Signer (offline Mac with LAW-KEY-1 inserted)
python scripts/sign_law_snapshot.py \
  --snapshot-dir dist/rel-v1.0 \
  --private-key /Volumes/LAW-KEY-1/authority_private.pem \
  --public-key authority_public.pem

# Developer / consumer verification (fail-closed)
python scripts/verify_law_snapshot.py \
  --snapshot-dir dist/rel-v1.0 \
  --public-key authority_public.pem
```
Keep every signed release permanently. Never reuse a `release_id`.

## 3. Credential Rotation (Upon Handover)

1. Generate a new `LAW_SERVICE_CENTRAL_API_KEY` (32+ random bytes) and update it in Render → `syria-law-service` → **Environment** → Save (triggers automatic redeploy).
2. In Neon console (project `old-bird-02167098`, branch `production`, database `law_service`), rotate the password for role `law_service_app` (do **not** touch database `neondb`).
3. Update `POSTGRES_URL` in Render → `syria-law-service` → **Environment** → Save.
4. Confirm after deploy:
   - `GET /health` returns `ok`
   - `GET /v1/dashboard/summary` shows expected law count and `chain_verified: true`
   - Render logs confirm `Connected to Postgres database law_service as law_service_app`

## 4. Backups & Ongoing Gazette Operations

- Keep two independent encrypted copies of `data/` (including `data/raw/`) and `dist/`.
- Schedule daily encrypted `pg_dump` of Neon database `law_service` and test restores on a staging branch quarterly.
- Use `scripts/reconcile_import_to_postgres.py --dry-run` before applying any new corpus import to preserve human edits (`held_back_human_edited`).
- Use `scripts/fetch_jard_updates.py` strictly as a Tier 3 early-warning queue; `--approve` requires `--reviewer` after Gazette verification.
