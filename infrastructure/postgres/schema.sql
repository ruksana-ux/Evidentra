CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS research_jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  created_by uuid NOT NULL,
  question text NOT NULL,
  scope text,
  status text NOT NULL DEFAULT 'queued',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- Phase 6: tenant organization scoping. Idempotent migration for existing deployments.
ALTER TABLE research_jobs
  ADD COLUMN IF NOT EXISTS org_id TEXT NOT NULL DEFAULT 'org_dev_default';

CREATE TABLE IF NOT EXISTS research_documents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  research_id uuid REFERENCES research_jobs(id) ON DELETE CASCADE,
  filename text NOT NULL,
  storage_key text NOT NULL,
  mime_type text NOT NULL,
  sha256 text,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- Matches all-MiniLM-L6-v2 (384 dimensions) used by backend/app/services/pdf.py.
CREATE TABLE IF NOT EXISTS document_chunks (
  id bigserial PRIMARY KEY,
  org_id TEXT NOT NULL DEFAULT 'org_dev_default',
  job_id text NOT NULL,
  document_id text NOT NULL,
  source_id text NOT NULL,
  filename text NOT NULL,
  page_number integer NOT NULL,
  paragraph_index integer NOT NULL,
  chunk_index integer NOT NULL,
  char_start integer NOT NULL,
  char_end integer NOT NULL,
  bbox jsonb,
  normalized_bbox jsonb,
  page_width double precision,
  page_height double precision,
  content text NOT NULL,
  embedding vector(384) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS org_id TEXT NOT NULL DEFAULT 'org_dev_default';
ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS bbox jsonb;
ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS normalized_bbox jsonb;
ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS page_width double precision;
ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS page_height double precision;
CREATE INDEX IF NOT EXISTS idx_document_chunks_job_id ON document_chunks (job_id);
CREATE INDEX IF NOT EXISTS idx_document_chunks_org_id ON document_chunks (org_id);
CREATE INDEX IF NOT EXISTS document_chunks_embedding_idx
  ON document_chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS research_evidence (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  research_id uuid NOT NULL REFERENCES research_jobs(id) ON DELETE CASCADE,
  source_type text NOT NULL,
  source_url text,
  document_id uuid REFERENCES research_documents(id),
  page_number integer,
  excerpt text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS research_claims (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  research_id uuid NOT NULL REFERENCES research_jobs(id) ON DELETE CASCADE,
  claim_text text NOT NULL,
  verification_status text NOT NULL CHECK (verification_status IN ('SUPPORTED','CONFLICTING','UNVERIFIED')),
  explanation text,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- Phase 6: per-organization governance settings and custom verification policies.
CREATE TABLE IF NOT EXISTS org_settings (
  org_id TEXT PRIMARY KEY,
  plan_tier TEXT NOT NULL DEFAULT 'free',
  monthly_audit_limit INTEGER NOT NULL DEFAULT 25,
  audits_used_this_cycle INTEGER NOT NULL DEFAULT 0,
  discrepancy_threshold_inr NUMERIC NOT NULL DEFAULT 1000000,
  min_sources_per_claim INTEGER NOT NULL DEFAULT 1,
  require_admin_plan_approval BOOLEAN NOT NULL DEFAULT FALSE,
  brand_name TEXT,
  brand_color TEXT DEFAULT '#6366F1',
  logo_url TEXT,
  zero_retention_default BOOLEAN NOT NULL DEFAULT FALSE,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Phase 6: append-only immutable tenant audit log.
CREATE TABLE IF NOT EXISTS audit_logs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id TEXT NOT NULL,
  actor_user_id TEXT,
  actor_role TEXT,
  action TEXT NOT NULL,
  resource_id TEXT,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_org_settings_org_id ON org_settings (org_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_org_created ON audit_logs (org_id, created_at DESC);

-- ---------------------------------------------------------------------------
-- PostgreSQL Row-Level Security (tenant isolation)
-- Every tenant table is scoped by the transaction-local GUC
-- ``app.current_org_id`` (set via tenant_session / set_config(..., true),
-- the parameterized equivalent of ``SET LOCAL app.current_org_id = ...``).
-- ---------------------------------------------------------------------------
ALTER TABLE org_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE org_settings FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS org_isolation_org_settings ON org_settings;
CREATE POLICY org_isolation_org_settings ON org_settings
  USING (org_id = current_setting('app.current_org_id', true))
  WITH CHECK (org_id = current_setting('app.current_org_id', true));

ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_logs FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS org_isolation_audit_logs ON audit_logs;
CREATE POLICY org_isolation_audit_logs ON audit_logs
  USING (org_id = current_setting('app.current_org_id', true))
  WITH CHECK (org_id = current_setting('app.current_org_id', true));

DO $$
BEGIN
  IF to_regclass('research_jobs') IS NOT NULL THEN
    EXECUTE 'ALTER TABLE research_jobs ENABLE ROW LEVEL SECURITY';
    EXECUTE 'ALTER TABLE research_jobs FORCE ROW LEVEL SECURITY';
    EXECUTE 'DROP POLICY IF EXISTS org_isolation_research_jobs ON research_jobs';
    EXECUTE 'CREATE POLICY org_isolation_research_jobs ON research_jobs USING (org_id = current_setting(''app.current_org_id'', true)) WITH CHECK (org_id = current_setting(''app.current_org_id'', true))';
  END IF;

  IF to_regclass('document_chunks') IS NOT NULL THEN
    EXECUTE 'ALTER TABLE document_chunks ENABLE ROW LEVEL SECURITY';
    EXECUTE 'ALTER TABLE document_chunks FORCE ROW LEVEL SECURITY';
    EXECUTE 'DROP POLICY IF EXISTS org_isolation_document_chunks ON document_chunks';
    EXECUTE 'CREATE POLICY org_isolation_document_chunks ON document_chunks USING (org_id = current_setting(''app.current_org_id'', true)) WITH CHECK (org_id = current_setting(''app.current_org_id'', true))';
  END IF;
END $$;

-- Immutability guard: audit log rows can be inserted and read, never altered
-- or removed, even by an application role with UPDATE/DELETE privileges.
CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'audit_logs is append-only and immutable';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_logs_immutable ON audit_logs;
CREATE TRIGGER audit_logs_immutable
  BEFORE UPDATE OR DELETE ON audit_logs
  FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation();
