"""Tenant-scoped organization settings and immutable audit log persistence.

PostgreSQL is used whenever ``DATABASE_URL`` is configured, always through
:func:`app.db.session.tenant_session` so every statement executes inside a
transaction with ``app.current_org_id`` bound for Row-Level Security. When
``DATABASE_URL`` is unset (offline demo/tests) the same API is served from
process-local in-memory stores. Database failures also degrade cleanly to the
in-memory fallback so governance endpoints never take down a running job.
"""

from __future__ import annotations

import copy
import json
import threading
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.core.config import settings
from app.db.session import database_configured, ensure_org_schema, tenant_session

DEFAULT_ORG_ID = "org_dev_default"

DEFAULT_ORG_SETTINGS: dict[str, Any] = {
    "plan_tier": "free",
    "monthly_audit_limit": 25,
    "audits_used_this_cycle": 0,
    "discrepancy_threshold_inr": 1000000.0,
    "min_sources_per_claim": 1,
    "require_admin_plan_approval": False,
    "brand_name": None,
    "brand_color": "#6366F1",
    "logo_url": None,
    "zero_retention_default": False,
}

UPDATABLE_SETTINGS_FIELDS: tuple[str, ...] = tuple(DEFAULT_ORG_SETTINGS.keys())

_SETTINGS_KEYS: tuple[str, ...] = (
    "org_id",
    "plan_tier",
    "monthly_audit_limit",
    "audits_used_this_cycle",
    "discrepancy_threshold_inr",
    "min_sources_per_claim",
    "require_admin_plan_approval",
    "brand_name",
    "brand_color",
    "logo_url",
    "zero_retention_default",
    "updated_at",
)
_SETTINGS_COLUMNS = ", ".join(_SETTINGS_KEYS)

_LOCK = threading.Lock()
_ORG_SETTINGS: dict[str, dict[str, Any]] = {}
# Append-only: entries are only ever appended, never mutated or removed.
_AUDIT_LOGS: list[dict[str, Any]] = []


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_org_id(org_id: str | None) -> str:
    value = str(org_id or "").strip()
    return value or DEFAULT_ORG_ID


def _default_settings_for(org_id: str) -> dict[str, Any]:
    return {
        "org_id": org_id,
        **copy.deepcopy(DEFAULT_ORG_SETTINGS),
        "updated_at": _now_iso(),
    }


def _coerce_setting_value(key: str, value: Any) -> Any:
    if value is None:
        return None
    if key == "discrepancy_threshold_inr":
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(DEFAULT_ORG_SETTINGS[key])
    if key in {"monthly_audit_limit", "audits_used_this_cycle", "min_sources_per_claim"}:
        return int(value)
    if key in {"require_admin_plan_approval", "zero_retention_default"}:
        return bool(value)
    if key == "plan_tier":
        return str(value)
    return value


def _row_to_settings(row: tuple[Any, ...]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for key, value in zip(_SETTINGS_KEYS, row):
        if key == "updated_at":
            data[key] = value.isoformat() if hasattr(value, "isoformat") else str(value)
        else:
            data[key] = _coerce_setting_value(key, value)
    return data


def _db_get_or_create_settings(org_id: str) -> dict[str, Any]:
    ensure_org_schema()
    with tenant_session(org_id) as conn:
        if conn is None:
            raise RuntimeError("Database session unavailable")
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT {_SETTINGS_COLUMNS} FROM org_settings WHERE org_id = %s",
                (org_id,),
            )
            row = cur.fetchone()
            if row is None:
                cur.execute(
                    "INSERT INTO org_settings (org_id) VALUES (%s) "
                    "ON CONFLICT (org_id) DO NOTHING",
                    (org_id,),
                )
                cur.execute(
                    f"SELECT {_SETTINGS_COLUMNS} FROM org_settings WHERE org_id = %s",
                    (org_id,),
                )
                row = cur.fetchone()
            if row is None:
                raise RuntimeError("Unable to initialize organization settings row")
            return _row_to_settings(row)


def _db_update_settings(org_id: str, allowed: dict[str, Any]) -> dict[str, Any]:
    from psycopg import sql as pg_sql

    ensure_org_schema()
    _db_get_or_create_settings(org_id)
    columns = list(allowed.keys())
    values = [_coerce_setting_value(col, allowed[col]) for col in columns]
    assignments = pg_sql.SQL(", ").join(
        pg_sql.SQL("{} = %s").format(pg_sql.Identifier(col)) for col in columns
    )
    query = pg_sql.SQL(
        f"UPDATE org_settings SET {assignments}, updated_at = now() "
        f"WHERE org_id = %s RETURNING {_SETTINGS_COLUMNS}"
    )
    with tenant_session(org_id) as conn:
        if conn is None:
            raise RuntimeError("Database session unavailable")
        with conn.cursor() as cur:
            cur.execute(query, (*values, org_id))
            row = cur.fetchone()
            if row is None:
                raise RuntimeError("Organization settings row not found")
            return _row_to_settings(row)


def get_org_settings(org_id: str | None) -> dict[str, Any]:
    """Return the full governance settings for an organization."""
    org = normalize_org_id(org_id)
    if database_configured():
        try:
            return _db_get_or_create_settings(org)
        except Exception:
            pass
    with _LOCK:
        if org not in _ORG_SETTINGS:
            _ORG_SETTINGS[org] = _default_settings_for(org)
        return copy.deepcopy(_ORG_SETTINGS[org])


def update_org_settings(
    org_id: str | None,
    updates: dict[str, Any],
    *,
    actor_user_id: str | None = None,
    actor_role: str | None = None,
) -> dict[str, Any]:
    """Persist a partial governance settings update and return the fresh row."""
    org = normalize_org_id(org_id)
    allowed = {
        key: _coerce_setting_value(key, value)
        for key, value in updates.items()
        if key in UPDATABLE_SETTINGS_FIELDS
    }
    if not allowed:
        return get_org_settings(org)

    # Always keep the in-memory mirror current for offline mode / DB fallback.
    with _LOCK:
        current = _ORG_SETTINGS.setdefault(org, _default_settings_for(org))
        current.update(copy.deepcopy(allowed))
        current["updated_at"] = _now_iso()
        memory_updated = copy.deepcopy(current)

    if database_configured():
        try:
            return _db_update_settings(org, allowed)
        except Exception:
            pass
    return memory_updated


def _db_insert_audit_log(entry: dict[str, Any]) -> None:
    ensure_org_schema()
    with tenant_session(entry["org_id"]) as conn:
        if conn is None:
            raise RuntimeError("Database session unavailable")
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO audit_logs (
                    id, org_id, actor_user_id, actor_role, action, resource_id, metadata
                ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING id, created_at
                """,
                (
                    entry["id"],
                    entry["org_id"],
                    entry["actor_user_id"],
                    entry["actor_role"],
                    entry["action"],
                    entry["resource_id"],
                    json.dumps(entry.get("metadata") or {}),
                ),
            )
            row = cur.fetchone()
            if row and row[1] is not None:
                created_at = row[1].isoformat() if hasattr(row[1], "isoformat") else str(row[1])
                entry["created_at"] = created_at


def record_audit_log(
    org_id: str | None,
    actor_user_id: str | None,
    actor_role: str | None,
    action: str,
    resource_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Append an immutable tenant audit event to memory and PostgreSQL."""
    org = normalize_org_id(org_id)
    entry: dict[str, Any] = {
        "id": str(uuid4()),
        "org_id": org,
        "actor_user_id": actor_user_id,
        "actor_role": actor_role,
        "action": str(action),
        "resource_id": str(resource_id) if resource_id is not None else None,
        "metadata": copy.deepcopy(metadata or {}),
        "created_at": _now_iso(),
    }
    # In-memory append-only mirror: keeps offline mode functional and ensures
    # audit events survive a transient database outage for this process.
    with _LOCK:
        _AUDIT_LOGS.append(copy.deepcopy(entry))

    if database_configured():
        try:
            _db_insert_audit_log(entry)
            with _LOCK:
                for stored in reversed(_AUDIT_LOGS):
                    if stored.get("id") == entry["id"]:
                        stored["created_at"] = entry["created_at"]
                        break
        except Exception:
            pass
    return copy.deepcopy(entry)


def _db_list_audit_logs(
    org_id: str, limit: int, action: str | None = None
) -> list[dict[str, Any]]:
    ensure_org_schema()
    with tenant_session(org_id) as conn:
        if conn is None:
            raise RuntimeError("Database session unavailable")
        with conn.cursor() as cur:
            if action:
                cur.execute(
                    """
                    SELECT id, org_id, actor_user_id, actor_role, action,
                           resource_id, metadata, created_at
                    FROM audit_logs
                    WHERE org_id = %s AND action = %s
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (org_id, action, limit),
                )
            else:
                cur.execute(
                    """
                    SELECT id, org_id, actor_user_id, actor_role, action,
                           resource_id, metadata, created_at
                    FROM audit_logs
                    WHERE org_id = %s
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (org_id, limit),
                )
            rows = cur.fetchall()
    logs: list[dict[str, Any]] = []
    for row in rows:
        metadata = row[6] if isinstance(row[6], dict) else (json.loads(row[6]) if row[6] else {})
        logs.append(
            {
                "id": str(row[0]),
                "org_id": row[1],
                "actor_user_id": row[2],
                "actor_role": row[3],
                "action": row[4],
                "resource_id": row[5],
                "metadata": metadata,
                "created_at": row[7].isoformat() if hasattr(row[7], "isoformat") else str(row[7]),
            }
        )
    return logs


def list_audit_logs(
    org_id: str | None,
    limit: int = 100,
    action: str | None = None,
) -> list[dict[str, Any]]:
    """Return immutable audit log entries for one organization, newest first."""
    org = normalize_org_id(org_id)
    safe_limit = max(1, min(int(limit or 100), 500))
    if database_configured():
        try:
            return _db_list_audit_logs(org, safe_limit, action)
        except Exception:
            pass
    with _LOCK:
        entries = [
            copy.deepcopy(entry)
            for entry in _AUDIT_LOGS
            if entry.get("org_id") == org
            and (not action or entry.get("action") == action)
        ]
    entries.reverse()
    return entries[:safe_limit]


def reset_org_store() -> None:
    """Clear the process-local fallback store (tests only)."""
    with _LOCK:
        _ORG_SETTINGS.clear()
        _AUDIT_LOGS.clear()
