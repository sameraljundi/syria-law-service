# National Law Service (`national-law-service`)

Independent, LLM-free, stateful legislative authority service (**Module A**) designed to plug into any **Government**, **Semi-Government**, or **Private** AI system as a trusted, read-only source of national legal truth.

**Architecture & Integration Guide:** [`docs/national_law_service_architecture.md`](docs/national_law_service_architecture.md)

---

## Core Capabilities

* **Durable Law & Article Lifecycle State Machine:** `DRAFT` → `SCHEDULED` → `ACTIVE` → `MODIFIED` / `SUSPENDED` → `CANCELLED` / `REPLACED`, with DB-enforced non-overlapping half-open intervals `[effective_from, effective_to)` and norm-hierarchy repeal guards (`Constitution 100 > Parliamentary Law / Legislative Decree 90 > Presidential Decree 80 > Cabinet Resolution 70 > National Regulation 60`).
* **Point-in-Time (`as_of`) Truth:** Reconstructs consolidated laws and exact article versions in force on any historical or current date.
* **Single-Owner Authority & Tiered RBAC:** Only `central_authority` may enact, amend, or transition laws; `gov_ministry`, `semi_gov`, and `private` consumers are strictly read-only with clearance and domain isolation.
* **WORM Hash-Chained Audit Ledger:** Every lifecycle transition is appended to a SHA-256 hash-chained, tamper-evident event log (`UPDATE`/`DELETE` blocked at DB trigger level).
* **Four Plug-In Surfaces Behind One Contract (`NationalLawPort`):**
  1. **REST API (`/v1/laws/*`, `/v1/releases/*`, `/v1/admin/*`)** with OpenAPI 3.1, `ETag` `304`, rate limiting, and `X-Correlation-ID`.
  2. **MCP AI Tool Server** exposing 6 read-only tools (`search_laws`, `get_law_as_of`, `get_article_as_of`, `get_law_history`, `verify_citation`, `check_citation_impacts`).
  3. **Python Consumer SDK** (`HttpNationalLawAdapter` + `NormPrecedenceComposer` for layering Module B Entity Admin Decrees below Module A with automatic `NEEDS_LEGAL_REVIEW` cascade alerts).
  4. **Signed Air-Gapped Snapshot Sync** (`laws.sqlite` + `embeddings.npz` + SHA-256 `release_manifest.json` + detached `Ed25519` signature) via `SnapshotNationalLawAdapter`.

---

## Repository Structure

```text
backend/
├── Dockerfile.law-service            # Standalone container image (:8015)
├── law_service/                      # Modular DDD / Hexagonal package (Module A)
│   ├── domain/                       # Pure stdlib core (FSM, DAG, WORM events, policies, ports)
│   ├── application/                  # CQRS-lite LawCommandService, LawQueryService, CitationImpactService
│   ├── infrastructure/               # Postgres + SQLite persistence & temporal hybrid retrieval
│   ├── distribution/                 # Ed25519 signed air-gapped snapshot builder, verifier & adapter
│   ├── interfaces/                   # FastAPI REST API + 6 read-only MCP tools
│   ├── sdk/                          # HttpNationalLawAdapter, NormPrecedenceComposer, client factory
│   └── requirements.txt
└── orchestrator/
    └── law_service_acl.py            # Reference read-only Anti-Corruption Layer for AI runtimes
config/
└── law_service_consumers.yaml        # Tiered consumer RBAC & rate-limit config
docs/
└── national_law_service_architecture.md
migrations/                           # Postgres DDL (001, 003, 005, 006) + migration runners
scripts/
├── build_law_snapshot.py             # Build air-gapped snapshot bundles, signed or ready to sign
├── create_signing_key.py             # Create a password-protected Ed25519 signing key
├── sign_law_snapshot.py              # Check and sign a finished snapshot bundle
└── verify_law_snapshot.py            # Fail-closed offline snapshot verifier
tests/
└── law_service/                      # Unit, persistence, API, auth, MCP, snapshot & E2E parity tests
docker-compose.law.yml                # Standalone Postgres + Qdrant + national-law-service stack
```

---

## Quick Start

### 1. Run the Test Suite (Zero Setup)
```bash
uv run --no-project --python 3.12 \
  --with pytest --with fastapi --with httpx --with pyyaml \
  --with numpy --with pydantic --with cryptography \
  pytest tests/ -v
```

### 2. Run Locally (SQLite Mode)
```bash
export LAW_SERVICE_CENTRAL_API_KEY="central-secret-key"
export LAW_SERVICE_GOV_ECONOMY_API_KEY="gov-economy-key"
export LAW_SERVICE_SQLITE_PATH="data/national_law_service.sqlite"

PYTHONPATH=backend uv run --no-project --python 3.12 \
  --with fastapi --with uvicorn --with pyyaml --with numpy --with pydantic --with cryptography \
  uvicorn law_service.interfaces.http.app:create_app --factory --port 8015
```
* Health: `http://localhost:8015/health`
* OpenAPI Docs: `http://localhost:8015/docs`

### 3. Run Full Docker Stack (Postgres + Qdrant + Service)
```bash
docker compose -f docker-compose.law.yml up --build -d
```

### 4. Update the Laws on the Live Site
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

### 5. Build & Verify a Signed Air-Gapped Snapshot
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

A build never replaces a release that is already in the output folder, and it refuses a release ID recorded in the
source database. Only `--record-release` records an ID, so releases built with `--public-key` are not in that list yet.
