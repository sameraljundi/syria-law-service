-- Tenant metadata on query audit for governance exports
ALTER TABLE query_audit ADD COLUMN IF NOT EXISTS tenant_id VARCHAR(128);
ALTER TABLE query_audit ADD COLUMN IF NOT EXISTS access_tiers TEXT[];

CREATE INDEX IF NOT EXISTS idx_query_audit_tenant_created
    ON query_audit (tenant_id, created_at DESC);
