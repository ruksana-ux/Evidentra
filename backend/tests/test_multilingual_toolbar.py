import asyncio
import copy
import json
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.main import DOCUMENT_META, DOCUMENT_STORE, EVENT_OFFSETS, JOBS, app
from app.services import llm as llm_module
from app.services.events import event_broker
from app.services.languages import SUPPORTED_LANGUAGES, list_languages

EXPECTED_LANGUAGE_CODES = {
    "en",
    "hi",
    "kn",
    "ta",
    "te",
    "mr",
    "bn",
    "gu",
    "ml",
    "pa",
    "es",
    "fr",
    "de",
    "ja",
    "ar",
    "zh",
    "pt",
}


@pytest.fixture(autouse=True)
def reset_state(monkeypatch):
    JOBS.clear()
    DOCUMENT_STORE.clear()
    DOCUMENT_META.clear()
    EVENT_OFFSETS.clear()
    event_broker.clear()
    monkeypatch.setattr(settings, "tavily_api_key", "")
    monkeypatch.setattr(settings, "llm_provider", "demo")
    monkeypatch.setattr(settings, "database_url", "")
    monkeypatch.setattr(settings, "redis_url", "")


async def _wait_for_status(client: AsyncClient, job_id: str, target: str, timeout: float = 5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        data = (await client.get(f"/api/jobs/{job_id}")).json()
        if data["status"] == target:
            return data
        await asyncio.sleep(0.02)
    raise AssertionError(f"Job {job_id} did not reach status {target!r} in time")


def _manual_completed_job(job_id: str = "job-multilingual") -> dict:
    verification_hash = "a" * 64
    report = (
        "# Research report\n\n"
        "## Executive summary\n"
        "This report is an evidence-review draft. It distinguishes retrieved material from "
        "verified conclusions. Do not rely on it as legal, financial, procurement or compliance "
        "advice without qualified review.\n\n"
        "## Sources\n"
        "- **pdf-tender-p1-c0**: [tender.pdf · Page 1]"
    )
    job = {
        "id": job_id,
        "question": "Check compliance deadlines and EMD requirements.",
        "scope": "India",
        "target_language": "en",
        "language_label": "English",
        "status": "completed",
        "report": report,
        "executive_summary": (
            "This report is an evidence-review draft. It distinguishes retrieved material from "
            "verified conclusions. Do not rely on it as legal, financial, procurement or compliance "
            "advice without qualified review."
        ),
        "claims": [
            {
                "text": "Bid security EMD is INR 2,00,000.",
                "status": "SUPPORTED",
                "confidence": 0.91,
                "rationale": "Directly stated in the tender clause.",
                "explanation": "Directly stated in the tender clause.",
                "evidence_ids": ["pdf-tender-p1-c0"],
                "citations": ["[tender.pdf · Page 1]"],
                "math_verification": {"checked": True, "status": "OK"},
            },
            {
                "text": "Submission deadline is 30 April 2026.",
                "status": "CONFLICTING",
                "confidence": 0.87,
                "rationale": "Sources disagree on the deadline.",
                "explanation": "Sources disagree on the deadline.",
                "evidence_ids": ["web-1"],
                "citations": ["[tender.pdf · Page 1]", "[https://example.gov/corrigendum]"],
            },
            {
                "text": "Penalty clause is unavailable.",
                "status": "UNVERIFIED",
                "confidence": 0.2,
                "rationale": "No matching source was retrieved.",
                "explanation": "No matching source was retrieved.",
                "evidence_ids": [],
                "citations": [],
            },
        ],
        "sources": [
            {
                "source_id": "pdf-tender-p1-c0",
                "title": "tender.pdf",
                "page": 1,
                "citation": "[tender.pdf · Page 1]",
                "excerpt": "Bid security EMD is INR 2,00,000 payable online.",
                "source_type": "pdf",
            }
        ],
        "critique": "2 item(s) are not marked SUPPORTED.",
        "verification_hash": verification_hash,
        "verified_at": "2026-01-01T00:00:00+00:00",
        "translations": {},
    }
    JOBS[job_id] = job
    return job


def test_supported_languages_cover_17_indian_and_global_languages():
    assert set(SUPPORTED_LANGUAGES) == EXPECTED_LANGUAGE_CODES
    assert len(SUPPORTED_LANGUAGES) == 17
    languages = list_languages()
    assert len(languages) == 17
    assert {item["code"] for item in languages} == EXPECTED_LANGUAGE_CODES

    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/languages")
            assert resp.status_code == 200
            payload = resp.json()
            assert payload["count"] == 17
            assert {item["code"] for item in payload["languages"]} == EXPECTED_LANGUAGE_CODES

    asyncio.run(_run())


def test_translate_endpoint_preserves_statuses_citations_and_sha256_offline():
    job = _manual_completed_job()
    original_claims = copy.deepcopy(job["claims"])
    original_hash = job["verification_hash"]

    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/jobs/job-multilingual/translate",
                json={"target_language": "hi"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["target_language"] == "hi"
            assert data["language_label"] == "Hindi"
            assert data["language"] == "hi"
            assert data["translation_mode"] == "deterministic_fallback"
            assert data["verification_hash"] == original_hash
            assert job["verification_hash"] == original_hash
            assert len(data["claims"]) == len(original_claims)
            assert [c["status"] for c in data["claims"]] == [
                c["status"] for c in original_claims
            ]
            assert [c["citations"] for c in data["claims"]] == [
                c["citations"] for c in original_claims
            ]
            assert [c["evidence_ids"] for c in data["claims"]] == [
                c["evidence_ids"] for c in original_claims
            ]
            assert [c["confidence"] for c in data["claims"]] == [
                c["confidence"] for c in original_claims
            ]
            assert data["claims"][0]["math_verification"] == {
                "checked": True,
                "status": "OK",
            }
            assert "[tender.pdf · Page 1]" in data["report"]
            assert original_hash in data["report"]
            # Offline fallback localizes scaffold summary copy for non-English languages.
            assert "साक्ष्य-समीक्षा" in data["executive_summary"]

            # Switch to another language; original claims/hash remain canonical.
            resp_fr = await client.post(
                "/api/jobs/job-multilingual/translate",
                json={"target_language": "fr"},
            )
            assert resp_fr.status_code == 200
            fr = resp_fr.json()
            assert fr["target_language"] == "fr"
            assert fr["verification_hash"] == original_hash
            assert [c["status"] for c in fr["claims"]] == [
                c["status"] for c in original_claims
            ]
            assert "preuves" in fr["executive_summary"].lower()

            # Translate back to English restores canonical source copy.
            resp_en = await client.post(
                "/api/jobs/job-multilingual/translate",
                json={"target_language": "en"},
            )
            assert resp_en.status_code == 200
            en = resp_en.json()
            assert en["verification_hash"] == original_hash
            assert en["claims"][0]["text"] == original_claims[0]["text"]

            # Every supported language code is accepted and preserves provenance.
            for code in sorted(EXPECTED_LANGUAGE_CODES):
                each = await client.post(
                    "/api/jobs/job-multilingual/translate",
                    json={"target_language": code},
                )
                assert each.status_code == 200, (code, each.text)
                body = each.json()
                assert body["target_language"] == code
                assert body["verification_hash"] == original_hash
                assert [c["status"] for c in body["claims"]] == [
                    c["status"] for c in original_claims
                ]

            # GET job reflects the latest translated view and keeps status complete.
            persisted = (await client.get("/api/jobs/job-multilingual")).json()
            assert persisted["status"] == "completed"
            assert persisted["verification_hash"] == original_hash
            assert persisted["target_language"] == sorted(EXPECTED_LANGUAGE_CODES)[-1]

            bad = await client.post(
                "/api/jobs/job-multilingual/translate",
                json={"target_language": "xx"},
            )
            assert bad.status_code == 400

            missing = await client.post(
                "/api/jobs/missing-job/translate",
                json={"target_language": "hi"},
            )
            assert missing.status_code == 404

    asyncio.run(_run())


def test_translate_uses_llm_and_preserves_provenance_fields(monkeypatch):
    job = _manual_completed_job("job-llm-translate")
    original_claims = copy.deepcopy(job["claims"])
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "gem-test-key")

    class FakeTranslationModel:
        async def ainvoke(self, _prompt):
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "executive_summary": "यह साक्ष्य-आधारित कार्यकारी सारांश है।",
                        "claims": [
                            {
                                "index": 1,
                                "text": "बिड सुरक्षा ईएमडी INR 2,00,000 है।",
                                "rationale": "यह टेंडर क्लॉज में सीधे उल्लिखित है।",
                                "explanation": "यह टेंडर क्लॉज में सीधे उल्लिखित है।",
                            }
                        ],
                    },
                    ensure_ascii=False,
                )
            )

    monkeypatch.setattr(llm_module, "get_chat_model", lambda: FakeTranslationModel())

    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/jobs/job-llm-translate/translate",
                json={"target_language": "hi"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["translation_mode"] == "llm"
            assert data["target_language"] == "hi"
            assert data["verification_hash"] == job["verification_hash"]
            assert data["executive_summary"] == "यह साक्ष्य-आधारित कार्यकारी सारांश है।"
            assert data["claims"][0]["text"] == "बिड सुरक्षा ईएमडी INR 2,00,000 है।"
            assert data["claims"][0]["rationale"] == "यह टेंडर क्लॉज में सीधे उल्लिखित है।"
            # Canonical verdict/citations/hash and untouched source fields remain intact.
            assert data["claims"][0]["status"] == original_claims[0]["status"]
            assert data["claims"][0]["citations"] == original_claims[0]["citations"]
            assert data["claims"][0]["evidence_ids"] == original_claims[0]["evidence_ids"]
            assert data["claims"][1] == original_claims[1]
            assert data["claims"][2] == original_claims[2]
            assert data["verification_hash"] == "a" * 64
            assert "[tender.pdf · Page 1]" in data["report"]
            assert "a" * 64 in data["report"]

    asyncio.run(_run())


def test_translate_llm_429_or_timeout_falls_back_deterministically(monkeypatch):
    job = _manual_completed_job("job-llm-fallback")
    original_claims = copy.deepcopy(job["claims"])
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "gem-test-key")
    monkeypatch.setattr(llm_module, "LLM_TIMEOUT_SECONDS", 0.05)

    class StalledModel:
        async def ainvoke(self, _prompt):
            await asyncio.sleep(5)
            return SimpleNamespace(content="{}")

    monkeypatch.setattr(llm_module, "get_chat_model", lambda: StalledModel())

    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/jobs/job-llm-fallback/translate",
                json={"target_language": "ta"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["translation_mode"] == "deterministic_fallback"
            assert data["verification_hash"] == job["verification_hash"]
            assert data["claims"] == original_claims
            assert "[tender.pdf · Page 1]" in data["report"]
            assert data["executive_summary"]  # localized Tamil fallback scaffold

    asyncio.run(_run())


def test_share_and_delete_job_endpoints():
    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            create_resp = await client.post(
                "/api/research",
                json={
                    "question": "Analyze eligibility, deadlines, and financial thresholds in this tender.",
                    "scope": "India",
                    "target_language": "hi",
                },
            )
            assert create_resp.status_code == 200
            job_id = create_resp.json()["research_id"]
            paused = await _wait_for_status(client, job_id, "awaiting_approval")
            assert paused["target_language"] == "hi"

            # Translation before completion is rejected cleanly.
            not_ready = await client.post(
                f"/api/jobs/{job_id}/translate",
                json={"target_language": "ta"},
            )
            assert not_ready.status_code == 409

            share_resp = await client.post(f"/api/jobs/{job_id}/share")
            assert share_resp.status_code == 200
            shared = share_resp.json()
            assert shared["job_id"] == job_id
            assert job_id in shared["share_url"]
            assert shared["shared"] is True
            assert (await client.get(f"/api/jobs/{job_id}")).json()["shared"] is True

            delete_resp = await client.delete(f"/api/jobs/{job_id}")
            assert delete_resp.status_code == 200
            assert delete_resp.json()["deleted"] is True
            assert (await client.get(f"/api/jobs/{job_id}")).status_code == 404
            assert (await client.delete(f"/api/jobs/{job_id}")).status_code == 404
            assert (await client.post(f"/api/jobs/{job_id}/share")).status_code == 404

            unsupported = await client.post(
                "/api/research",
                json={
                    "question": "Analyze eligibility, deadlines, and financial thresholds in this tender.",
                    "scope": "India",
                    "target_language": "klingon",
                },
            )
            assert unsupported.status_code == 400

    asyncio.run(_run())
