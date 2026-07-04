# Tenant onboarding

## Request metadata

Pass tenant scope on every orchestrator query:

```json
{
  "query": "...",
  "metadata": {
    "tenant_id": "acme-corp",
    "access_tiers": ["public", "acme-corp"]
  }
}
```

If `access_tiers` is omitted, `tenant_id` resolves from [`config/tenant_access.yaml`](../../config/tenant_access.yaml) when present, otherwise defaults to `["public", "<tenant_id>"]` via [`access_tiers_from_metadata`](../../backend/tools/rag_search.py).

## Prometheus cardinality

Keep `METRICS_TENANT_LABEL=0` in production until fewer than ~20 active tenants. Enable per-tenant histogram labels only when cardinality is understood; otherwise aggregate rare tenants into `other`.

## Corpus scope

- **Public tier**: sovereign legal nodes and business guides tagged `access_tier: public`
- **Tenant tier**: internal guides or memos tagged with the tenant id (ingest must set `payload.access_tier`)

## Verification

Run after ingest:

```bash
python3 scripts/tenant_access_check.py --tenant acme-corp --query "registration steps"
```

## Audit

`query_audit` stores `tenant_id` and `access_tiers` (migration `004_audit_tenant.sql`) for monthly review.
