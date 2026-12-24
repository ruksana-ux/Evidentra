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

-- Set vector dimension to match the embedding model selected for deployment.
-- Example below uses 1536 dimensions; change if your model emits a different size.
CREATE TABLE IF NOT EXISTS document_chunks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  document_id uuid NOT NULL REFERENCES research_documents(id) ON DELETE CASCADE,
  page_number integer,
  chunk_index integer NOT NULL,
  content text NOT NULL,
  embedding vector(1536),
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now()
);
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

-- Production: enable RLS on every tenant table and create policies using the
-- authenticated user's verified tenant claim. Do not use a client-supplied tenant_id.
