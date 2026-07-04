# Monthly audit review

## Tables

| Table | Purpose |
|-------|---------|
| `query_audit` | Every query: hash, intent, source doc IDs, tenant |
| `query_misses` | Low-confidence refusals |
| `query_feedback` | Thumbs up/down from UI |

## Export

```bash
python3 scripts/export_audit_monthly.py --from 2026-06-01 --to 2026-06-30 --format csv
```

Outputs under `exports/audit_YYYY-MM.csv` (or `.json`).

## Checklist

1. Export prior month audit + misses + negative feedback (`scripts/export_audit_monthly.py`)
2. Summarize refinement stop reasons:
   ```bash
   python3 scripts/analyze_refinement_stops.py test_results.json --out exports/refinement_stops.csv
   ```
   Review `stop_reason`, `retrieval_profile`, and `graph_facts_count` columns.
3. Sample 20 queries per intent class; verify source doc IDs are on-corpus
4. Triage `query_misses` with legal reviewers; add aliases to `legislation_master.json` where needed
5. Run `scripts/weekly_alias_suggestions.py` on journey failures
6. Run live retrieval label eval when corpus changed (see [operations/runbook.md](../operations/runbook.md))
7. Confirm retention policy (90 days) and purge older rows if required
8. File summary in compliance tracker

Full monthly cadence: [operations/runbook.md](../operations/runbook.md).

## Red flags

- Spike in `query_misses` for one tenant
- Repeated `source_doc_ids` empty for law-ref queries (PG sync or ETL gap)
- Negative feedback cluster on same query pattern
