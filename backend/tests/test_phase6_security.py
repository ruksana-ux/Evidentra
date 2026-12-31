import asyncio
from pathlib import Path

import fitz
import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app import auth as auth_module
from app.agents.nodes import verifier_node
from app.core.config import settings
from app.db.session import set_org_context, tenant_session
from app.db.store import (
    DEFAULT_ORG_ID,
    DEFAULT_ORG_SETTINGS,
    get_org_settings,
    list_audit_logs,
    record_audit_log,
    reset_org_store,
    update_org_settings,
)
from app.main import DOCUMENT_META, DOCUMENT_STORE, EVENT_OFFSETS, JOBS, app
from app.services.events import event_broker
from app.services.math_verifier import apply_math_cross_check, cross_check_claim
from app.services.verifier import score_claim_entailment


@pytest.fixture(autouse=True)
def reset_phase6_state():
    JOBS.clear()
    DOCUMENT_STORE.clear()
    DOCUMENT_META.clear()
    EVENT_OFFSETS.clear()
    event_broker.clear()
    reset_org_store()
    yield
    JOBS.clear()
    DOCUMENT_STORE.clear()
    DOCUMENT_META.clear()
    EVENT_OFFSETS.clear()
    event_broker.clear()
    reset_org_store()


def _headers(role: str, org_id: str = "org_test", user_id: str | None = None) -> dict[str, str]:
    return {
        "X-Org-Id": org_id,
        "X-User-Id": user_id or f"{role.replace(':', '_')}_user",
        "X-Dev-Role": role,
    }


ANALYST = _headers("org:analyst")
ADMIN = _headers("org:admin")
VIEWER = _headers("org:viewer")


async def _wait_for_status(
    client: AsyncClient,
    job_id: str,
    target: str,
    headers: dict[str, str],
    timeout: float = 5.0,
):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        resp = await client.get(f"/api/jobs/{job_id}", headers=headers)
        if resp.status_code == 200 and resp.json()["status"] == target:
            return resp.json()
        await asyncio.sleep(0.02)
    raise AssertionError(f"Job {job_id} did not reach status {target!r} in time")


async def _create_job(client: AsyncClient, headers: dict[str, str] = ANALYST) -> str:
    resp = await client.post(
        "/api/research",
        headers=headers,
        json={
            "question": "What are the EMD and performance guarantee requirements?",
            "scope": "India",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["research_id"]


def _make_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Test evidence document for RBAC upload checks.")
    data = doc.tobytes()
    doc.close()
    return data


# ---------------------------------------------------------------------------
# 3-tier Clerk RBAC
# ---------------------------------------------------------------------------


def test_viewer_is_read_only_and_cannot_mutate():
    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            job_id = await _create_job(client, ANALYST)
            await _wait_for_status(client, job_id, "awaiting_approval", ANALYST)

            # Viewer mutations are all forbidden.
            assert (
                await client.post(
                    "/api/research",
                    headers=VIEWER,
                    json={
                        "question": "Viewer should not be able to create a research run.",
                        "scope": "India",
                    },
                )
            ).status_code == 403
            assert (
                await client.post(
                    "/api/documents",
                    headers=VIEWER,
                    files={"file": ("evidence.pdf", b"%PDF-1.4", "application/pdf")},
                )
            ).status_code == 403
            assert (
                await client.post(
                    f"/api/research/{job_id}/approve",
                    headers=VIEWER,
                    json={"approved": True, "sub_questions": [], "constraints": []},
                )
            ).status_code == 403
            assert (
                await client.post(
                    f"/api/jobs/{job_id}/translate",
                    headers=VIEWER,
                    json={"target_language": "hi"},
                )
            ).status_code == 403
            assert (
                await client.post(f"/api/jobs/{job_id}/cancel", headers=VIEWER)
            ).status_code == 403
            assert (
                await client.put(
                    "/api/org/settings",
                    headers=VIEWER,
                    json={"min_sources_per_claim": 2},
                )
            ).status_code == 403
            assert (
                await client.delete(f"/api/jobs/{job_id}", headers=VIEWER)
            ).status_code == 403
            assert (
                await client.delete(f"/api/jobs/{job_id}/share", headers=VIEWER)
            ).status_code == 403

            # Viewer reads succeed.
            job_resp = await client.get(f"/api/jobs/{job_id}", headers=VIEWER)
            assert job_resp.status_code == 200
            assert job_resp.json()["id"] == job_id
            assert job_resp.json()["org_id"] == "org_test"

            settings_resp = await client.get("/api/org/settings", headers=VIEWER)
            assert settings_resp.status_code == 200
            assert settings_resp.json()["org_id"] == "org_test"

            logs_resp = await client.get("/api/org/audit-logs", headers=VIEWER)
            assert logs_resp.status_code == 200
            assert logs_resp.json()["org_id"] == "org_test"
            assert any(log["action"] == "job.created" for log in logs_resp.json()["logs"])

            # Cancel the still-awaiting job as analyst to clean up the task.
            await client.post(f"/api/jobs/{job_id}/cancel", headers=ANALYST)

    asyncio.run(_run())


def test_analyst_can_run_but_admin_endpoints_return_403(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))

    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Analyst can upload PDFs and create runs.
            upload = await client.post(
                "/api/documents",
                headers=ANALYST,
                files={"file": ("evidence.pdf", _make_pdf_bytes(), "application/pdf")},
            )
            assert upload.status_code == 200, upload.text

            job_id = await _create_job(client, ANALYST)
            await _wait_for_status(client, job_id, "awaiting_approval", ANALYST)

            # Analyst can approve/share/translate.
            approve = await client.post(
                f"/api/research/{job_id}/approve",
                headers=ANALYST,
                json={"approved": True, "sub_questions": [], "constraints": []},
            )
            assert approve.status_code == 200
            completed = await _wait_for_status(client, job_id, "completed", ANALYST)
            assert completed["verification_hash"]

            share = await client.post(f"/api/jobs/{job_id}/share", headers=ANALYST)
            assert share.status_code == 200
            assert share.json()["shared"] is True

            translate = await client.post(
                f"/api/jobs/{job_id}/translate",
                headers=ANALYST,
                json={"target_language": "hi"},
            )
            assert translate.status_code == 200

            # Analyst is forbidden from admin-only endpoints.
            assert (
                await client.delete(f"/api/jobs/{job_id}", headers=ANALYST)
            ).status_code == 403
            assert (
                await client.put(
                    "/api/org/settings",
                    headers=ANALYST,
                    json={"min_sources_per_claim": 3},
                )
            ).status_code == 403
            assert (
                await client.delete(f"/api/jobs/{job_id}/share", headers=ANALYST)
            ).status_code == 403

            # Job still exists after forbidden deletes.
            assert (await client.get(f"/api/jobs/{job_id}", headers=ANALYST)).status_code == 200

            # Admin can revoke share, update settings, and delete.
            revoke = await client.delete(f"/api/jobs/{job_id}/share", headers=ADMIN)
            assert revoke.status_code == 200
            assert revoke.json()["shared"] is False

            put = await client.put(
                "/api/org/settings",
                headers=ADMIN,
                json={
                    "plan_tier": "enterprise",
                    "discrepancy_threshold_inr": 250000,
                    "min_sources_per_claim": 2,
                    "require_admin_plan_approval": True,
                    "brand_name": "Evidentra Labs",
                    "brand_color": "#0EA5E9",
                    "zero_retention_default": True,
                },
            )
            assert put.status_code == 200
            updated = put.json()
            assert updated["plan_tier"] == "enterprise"
            assert updated["discrepancy_threshold_inr"] == 250000.0
            assert updated["min_sources_per_claim"] == 2
            assert updated["require_admin_plan_approval"] is True
            assert updated["brand_name"] == "Evidentra Labs"
            assert updated["zero_retention_default"] is True

            delete = await client.delete(f"/api/jobs/{job_id}", headers=ADMIN)
            assert delete.status_code == 200
            assert delete.json()["deleted"] is True
            assert (await client.get(f"/api/jobs/{job_id}", headers=ADMIN)).status_code == 404

    asyncio.run(_run())


def test_require_admin_plan_approval_blocks_analyst_and_allows_admin():
    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            put = await client.put(
                "/api/org/settings",
                headers=ADMIN,
                json={"require_admin_plan_approval": True},
            )
            assert put.status_code == 200

            job_id = await _create_job(client, ANALYST)
            await _wait_for_status(client, job_id, "awaiting_approval", ANALYST)

            analyst_approve = await client.post(
                f"/api/research/{job_id}/approve",
                headers=ANALYST,
                json={"approved": True, "sub_questions": [], "constraints": []},
            )
            assert analyst_approve.status_code == 403

            admin_approve = await client.post(
                f"/api/research/{job_id}/approve",
                headers=ADMIN,
                json={"approved": True, "sub_questions": [], "constraints": []},
            )
            assert admin_approve.status_code == 200
            await _wait_for_status(client, job_id, "completed", ADMIN)

    asyncio.run(_run())


def test_cross_tenant_jobs_return_404_and_audit_logs_are_isolated():
    other_org = _headers("org:admin", org_id="org_other")

    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            job_id = await _create_job(client, ANALYST)
            await _wait_for_status(client, job_id, "awaiting_approval", ANALYST)

            assert (await client.get(f"/api/jobs/{job_id}", headers=other_org)).status_code == 404
            assert (
                await client.post(
                    f"/api/research/{job_id}/approve",
                    headers=other_org,
                    json={"approved": True, "sub_questions": [], "constraints": []},
                )
            ).status_code == 404
            assert (
                await client.delete(f"/api/jobs/{job_id}", headers=other_org)
            ).status_code == 404

            other_logs = await client.get("/api/org/audit-logs", headers=other_org)
            assert other_logs.status_code == 200
            payload = other_logs.json()
            assert payload["org_id"] == "org_other"
            assert all(
                log["org_id"] == "org_other" and log["resource_id"] != job_id
                for log in payload["logs"]
            )

            await client.post(f"/api/jobs/{job_id}/cancel", headers=ANALYST)

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Clerk JWT verification and claim extraction
# ---------------------------------------------------------------------------


def test_parse_clerk_claims_supports_flat_and_v2_nested_shapes():
    flat = auth_module.parse_clerk_claims(
        {
            "sub": "user_123",
            "org_id": "org_acme",
            "org_role": "org:admin",
        }
    )
    assert flat.user_id == "user_123"
    assert flat.org_id == "org_acme"
    assert flat.role == "org:admin"
    assert flat.is_admin is True

    nested = auth_module.parse_clerk_claims(
        {
            "sub": "user_456",
            "o": {"id": "org_nested", "rol": "org:analyst"},
        }
    )
    assert nested.user_id == "user_456"
    assert nested.org_id == "org_nested"
    assert nested.role == "org:analyst"
    assert nested.is_analyst is True
    assert nested.is_admin is False

    alias = auth_module.parse_clerk_claims(
        {"sub": "user_789", "org_id": "org_old", "org_role": "org:member"}
    )
    assert alias.role == "org:analyst"

    unknown = auth_module.parse_clerk_claims(
        {"sub": "user_000", "org_id": "org_old", "org_role": "org:billing"}
    )
    assert unknown.role == "org:viewer"

    with pytest.raises(HTTPException) as exc:
        auth_module.parse_clerk_claims({"sub": "user_no_org"})
    assert exc.value.status_code == 401


def test_verified_jwt_path_enforces_org_identity_and_roles(monkeypatch):
    claims_by_token = {
        "viewer-token": {
            "sub": "user_viewer",
            "org_id": "org_clerk",
            "org_role": "org:viewer",
        },
        "admin-token": {
            "sub": "user_admin",
            "org_id": "org_clerk",
            "org_role": "org:admin",
        },
    }

    def fake_verify(token: str):
        if token not in claims_by_token:
            raise HTTPException(401, "Invalid token")
        return claims_by_token[token]

    monkeypatch.setattr(settings, "dev_bypass_auth", False)
    monkeypatch.setattr(auth_module, "verify_clerk_jwt", fake_verify)

    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Missing bearer token is rejected.
            assert (await client.get("/api/org/settings")).status_code == 401

            viewer_me = await client.get(
                "/api/auth/me", headers={"Authorization": "Bearer viewer-token"}
            )
            assert viewer_me.status_code == 200
            assert viewer_me.json()["org_id"] == "org_clerk"
            assert viewer_me.json()["org_role"] == "org:viewer"

            assert (
                await client.put(
                    "/api/org/settings",
                    headers={"Authorization": "Bearer viewer-token"},
                    json={"min_sources_per_claim": 2},
                )
            ).status_code == 403

            admin_me = await client.get(
                "/api/auth/me", headers={"Authorization": "Bearer admin-token"}
            )
            assert admin_me.status_code == 200
            assert admin_me.json()["org_role"] == "org:admin"

            put = await client.put(
                "/api/org/settings",
                headers={"Authorization": "Bearer admin-token"},
                json={"min_sources_per_claim": 2},
            )
            assert put.status_code == 200
            assert put.json()["org_id"] == "org_clerk"
            assert put.json()["min_sources_per_claim"] == 2

            # Dev simulation headers must be ignored while bypass is disabled.
            spoof = await client.get(
                "/api/auth/me", headers={**_headers("org:admin", "org_spoof"), "Authorization": "Bearer viewer-token"}
            )
            assert spoof.status_code == 200
            assert spoof.json()["org_id"] == "org_clerk"
            assert spoof.json()["org_role"] == "org:viewer"

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Custom tenant verification policies
# ---------------------------------------------------------------------------


def _single_source_evidence():
    excerpt = "The performance bank guarantee is 5 percent of contract value."
    return [
        {
            "source_id": "web-1",
            "title": "Tender guidelines",
            "url": "https://example.gov/guidelines",
            "excerpt": excerpt,
            "source_type": "web",
        }
    ]


def test_min_sources_per_claim_keeps_single_source_claims_unverified():
    claim = "The performance bank guarantee is 5 percent of contract value."
    evidence = _single_source_evidence()

    default_verdict = score_claim_entailment(claim, evidence, use_llm=False)
    assert default_verdict["status"] == "SUPPORTED"
    assert default_verdict["source_count"] == 1
    assert default_verdict["min_sources_required"] == 1

    strict_verdict = score_claim_entailment(
        claim, evidence, use_llm=False, min_sources_per_claim=2
    )
    assert strict_verdict["status"] == "UNVERIFIED"
    assert strict_verdict["detail"] == "INSUFFICIENT_SOURCES"
    assert strict_verdict["confidence"] <= 0.35
    assert strict_verdict["source_count"] == 1
    assert strict_verdict["min_sources_required"] == 2
    assert "requires at least 2 independent source" in strict_verdict["rationale"]

    corroborated = evidence + [
        {
            "source_id": "web-2",
            "title": "Corrigendum",
            "url": "https://example.gov/corrigendum",
            "excerpt": "The performance bank guarantee is 5 percent of contract value.",
            "source_type": "web",
        }
    ]
    supported = score_claim_entailment(
        claim, corroborated, use_llm=False, min_sources_per_claim=2
    )
    assert supported["status"] == "SUPPORTED"
    assert supported["source_count"] == 2
    assert supported["min_sources_required"] == 2


def test_verifier_node_honors_state_and_org_settings_policy(monkeypatch):
    import app.services.verifier as verifier_module

    def fake_llm(claim_text, _evidence):
        return {
            "text": claim_text,
            "status": "SUPPORTED",
            "evidence_ids": ["web-1"],
            "citations": ["[Tender guidelines]"],
            "confidence": 0.9,
            "rationale": "LLM says supported.",
            "explanation": "LLM says supported.",
        }

    monkeypatch.setattr(verifier_module, "_llm_adjudicate", fake_llm)
    state = {
        "target_claim": "The performance bank guarantee is 5 percent of contract value.",
        "web_evidence": _single_source_evidence(),
        "pdf_evidence": [],
        "use_llm": False,
        "min_sources_per_claim": 2,
        "discrepancy_threshold_inr": 1000000.0,
    }
    out = verifier_node(state)
    verdict = out["claims"][0]
    assert verdict["status"] == "UNVERIFIED"
    assert verdict["detail"] == "INSUFFICIENT_SOURCES"
    assert verdict["source_count"] == 1

    # When only org_id is provided, verifier_node loads the org's stored policy.
    update_org_settings("org_policy", {"min_sources_per_claim": 3})
    out_from_org = verifier_node(
        {
            "org_id": "org_policy",
            "target_claim": "The performance bank guarantee is 5 percent of contract value.",
            "web_evidence": _single_source_evidence(),
            "pdf_evidence": [],
            "use_llm": False,
        }
    )
    org_verdict = out_from_org["claims"][0]
    assert org_verdict["status"] == "UNVERIFIED"
    assert org_verdict["min_sources_required"] == 3
    assert org_verdict["detail"] == "INSUFFICIENT_SOURCES"


def test_discrepancy_threshold_grades_math_conflicts_as_high_severity():
    claim = "Annual revenue was ₹4 Cr."
    evidence = [
        {
            "source_id": "pdf-annual-p3-c0",
            "title": "annual_report.pdf",
            "page_number": 3,
            "citation": "[annual_report.pdf · Page 3]",
            "excerpt": "Annual revenue was INR 500 Lakh for the financial year.",
            "source_type": "pdf",
        }
    ]
    # Delta is ₹1 Cr (₹10,000,000), above the default ₹10,00,000 threshold.
    default_check = cross_check_claim(claim, evidence)
    assert default_check["status"] == "MATH_DISCREPANCY"
    assert default_check["high_severity"] is True
    assert default_check["discrepancies"][0]["severity"] == "high"
    assert default_check["discrepancies"][0]["high_severity"] is True

    # A higher org threshold downgrades the same delta to standard severity.
    relaxed_check = cross_check_claim(claim, evidence, discrepancy_threshold_inr=20_000_000)
    assert relaxed_check["status"] == "MATH_DISCREPANCY"
    assert relaxed_check["high_severity"] is False
    assert relaxed_check["discrepancies"][0]["severity"] == "standard"

    high_verdict = apply_math_cross_check(
        {"text": claim, "status": "SUPPORTED", "confidence": 0.8, "rationale": ""},
        claim,
        evidence,
        discrepancy_threshold_inr=1_000_000,
    )
    assert high_verdict["status"] == "CONFLICTING"
    assert high_verdict["severity"] == "high"
    assert high_verdict["high_severity"] is True
    assert high_verdict["math_severity"] == "high"
    assert high_verdict["rationale"].startswith("High-severity deterministic math cross-check")

    relaxed_verdict = apply_math_cross_check(
        {"text": claim, "status": "SUPPORTED", "confidence": 0.8, "rationale": ""},
        claim,
        evidence,
        discrepancy_threshold_inr=20_000_000,
    )
    assert relaxed_verdict["status"] == "CONFLICTING"
    assert relaxed_verdict["high_severity"] is False
    assert relaxed_verdict["math_severity"] == "standard"
    assert relaxed_verdict["rationale"].startswith("Deterministic math cross-check")

    scored = score_claim_entailment(
        claim,
        evidence,
        use_llm=False,
        min_sources_per_claim=1,
        discrepancy_threshold_inr=500_000,
    )
    assert scored["status"] == "CONFLICTING"
    assert scored["high_severity"] is True
    assert scored["math_discrepancies"][0]["severity"] == "high"


# ---------------------------------------------------------------------------
# Immutable tenant audit log
# ---------------------------------------------------------------------------


def test_audit_logs_record_key_actions_and_support_action_filter():
    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            job_id = await _create_job(client, ANALYST)
            await _wait_for_status(client, job_id, "awaiting_approval", ANALYST)

            approve = await client.post(
                f"/api/research/{job_id}/approve",
                headers=ANALYST,
                json={"approved": True, "sub_questions": [], "constraints": []},
            )
            assert approve.status_code == 200
            await _wait_for_status(client, job_id, "completed", ANALYST)

            put = await client.put(
                "/api/org/settings",
                headers=ADMIN,
                json={"min_sources_per_claim": 2, "require_admin_plan_approval": False},
            )
            assert put.status_code == 200

            delete = await client.delete(f"/api/jobs/{job_id}", headers=ADMIN)
            assert delete.status_code == 200

            logs_resp = await client.get("/api/org/audit-logs", headers=ADMIN)
            assert logs_resp.status_code == 200
            payload = logs_resp.json()
            assert payload["org_id"] == "org_test"
            assert payload["count"] == len(payload["logs"])
            actions = [entry["action"] for entry in payload["logs"]]
            assert "job.created" in actions
            assert "plan.approved" in actions
            assert "settings.updated" in actions
            assert "job.deleted" in actions
            # Newest first: deletion was recorded last.
            assert actions[0] == "job.deleted"

            by_action = {entry["action"]: entry for entry in payload["logs"]}
            created = by_action["job.created"]
            assert created["actor_user_id"] == "org_analyst_user"
            assert created["actor_role"] == "org:analyst"
            assert created["resource_id"] == job_id
            assert created["metadata"]["question"].startswith("What are the EMD")
            assert created["id"]

            approved = by_action["plan.approved"]
            assert approved["actor_role"] == "org:analyst"
            assert approved["resource_id"] == job_id

            settings_entry = by_action["settings.updated"]
            assert settings_entry["actor_user_id"] == "org_admin_user"
            assert settings_entry["actor_role"] == "org:admin"
            assert "min_sources_per_claim" in settings_entry["metadata"]["changed_fields"]

            deleted = by_action["job.deleted"]
            assert deleted["actor_role"] == "org:admin"
            assert deleted["resource_id"] == job_id

            filtered = await client.get(
                "/api/org/audit-logs?action=settings.updated", headers=VIEWER
            )
            assert filtered.status_code == 200
            assert filtered.json()["count"] == 1
            assert filtered.json()["logs"][0]["action"] == "settings.updated"

    asyncio.run(_run())


def test_audit_log_memory_store_is_append_only_and_tenant_scoped():
    first = record_audit_log(
        "org_alpha", "user_a", "org:admin", "settings.updated", "org_alpha", {"k": 1}
    )
    record_audit_log("org_beta", "user_b", "org:admin", "job.deleted", "job-b", {})

    alpha_logs = list_audit_logs("org_alpha")
    assert [entry["id"] for entry in alpha_logs] == [first["id"]]
    assert list_audit_logs("org_alpha", action="job.deleted") == []
    assert [entry["action"] for entry in list_audit_logs("org_beta")] == ["job.deleted"]

    # External mutation of returned copies must never alter the stored trail.
    alpha_logs[0]["action"] = "tampered"
    assert list_audit_logs("org_alpha")[0]["action"] == "settings.updated"


# ---------------------------------------------------------------------------
# PostgreSQL RLS session helpers and defaults (offline mirrors)
# ---------------------------------------------------------------------------


def test_tenant_session_yields_none_offline_and_set_org_context_is_parameterized():
    with tenant_session("org_any") as conn:
        assert conn is None

    calls = []

    class DummyCursor:
        def execute(self, sql, params=None):
            calls.append((sql, params))

    set_org_context(DummyCursor(), "org_alpha")
    assert len(calls) == 1
    sql, params = calls[0]
    assert "set_config('app.current_org_id', %s, true)" in sql
    assert params == ("org_alpha",)


def test_org_settings_defaults_and_partial_updates_offline():
    settings_row = get_org_settings(DEFAULT_ORG_ID)
    assert settings_row["org_id"] == DEFAULT_ORG_ID
    for key, expected in DEFAULT_ORG_SETTINGS.items():
        assert settings_row[key] == expected
    assert settings_row["brand_color"] == "#6366F1"
    assert settings_row["min_sources_per_claim"] == 1
    assert settings_row["discrepancy_threshold_inr"] == 1000000.0

    updated = update_org_settings(
        "org_custom",
        {
            "min_sources_per_claim": 2,
            "discrepancy_threshold_inr": 500000,
            "require_admin_plan_approval": True,
            "brand_name": "Custom Org",
            "unknown_field": "ignored",
        },
    )
    assert updated["org_id"] == "org_custom"
    assert updated["min_sources_per_claim"] == 2
    assert updated["discrepancy_threshold_inr"] == 500000.0
    assert updated["require_admin_plan_approval"] is True
    assert updated["brand_name"] == "Custom Org"
    assert "unknown_field" not in updated
    # Other organizations are unaffected.
    assert get_org_settings("org_other")["min_sources_per_claim"] == 1


def test_postgres_schema_declares_rls_policies_and_immutable_audit_trigger():
    schema_path = Path(__file__).resolve().parents[2] / "infrastructure" / "postgres" / "schema.sql"
    schema = schema_path.read_text(encoding="utf-8")
    assert "ALTER TABLE research_jobs\n  ADD COLUMN IF NOT EXISTS org_id" in schema
    assert "ADD COLUMN IF NOT EXISTS org_id" in schema
    assert "CREATE TABLE IF NOT EXISTS org_settings" in schema
    assert "CREATE TABLE IF NOT EXISTS audit_logs" in schema
    for table in ("org_settings", "audit_logs", "research_jobs", "document_chunks"):
        assert f"org_isolation_{table}" in schema
    assert "current_setting('app.current_org_id', true)" in schema
    assert "ENABLE ROW LEVEL SECURITY" in schema
    assert "FORCE ROW LEVEL SECURITY" in schema
    assert "prevent_audit_log_mutation" in schema
    assert "BEFORE UPDATE OR DELETE ON audit_logs" in schema
