"""PostgreSQL tenant session helpers with transaction-local RLS context.

Every tenant-scoped query runs inside :func:`tenant_session`, which opens a
transaction and binds ``app.current_org_id`` locally (the parameterized
equivalent of ``SET LOCAL app.current_org_id = :org_id``). Row-Level Security
policies compare ``org_id`` against that GUC, so a query can never read or
write another tenant's rows even if application filters are forgotten.

When ``DATABASE_URL`` is unset (offline demo/tests) the helpers degrade cleanly:
``tenant_session`` yields ``None`` and callers use in-memory stores.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

from app.core.config import settings

_SCHEMA_LOCK = threading.Lock()
_SCHEMA_READY = False
_SCHEMA_FAILED_AT: float | None = None
_SCHEMA_RETRY_SECONDS = 30.0


def database_configured() -> bool:
    """Return True when a PostgreSQL connection string is configured."""
    return bool((settings.database_url or "").strip())


def set_org_context(cur: Any, org_id: str) -> None:
    """Bind the transaction-local tenant GUC used by RLS policies.

    Executes ``SELECT set_config('app.current_org_id', %s, true)`` which is the
    parameterized, injection-safe equivalent of::

        SET LOCAL app.current_org_id = '<org_id>';

    The third argument (``is_local=true``) scopes the setting to the current
    transaction, so pooled connections never leak tenant context.
    """
    cur.execute(
        "SELECT set_config('app.current_org_id', %s, true)",
        (str(org_id or ""),),
    )


@contextmanager
def tenant_session(org_id: str) -> Iterator[Any | None]:
    """Yield a transaction-scoped PostgreSQL connection for ``org_id``.

    Yields ``None`` when ``DATABASE_URL`` is unset so callers can fall back to
    their in-memory store without branching on configuration.
    """
    if not database_configured():
        yield None
        return

    import psycopg

    conn = psycopg.connect(settings.database_url, connect_timeout=3)
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                set_org_context(cur, org_id)
            yield conn
    finally:
        conn.close()


_SCHEMA_STATEMENTS: list[str] = [
    # Idempotent tenant column migrations on existing tables.
    "ALTER TABLE IF EXISTS research_jobs ADD COLUMN IF NOT EXISTS org_id TEXT NOT NULL DEFAULT 'org_dev_default'",
    "ALTER TABLE IF EXISTS document_chunks ADD COLUMN IF NOT EXISTS org_id TEXT NOT NULL DEFAULT 'org_dev_default'",
    """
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
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_logs (
      id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      org_id TEXT NOT NULL,
      actor_user_id TEXT,
      actor_role TEXT,
      action TEXT NOT NULL,
      resource_id TEXT,
      metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
      created_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_org_settings_org_id ON org_settings (org_id)",
    "CREATE INDEX IF NOT EXISTS idx_audit_logs_org_created ON audit_logs (org_id, created_at DESC)",
    # org_settings RLS
    "ALTER TABLE org_settings ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE org_settings FORCE ROW LEVEL SECURITY",
    "DROP POLICY IF EXISTS org_isolation_org_settings ON org_settings",
    "CREATE POLICY org_isolation_org_settings ON org_settings USING (org_id = current_setting('app.current_org_id', true)) WITH CHECK (org_id = current_setting('app.current_org_id', true))",
    # audit_logs RLS
    "ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE audit_logs FORCE ROW LEVEL SECURITY",
    "DROP POLICY IF EXISTS org_isolation_audit_logs ON audit_logs",
    "CREATE POLICY org_isolation_audit_logs ON audit_logs USING (org_id = current_setting('app.current_org_id', true)) WITH CHECK (org_id = current_setting('app.current_org_id', true))",
    # RLS for pre-existing tenant tables (only when present).
    """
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
    """,
    # Append-only immutability trigger on audit_logs.
    """
    CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
    RETURNS trigger AS $$
    BEGIN
      RAISE EXCEPTION 'audit_logs is append-only and immutable';
    END;
    $$ LANGUAGE plpgsql
    """,
    "DROP TRIGGER IF EXISTS audit_logs_immutable ON audit_logs",
    "CREATE TRIGGER audit_logs_immutable BEFORE UPDATE OR DELETE ON audit_logs FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation()",
]


def ensure_org_schema(force: bool = False) -> bool:
    """Idempotently apply Phase 6 tenant/RLS/audit schema migrations.

    Returns False when no database is configured. Raises on connection/SQL
    failure so callers can fall back to in-memory persistence; failures are
    cached for a short cooldown so a degraded database never adds latency to
    every request.
    """
    global _SCHEMA_READY, _SCHEMA_FAILED_AT

    if not database_configured():
        return False

    now = time.monotonic()
    with _SCHEMA_LOCK:
        if _SCHEMA_READY and not force:
            return True
        if (
            not force
            and _SCHEMA_FAILED_AT is not None
            and (now - _SCHEMA_FAILED_AT) < _SCHEMA_RETRY_SECONDS
        ):
            raise RuntimeError("Organization schema migration is temporarily unavailable")

        try:
            import psycopg

            conn = psycopg.connect(settings.database_url, connect_timeout=3)
            try:
                with conn.cursor() as cur:
                    for statement in _SCHEMA_STATEMENTS:
                        cur.execute(statement)
                conn.commit()
            finally:
                conn.close()
        except Exception:
            _SCHEMA_READY = False
            _SCHEMA_FAILED_AT = time.monotonic()
            raise

        _SCHEMA_READY = True
        _SCHEMA_FAILED_AT = None
        return True


def reset_schema_cache() -> None:
    """Reset migration cache (used by tests)."""
    global _SCHEMA_READY, _SCHEMA_FAILED_AT
    with _SCHEMA_LOCK:
        _SCHEMA_READY = False
        _SCHEMA_FAILED_AT = None
