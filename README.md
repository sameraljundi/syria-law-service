# Syria Law Service (`syria-law-service`)

Independent, LLM-free, stateful legislative authority service (**Module A**). It plugs into Government, Semi-Government, or Private AI systems as a trusted source of national legal truth.

**Package / Module A code:** `national-law-service` (Python package under `backend/law_service/`)  
**Arabic README:** [`README_ar.md`](README_ar.md)  
**Architecture:** [`docs/national_law_service_architecture.md`](docs/national_law_service_architecture.md)

Live demo (Render service `syria-law-service`): [https://syrian-legal-ai.onrender.com/](https://syrian-legal-ai.onrender.com/)  
- English dashboard: `/dashboard/`  
- Arabic dashboard: `/dashboard/ar/`  
- OpenAPI: `/docs`

> Render still serves the public hostname `syrian-legal-ai.onrender.com` until the service subdomain is changed in the Render Dashboard.

---

## What it does

- **Law lifecycle FSM:** `DRAFT` → `SCHEDULED` → `ACTIVE` → `MODIFIED` / `SUSPENDED` → `CANCELLED` / `REPLACED`
- **Point-in-time (`as_of`) truth** for consolidated laws and article versions
- **Tiered RBAC:** only `central_authority` may write; other tiers are read-only
- **WORM hash-chained audit ledger** (tamper-evident)
- **Surfaces:** REST (`/v1/*`), MCP tools, Python SDK, signed air-gapped snapshots
- **Operator dashboard** (EN + AR / RTL)

---

## Prerequisites

- Python **3.12+**
- [`uv`](https://github.com/astral-sh/uv) (recommended) or `pip`
- System `pdftotext` from Poppler (`brew install poppler`) for raw PDF ingest
- Python `pypdf` so ingest can repair PDF letter order
- Optional: Docker / Docker Compose (Postgres + Qdrant stack)
- Optional: raw corpus under `data/raw/` (gitignored; place locally)

---

## Installation

Clone and install service dependencies:

```bash
git clone https://github.com/sameraljundi/syria-law-service.git
cd syria-law-service

# option A — uv (no venv required for one-off commands)
uv run --no-project --python 3.12 \
  --with-requirements backend/law_service/requirements.txt \
  python -c "import fastapi; print(fastapi.__version__)"

# option B — pip into a venv
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r backend/law_service/requirements.txt
export PYTHONPATH=backend
```

Copy env templates as needed:

```bash
cp .env.example .env          # orchestrator / full stack (optional)
# set at least:
#   LAW_SERVICE_CENTRAL_API_KEY=...
#   LAW_SERVICE_GOV_ECONOMY_API_KEY=...
```

Consumer RBAC lives in [`config/law_service_consumers.yaml`](config/law_service_consumers.yaml).

---

## Running

### Quick dashboard (SQLite + demo keys)

```bash
./scripts/run_law_dashboard.sh
```

- Dashboard: http://127.0.0.1:8015/dashboard/  
- Arabic: http://127.0.0.1:8015/dashboard/ar/  
- Docs: http://127.0.0.1:8015/docs  
- Default demo central key: `demo-central-key`

The dashboard defaults to `data/demo_law_service.sqlite`. If that file is missing, the script seeds a small demo corpus. The canonical real corpus is `data/national_law_service.sqlite`.

### Manual SQLite server

```bash
export LAW_SERVICE_STORAGE=sqlite
export LAW_SERVICE_SQLITE_PATH=data/national_law_service.sqlite
export LAW_SERVICE_CENTRAL_API_KEY=central-secret-key
export LAW_SERVICE_GOV_ECONOMY_API_KEY=gov-economy-key
export PYTHONPATH=backend

uv run --no-project --python 3.12 \
  --with fastapi --with "uvicorn[standard]" --with pyyaml --with numpy \
  --with pydantic --with cryptography --with httpx \
  uvicorn law_service.interfaces.http.app:create_app \
  --factory --host 0.0.0.0 --port 8015
```

### Full Docker stack (Postgres + Qdrant + service)

```bash
export LAW_SERVICE_CENTRAL_API_KEY=central-secret-key
export LAW_SERVICE_GOV_ECONOMY_API_KEY=gov-economy-key
docker compose -f docker-compose.law.yml up --build -d
```

Service: http://localhost:8015

### Useful endpoints

| Path | Purpose |
|------|---------|
| `GET /health` | Liveness |
| `GET /docs` | OpenAPI UI |
| `GET /dashboard/` | English operator UI |
| `GET /dashboard/ar/` | Arabic RTL operator UI |
| `GET /v1/laws` | Catalog (read) |
| `POST /v1/admin/laws` | Enact law (central key) |

Authenticate writes with header `X-API-Key: <LAW_SERVICE_CENTRAL_API_KEY>`.

---

## Ingestion

Raw PDFs/TXT are **not** in git (`data/raw/*` and `data/*.sqlite` are gitignored). Place corpora locally, then ingest.

### 1. Demo seed (small)

```bash
uv run --no-project --python 3.12 --with numpy --with pydantic --with pyyaml \
  python scripts/seed_demo_laws.py --db data/demo_law_service.sqlite
```

### 2. Rebuild the real corpus from raw Syrian laws + Marsoums → SQLite

Expects:

- `data/raw/syrian_law_1920-2024_ar/`
- `data/raw/parlimant_laws_html/` (saved parliament pages, the first choice for law text)
- `data/raw/syrian_memory_marsoum/`
- system `pdftotext`
- Python `pypdf`

```bash
uv run --no-project --python 3.12 --with-requirements backend/law_service/requirements.txt \
  python scripts/batch_ingest_raw.py \
    --sqlite-db data/national_law_service.sqlite
```

The rebuild writes a temp DB, verifies Decree 107 and related checks, then replaces `data/national_law_service.sqlite`. The previous DB is kept as a timestamped local gitignored `.bak`. If a database is already there, the new version keeps its event log and adds one event for each law that changed, so installations accept the next release as an update. Demo ids are not written into the canonical file. Optional `--limit N` (with `--no-replace` if a database exists), `--postgres-url …`, `--report …`, `--no-replace`.

Read `content_review` in the report before you accept a new version. It lists laws with missing article numbers and laws that hold fewer articles or words than before.

End dates are exclusive: `effective_to` is the first day a law no longer applies. The rules for dates and links are in [section 5 of the architecture document](docs/national_law_service_architecture.md#5-reading-dates-and-links-from-the-national-corpus).

### 2b. Reviewed Jard updates (optional follow-on)

Jard is a secondary archive, not the answer path. Collect new presidential and legislative decrees into a review queue, then enact only after central review:

```bash
# optional: export JARD_API_KEY=jard_live_...
uv run --no-project --python 3.12 --with numpy --with pydantic --with pyyaml \
  python scripts/fetch_jard_updates.py \
    --sqlite-db data/national_law_service.sqlite

uv run --no-project --python 3.12 --with numpy --with pydantic --with pyyaml \
  python scripts/fetch_jard_updates.py \
    --sqlite-db data/national_law_service.sqlite \
    --approve data/pending_review/jard/presidential-decree-248-2026.json
```

### 3. Push local SQLite → another HTTP instance

Do not use this for the live site, which gets its laws as described in section 4. An instance that starts empty can be seeded via the admin API:

```bash
export LAW_SERVICE_CENTRAL_API_KEY=nls_central_...   # must match the remote service

uv run --no-project --python 3.12 --with httpx \
  python scripts/push_sqlite_laws_to_http.py \
    --base-url http://localhost:8015 \
    --sqlite-db data/national_law_service.sqlite \
    --batch-style-only \
    --sleep-ms 200
```

Progress JSON is printed every N laws. Re-runs skip laws that already exist (`409`).

### 4. Update the laws on the live site

The container image carries the laws in `data/published/`: a compressed copy of the database and its SHA-256.
The build checks the SHA-256 and prebuilds the search vectors. To publish a new version:
```bash
xz -9e -T0 -c data/national_law_service.sqlite > data/published/national_law_service.sqlite.xz
(cd data && shasum -a 256 national_law_service.sqlite > published/national_law_service.sqlite.sha256)
```
Commit both files. A push to `main` redeploys the site.

**Keeping admin changes.** Without `POSTGRES_URL`, changes made through the admin API are lost when the container restarts. With `POSTGRES_URL` pointing to an empty database, the image runs in `postgres-mirrored` mode:
- The first start loads the published laws into Postgres. A database that holds another application's tables is refused.
- Every change is committed to Postgres, and all reads come from a local SQLite copy.
- From then on Postgres is the record. A new version in `data/published/` does **not** replace it, so new laws go in through the admin API.
- If Postgres cannot be reached at startup, the service does not start, because it could otherwise serve laws without their latest changes.

### 5. Signed air-gapped snapshot (optional)

```bash
uv run --no-project --python 3.12 --with cryptography --with numpy \
  python scripts/build_law_snapshot.py \
    --sqlite-db data/national_law_service.sqlite \
    --output-dir dist/snapshot-2026-12 \
    --release-id rel-2026-12-10 \
    --generate-keypair-dir dist/keys

uv run --no-project --python 3.12 --with cryptography --with numpy \
  python scripts/verify_law_snapshot.py \
    --snapshot-dir dist/snapshot-2026-12 \
    --public-key dist/keys/authority_public.pem
```
`--generate-keypair-dir` writes a key without a password, so use it for tests only.

**Signing a real release.** The key holder creates a password-protected key once and shares only the public key.
The release is built for that public key without a signature, and the key holder signs it separately:
```bash
# Key holder, once. Asks for a new password and never overwrites a key.
python scripts/create_signing_key.py --output-dir /Volumes/LAW-KEY-1

# Whoever prepares the release
python scripts/build_law_snapshot.py --sqlite-db data/national_law_service.sqlite \
  --output-dir dist/rel-2026-12 --release-id rel-2026-12 --public-key authority_public.pem

# Key holder. Checks every file, shows the release, then asks for the password.
python scripts/sign_law_snapshot.py --snapshot-dir dist/rel-2026-12 \
  --private-key /Volumes/LAW-KEY-1/authority_private.pem --public-key authority_public.pem
```
Consumers refuse a bundle until it is signed.

On a Mac, `scripts/law_signing.command` does the key holder's steps in one file. It runs from a separate checkout of
`main`, expects two encrypted drives named `LAW-KEY-1` and `LAW-KEY-2`, and finds releases in this folder's `dist/`:
```bash
git fetch origin main && git worktree add --detach ~/law-signing origin/main
~/law-signing/scripts/law_signing.command
```

A build never replaces a release that is already in the output folder, and it refuses a release ID recorded in the
source database. Only `--record-release` records an ID, so releases built with `--public-key` are not in that list yet.

---

## Testing

```bash
uv run --no-project --python 3.12 \
  --with pytest --with fastapi --with "httpx<0.28" --with pyyaml \
  --with numpy --with pydantic --with cryptography \
  pytest tests/law_service/ -q
```

Dashboard / static mount (includes Arabic entry):

```bash
uv run --no-project --python 3.12 \
  --with pytest --with fastapi --with "httpx<0.28" --with pyyaml \
  --with numpy --with pydantic \
  pytest tests/law_service/test_dashboard_api_and_static.py -q
```

`PYTHONPATH=backend` is set via [`pyproject.toml`](pyproject.toml) `[tool.pytest.ini_options]`.

---

## Deployment

### Container image

```bash
docker build -f backend/Dockerfile.law-service -t syria-law-service:latest .
docker run --rm -p 8015:8015 \
  -e LAW_SERVICE_CENTRAL_API_KEY=... \
  -e LAW_SERVICE_GOV_ECONOMY_API_KEY=... \
  syria-law-service:latest
```

Image packages `law_service/`, consumer YAML, and migration SQL. Bind HTTP to `0.0.0.0` (Compose/Dockerfile already do). On PaaS platforms, prefer `$PORT` (see Render note below).

### Render (current production shape)

Repo: `https://github.com/sameraljundi/syria-law-service`  
Service name: `syria-law-service` (Docker from `backend/Dockerfile.law-service`)  
Public URL: https://syrian-legal-ai.onrender.com/ (Render subdomain; rename in Dashboard if you want `syria-law-service.onrender.com`)

**Required env vars (Dashboard → Environment):**

| Variable | Role |
|----------|------|
| `LAW_SERVICE_CENTRAL_API_KEY` | Write plane (`POST /v1/admin/laws`) |
| `LAW_SERVICE_GOV_ECONOMY_API_KEY` | Gov read consumer |
| `POSTGRES_URL` | Keeps changes made through the admin API (see section 4 above) |
| `LAW_SERVICE_DEMO_MODE` | `1` to expose demo identity picker |
| `LAW_SERVICE_DASHBOARD` | `0` to disable dashboard |

Optional: `LAW_SERVICE_GOV_FINANCE_API_KEY`, `LAW_SERVICE_SEMI_GOV_API_KEY`, `LAW_SERVICE_PRIVATE_API_KEY`.

Leave `LAW_SERVICE_STORAGE` unset. The image sets it to `postgres-mirrored`; with `sqlite`, changes made through the admin API are lost at the next restart.

**Where the laws are:** the image carries the published laws from `data/published/`, so nothing has to be pushed after a restart. Render's own disk is wiped at every restart, so changes are kept only in Postgres.

**Deploy flow:**

1. Push to `main` (auto-deploy is enabled on the live service).
2. Wait for deploy live / `GET /health` → `{"status":"ok"}`.
3. Open `/dashboard/` or `/dashboard/ar/`.

### Compose production-like

```bash
docker compose -f docker-compose.law.yml up --build -d
# then push laws at the compose URL with the central key
```

---

## Repository map

```text
backend/
├── Dockerfile.law-service
└── law_service/                 # DDD / hexagonal Module A
config/law_service_consumers.yaml
docs/national_law_service_architecture.md
migrations/
scripts/
├── run_law_dashboard.sh
├── seed_demo_laws.py
├── batch_ingest_raw.py
├── fetch_jard_updates.py
├── push_sqlite_laws_to_http.py
├── build_law_snapshot.py
├── create_signing_key.py
├── sign_law_snapshot.py
├── law_signing.command
└── verify_law_snapshot.py
tests/law_service/
docker-compose.law.yml
```

---

## License / contact

Internal national-law Module A service. See repository owner for deployment credentials and corpus access.
