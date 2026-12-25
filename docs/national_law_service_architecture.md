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

### Warnings about a text

These keywords tell a consumer to open the source before it cites a text. None of them changes the status of a law.

| Keyword | Meaning |
|---|---|
| `quoted_articles`, `quoted_article:11` | The law amends another law and quotes its article 11. The stored article 11 is text of the amended law. Never cite it as an article of this law. If the law has its own article with the same number, both texts are in the stored article. |
| `text_from_scan` | The text was read from a scan by a program, so a digit or a word can be wrong. |
| `scan_text_doubtful` | The number or year in the scanned text differs from the title. Check the original before using it. A date in such a text is not used as the start date when its year is wrong. |
| `id_corrected_from:PRES-DEC-10-2023` | The title held a misread number. The law has the number from the archive's file name, and this was its earlier ID. |
| `wrong_source_text:LEG-DECREE-27-2016` | The source page shows the text of another law. The text is not stored, and the law is also marked `missing_body`. |
| `same_text_as:PRES-DEC-2-2022` | Another law ID holds the same text. |
| `broken_letters`, `broken_letters_article:20` | The PDF lost letters in at least one line of article 20. |

### Where the text comes from

The parliament PDFs are prints of the parliament web pages, and printing lost letters. When the saved HTML page of a law holds its text, the import reads the page. The PDF stays the registered source.

| Keyword | Meaning |
|---|---|
| `source_file:`, `source_sha256:` | The PDF or text file that the law is registered from. |
| `text_source:html` | The text was read from the saved HTML page. Without it, the text comes from `source_file`. |
| `text_source_file:`, `text_source_sha256:` | The HTML page and its SHA-256. |

The pages declare `charset=windows-1256` but are saved as UTF-8. The import reads UTF-8 only and reports any other page as an error. Clause numbers that a browser draws for a list are written into the text, and the cells of a table row are separated by a tab.

### Corrected law IDs

Three decrees had a misread number or year in their ID. They were corrected in the sixth import:

| Earlier ID | Correct ID |
|---|---|
| `PRES-DEC-10-2023` | `PRES-DEC-104-2026` |
| `PRES-DEC-176-2022` | `PRES-DEC-164-2026` |
| `PRES-DEC-165-2016` | `PRES-DEC-165-2026` |

- Every later import and release must keep the keyword `id_corrected_from:<earlier ID>` on these laws, so that a consumer can trace an old audit entry.
- If the real decree 10/2023, 176/2022 or 165/2016 is ever added, tell the consumers before the release. It would take an ID that once named another text.
- Tell the consumers before any other law ID changes.

### Check before a new import is accepted

`scripts/batch_ingest_raw.py` writes `content_review` in its report. It lists the laws whose highest article number is much larger than their article count, and the laws that hold fewer articles or words than in the previous database. A person reads this list before the new version is accepted.

### A new import continues the event log

An installation refuses a release whose `ledger_tip_seq` is lower than that of the release it has loaded. The import reads all sources again, so it must not start a new log: after two duplicate laws are merged, a new log would be shorter than the old one.

`scripts/batch_ingest_raw.py` therefore starts from the database named by `--sqlite-db`. It keeps every event in it unchanged and adds one event for each law that it reads differently:

| Change | `event_type` | `metadata` |
|---|---|---|
| New law | `law_created` | empty |
| Corrected record | `law_created`, with `from_status` set | `record_change: corrected`, the changed fields and links, and the hash of each changed article before and after |
| Withdrawn record, such as a duplicate or a misread ID | `law_cancelled` | `record_change: withdrawn`, and `replaced_by` when another ID took its place |

- `record_change` means that the record was corrected. It is not a legal act: an article keeps version 1, and the law keeps its status. The import uses the existing event types because older readers refuse a log with a type they do not know.
- The log holds the hash of a replaced text, not the text. The text is in the earlier release and in the `.bak` file.
- Keep every signed release that was handed out, and never use a `release_id` twice. A corrected article keeps version 1, so only the earlier release proves which wording someone saw.
- An import that reads the same laws again adds nothing and leaves the database as it is.
- A law that a person entered or changed is never overwritten, and a law that a kept link names is never withdrawn. The report lists such a law under `history.held_back` when the import reads it differently. A link that a person made always stays.
- A new link that would make a circle with the kept links is left out and listed under `history.links_left_out`.
- The lookup table of names is rebuilt from the laws each time. It adds no event.
- If someone changes the database while the import runs, the import stops and does not replace it.
- Always start from the version of the last release. Two versions that both start from the same older one have different logs, and an installation that loaded the first can refuse the second.
- `--limit` cannot replace an existing database, and `--postgres-url` accepts only a database without events.

---

## 6. Unconfirmed Repeals (`repeal_notice`)

The corpus import records evidence of repeals but never changes a law's status, because only the Central Legal Authority can confirm a repeal. While a law is recorded as in force on the requested date, `repeal_notice` is set when either of these holds:

- another law in the record is linked as repealing or superseding it, the link is still marked unconfirmed, and it had taken effect by that date (`possible_repealing_law_ids`)
- the page the law was taken from says it is not in force (`source_says_not_in_force`)

The field appears on law, search, catalog and citation results. A citation that would otherwise be `aligned` keeps that status but returns `needs_legal_review: true`. If the caller may not read a repealing law, the notice still appears without that law's ID. The single-article response (`/v1/laws/{id}/articles/{n}`) does not carry the notice.

---

## 7. Finding a Law by Its Number

A number and year do not identify a law: a law, a legislative decree and a presidential decree can all carry number 48 of 1972. Only the full ID (`LAW-48-1972`) is unique, so consumers should store and cite the ID. When a caller passes a name instead of an ID:

- a name that states its kind (`القانون رقم 48 لعام 1972`, `المرسوم التشريعي رقم 48 لعام 1972`) finds only a law of that kind, and is not found if the record has none
- a name that fits several laws (`48 لعام 1972`, or `المرسوم رقم 13 لعام 2006` when both kinds of decree exist) is not guessed: the API answers `409` with `error_type: AmbiguousLawNameError` and lists the IDs, the Python SDK raises `AmbiguousLawNameError`, and the MCP tools return the same message as an error
- search returns every law that a cited number fits. Many legislative decrees are called laws (`القانون المدني رقم 84 لعام 1949`), so a search for a law also returns the legislative decree when the citation includes a name, or when the record has no law with that number

A URL path cannot carry a slash, so over the API `48/1972` is not found; write `48 لعام 1972` or use the ID.

The `law_aliases` table keeps one law per name, so it cannot show that a number is shared. Code that reads a snapshot's SQLite file directly should look numbers up in `laws`, not in `law_aliases`.
