"""Tenant-scoped database session helpers and persistence stores (Phase 6)."""

from app.db.session import (
    database_configured,
    ensure_org_schema,
    set_org_context,
    tenant_session,
)
from app.db.store import (
    DEFAULT_ORG_ID,
    DEFAULT_ORG_SETTINGS,
    UPDATABLE_SETTINGS_FIELDS,
    get_org_settings,
    list_audit_logs,
    normalize_org_id,
    record_audit_log,
    reset_org_store,
    update_org_settings,
)

__all__ = [
    "DEFAULT_ORG_ID",
    "DEFAULT_ORG_SETTINGS",
    "UPDATABLE_SETTINGS_FIELDS",
    "database_configured",
    "ensure_org_schema",
    "get_org_settings",
    "list_audit_logs",
    "normalize_org_id",
    "record_audit_log",
    "reset_org_store",
    "set_org_context",
    "tenant_session",
    "update_org_settings",
]
