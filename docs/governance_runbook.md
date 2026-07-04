# Governance runbook — Syrian Legal AI orchestrator

## Audit retention

- `query_audit`: user_id, query_hash, source doc IDs, correlation_id, timestamp
- `query_misses`: low-confidence queries for weekly alias review
- `query_feedback`: thumbs up/down from UI

Retain 90 days in production; export monthly for compliance review.

## Refusal policy

When `confidence == low`, the API returns an explicit refusal envelope with `warnings: ["insufficient_sources"]`. Do not override without human review.

## Feedback review

Weekly: export `query_feedback` negatives; triage with legal reviewers.

## Alias updates

Run `python3 scripts/weekly_alias_suggestions.py` after journey failures; add aliases to `legislation_master.json` and re-ingest.

## Access control

Set `tenant_id` in `OrchestratorRequest.metadata` to filter `payload.access_tier` in Qdrant (when internal guides exist).

See also `docs/governance/tenant_onboarding.md`, `docs/governance/audit_review.md`, and `docs/governance/incident_playbooks.md`.

## Incident response

- Qdrant down: PG FTS + `data/static_faq.json` degraded mode
- Ollama down: HTTP 503 with `Retry-After: 60`
- Rate limit: 429 per user_id or IP
