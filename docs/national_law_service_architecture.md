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

## Unconfirmed Repeals (`repeal_notice`)

The corpus import records evidence of repeals but never changes a law's status, because only the Central Legal Authority can confirm a repeal. While a law is recorded as in force on the requested date, `repeal_notice` is set when either of these holds:

- another law in the record is linked as repealing or superseding it, the link is still marked unconfirmed, and it had taken effect by that date (`possible_repealing_law_ids`)
- the page the law was taken from says it is not in force (`source_says_not_in_force`)

The field appears on law, search, catalog and citation results. A citation that would otherwise be `aligned` keeps that status but returns `needs_legal_review: true`. If the caller may not read a repealing law, the notice still appears without that law's ID. The single-article response (`/v1/laws/{id}/articles/{n}`) does not carry the notice.

---

## Finding a Law by Its Number

A number and year do not identify a law: a law, a legislative decree and a presidential decree can all carry number 48 of 1972. Only the full ID (`LAW-48-1972`) is unique, so consumers should store and cite the ID. When a caller passes a name instead of an ID:

- a name that states its kind (`القانون رقم 48 لعام 1972`, `المرسوم التشريعي رقم 48 لعام 1972`) finds only a law of that kind, and is not found if the record has none
- a name that fits several laws (`48 لعام 1972`, or `المرسوم رقم 13 لعام 2006` when both kinds of decree exist) is not guessed: the API answers `409` with `error_type: AmbiguousLawNameError` and lists the IDs, the Python SDK raises `AmbiguousLawNameError`, and the MCP tools return the same message as an error
- search returns every law that a cited number fits. Many legislative decrees are called laws (`القانون المدني رقم 84 لعام 1949`), so a search for a law also returns the legislative decree when the citation includes a name, or when the record has no law with that number

A URL path cannot carry a slash, so over the API `48/1972` is not found; write `48 لعام 1972` or use the ID.

The `law_aliases` table keeps one law per name, so it cannot show that a number is shared. Code that reads a snapshot's SQLite file directly should look numbers up in `laws`, not in `law_aliases`.
