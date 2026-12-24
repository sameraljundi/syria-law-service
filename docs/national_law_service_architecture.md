# National Law Service (`national-law-service`) Architecture

## 1. Segregation Principle: Module A vs. Module B

`national-law-service` (**Module A**) is an independent, LLM-free, stateful legislative truth service. Any Government Ministry, Semi-Governmental Enterprise, or Private Sector AI system plugs into it as a **read-only legal authority** via one contract (`NationalLawPort`).

| Layer | Owner | Norm Ranks | Write Authority | Plug-In Contract |
| :--- | :--- | :---: | :--- | :--- |
| **Module A (`backend/law_service/`)** | Central Legal Authority (Official Gazette / MoJ) | `100` (Constitution) → `90` (Parliamentary Laws & Legislative Decrees) → `80` (Presidential Decrees) → `70` (Cabinet Resolutions) → `60` (National Regulations) | Central Legal Authority **only** | `NationalLawPort` via **REST API**, **MCP Tools**, **Python SDK**, or **Ed25519 Signed Offline Snapshot** |
| **Module B (Entity / Ministry Layer)** | Individual Ministry / Entity (`EntityDecreePort`) | `50` (Ministerial Decisions) → `30` (Internal Circulars / Admin Orders) | That Entity only | Links to Module A by immutable `CitationRef` (`legal_basis`), never overrides State Law |
| **AI Runtime (`backend/orchestrator/`)** | Platform / Entity AI Team | — | Read-only consumer | Queries Module A via `law_service_acl.py` + Module B via `NormPrecedenceComposer` |

---

## 2. Hexagonal / DDD Package Layout

```text
backend/law_service/
├── domain/          # Pure Python stdlib-only core (Law, ArticleVersion, FSM, DAG, WORM events, Policies, Ports)
├── application/     # CQRS-lite LawCommandService (write) + LawQueryService & CitationImpactService (read)
├── infrastructure/  # Postgres (DATERANGE GiST + FTS) & SQLite (FTS5 + WORM triggers) + Qdrant / NumPy vectors
├── distribution/    # Ed25519 Signed Snapshot Builder, Fail-Closed Verifier & SnapshotNationalLawAdapter
├── interfaces/      # FastAPI REST (/v1/laws/*, /v1/admin/*, /v1/releases/*) & 6 Read-Only MCP Tools
└── sdk/             # HttpNationalLawAdapter, NormPrecedenceComposer, and env-switchable client factory
```

---

## 3. Consumer Integration Modes

| Consumer Tier | Auth / Transport | Clearance Ceiling | Write Access | Recommended Plug-In Mode |
| :--- | :--- | :---: | :---: | :--- |
| **Central Legal Authority** | mTLS / API Key (`central_authority`) | `40` (`SOVEREIGN_AUTHORITY`) | Enact, Amend, Suspend, Repeal, Replace | `POST /v1/admin/laws*` + `scripts/build_law_snapshot.py` |
| **Government Ministries (Connected)** | Private Gov Intranet + API Key (`gov_ministry`) | `30` (`GOV_INTERNAL`) | **403 Forbidden** (Read-Only) | `HttpNationalLawAdapter` or `McpLawServer` |
| **Government Ministries (Air-Gapped)** | Offline Signed Bundle (`Ed25519` + `SHA-256`) | `30` (`GOV_INTERNAL`) | **Forbidden** (Read-Only) | `SnapshotNationalLawAdapter` + `scripts/verify_law_snapshot.py` |
| **Semi-Government Entities** | PrivateLink / VPN + API Key (`semi_gov`) | `20` (`SEMI_GOV_RESTRICTED`) | **403 Forbidden** (Read-Only) | `HttpNationalLawAdapter` / MCP / Offline Snapshot |
| **Private / Legal Tech** | API Gateway + API Key (`private`) | `10` (`PUBLIC`) | **403 Forbidden** (Read-Only) | `HttpNationalLawAdapter` (`ETag` + rate-limited) |

---

## 4. Cascade Impact Detection (Module B → Module A)

When Parliament passes a Law or the President signs a Decree (`مرسوم`) amending or repealing an article:
1. Central Legal Authority commits the transition in Module A (`LawCommandService`), closing the old `ArticleVersion.effective_to` and recording an immutable hash-chained `LifecycleEvent`.
2. Entity Modules poll `GET /v1/releases/changes?since_seq=N&entity_id=<ministry>` (or import a new signed offline snapshot).
3. `NormPrecedenceComposer` batch-verifies every active Entity Admin Decree's `legal_basis` anchors via `POST /v1/laws/check-impacts` (`check_citation_impacts`).
4. Any Admin Decree anchored to an amended, suspended, or repealed superior norm is flagged `NEEDS_LEGAL_REVIEW` with the exact `affecting_law_id` and `effective_change_date` so the AI never cites a stale ministerial order over active State Law.

---

## 5. Reading Dates and Links from the National Corpus

These rules hold for every law. A consumer, such as the pilot, must not guess a different one.

### Start and end dates

| Field | Meaning |
| :--- | :--- |
| `effective_from` | The **first day** the law applies. |
| `effective_to` | The **first day the law no longer applies**. It is not the last day of the law. `null` means no end is known. |

A law applies on day `d` when `effective_from <= d < effective_to`.

Example: Legislative Decree 41/1980 says "until 31 December 1981", so `effective_to` is `1982-01-01`. To show the last day to a reader, subtract one day.

When a later law extends a law, `effective_to` of the extended law moves to the new end, and `extended_by:<law id>` is added to its keywords. The record holds one start and one end, so it cannot show a gap between the old end and the day the extension was issued.

### Where the start date comes from

The keyword `start_date:in_force` means the law's own text states the start date. Without it, `effective_from` is the issue or publication date, and a consumer must warn the reader that the real start may be later.

### Links between laws

Links made by the import carry a note with the word `unconfirmed`. They come from the wording of the law and no person has confirmed them. They never change the status of a law.

| Type | Meaning |
| :--- | :--- |
| `repeals` | The text repeals the **whole** target law. |
| `amends` | The text changes, adds, or repeals **part** of the target law, or extends it. `target_articles` lists the articles that the text names. |
| `refers_to` | The text only cites the target law. It is no reason for a warning. |

### Check before a new import is accepted

`scripts/batch_ingest_raw.py` writes `content_review` in its report. It lists the laws whose highest article number is much larger than their article count, and the laws that hold fewer articles or words than in the previous database. A person reads this list before the new version is accepted.
