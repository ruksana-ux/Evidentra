import asyncio
import re
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.agents.nodes import synthesizer_node
from app.core.config import settings
from app.main import DOCUMENT_META, DOCUMENT_STORE, EVENT_OFFSETS, JOBS, app
from app.services import llm as llm_module
from app.services.events import event_broker
from app.services.verifier import score_claim_entailment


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


def _state():
    return {
        "research_id": "job-resilience",
        "question": "Check compliance deadlines and EMD requirements.",
        "scope": "India",
        "claims": [
            {
                "text": "EMD is INR 2,00,000.",
                "status": "SUPPORTED",
                "confidence": 0.91,
                "rationale": "Directly stated in the tender.",
                "evidence_ids": ["pdf-tender-p1-c0"],
                "citations": ["[tender.pdf · Page 1]"],
            }
        ],
        "web_evidence": [],
        "pdf_evidence": [
            {
                "source_id": "pdf-tender-p1-c0",
                "title": "tender.pdf",
                "page": 1,
                "citation": "[tender.pdf · Page 1]",
                "excerpt": "EMD is INR 2,00,000 payable online.",
                "source_type": "pdf",
            }
        ],
        "critique": "0 item(s) are not marked SUPPORTED.",
    }


def test_llm_timeout_is_strict_25_seconds(monkeypatch):
    assert llm_module.LLM_TIMEOUT_SECONDS == 25.0

    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "gem-test-key")
    model = llm_module.get_chat_model()
    assert model is not None
    assert model.request_timeout == 25.0
    assert model.max_retries == 0


def test_async_and_sync_invoke_enforce_wait_for_timeout(monkeypatch):
    monkeypatch.setattr(llm_module, "LLM_TIMEOUT_SECONDS", 0.05)

    class SlowAsyncModel:
        async def ainvoke(self, _prompt):
            await asyncio.sleep(5)
            return "late"

    class SlowSyncModel:
        def invoke(self, _prompt):
            import time

            time.sleep(5)
            return "late"

    async def _run():
        with pytest.raises((asyncio.TimeoutError, TimeoutError)):
            await llm_module.ainvoke_with_timeout(SlowAsyncModel(), "hello")

    asyncio.run(_run())

    with pytest.raises((asyncio.TimeoutError, TimeoutError)):
        llm_module.invoke_with_timeout(SlowSyncModel(), "hello")


def test_synthesizer_falls_back_deterministically_on_429(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "gem-test-key")

    class RateLimitedModel:
        def invoke(self, _prompt):
            raise RuntimeError("429 Too Many Requests: Gemini free tier quota exceeded")

    monkeypatch.setattr(llm_module, "get_chat_model", lambda: RateLimitedModel())
    out = synthesizer_node(_state())

    assert out["report"].startswith("# Research report")
    assert "This report is an evidence-review draft." in out["report"]
    assert "[tender.pdf · Page 1]" in out["report"]
    assert "pdf-tender-p1-c0" in out["report"]
    assert len(out["verification_hash"]) == 64
    assert out["events"] == [
        {
            "type": "node",
            "node": "synthesizer",
            "status": "completed",
            "message": "Report assembled",
        }
    ]


def test_synthesizer_falls_back_deterministically_on_timeout(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "gem-test-key")
    monkeypatch.setattr(llm_module, "LLM_TIMEOUT_SECONDS", 0.05)

    class StalledModel:
        async def ainvoke(self, _prompt):
            await asyncio.sleep(5)
            return SimpleNamespace(content="too late")

    monkeypatch.setattr(llm_module, "get_chat_model", lambda: StalledModel())
    out = synthesizer_node(_state())

    assert out["report"].startswith("# Research report")
    assert "This report is an evidence-review draft." in out["report"]
    assert "too late" not in out["report"]
    assert len(out["verification_hash"]) == 64
    assert out["events"][0]["status"] == "completed"


def test_node_llm_timeout_is_strict_15_seconds():
    assert llm_module.NODE_LLM_TIMEOUT_SECONDS == 15.0
    assert llm_module.node_llm_timeout() == 15.0


@pytest.mark.parametrize("failure_mode", ["timeout", "error"])
def test_synthesizer_completes_with_valid_sha256_on_llm_timeout_or_error(
    monkeypatch, failure_mode
):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "gem-test-key")
    monkeypatch.setattr(llm_module, "NODE_LLM_TIMEOUT_SECONDS", 0.05)

    class FailingModel:
        async def ainvoke(self, _prompt):
            if failure_mode == "timeout":
                await asyncio.sleep(5)
                return SimpleNamespace(content="too late")
            raise RuntimeError("429 Too Many Requests: Gemini quota exceeded")

    monkeypatch.setattr(llm_module, "get_chat_model", lambda: FailingModel())
    out = synthesizer_node(_state())

    assert re.fullmatch(r"[0-9a-f]{64}", out["verification_hash"])
    assert out["report"].startswith("# Research report")
    assert "## Executive summary" in out["report"]
    assert "## Findings and evidence status" in out["report"]
    assert "EMD is INR 2,00,000." in out["report"]
    assert "[tender.pdf · Page 1]" in out["report"]
    assert out["executive_summary"]
    assert out["events"] == [
        {
            "type": "node",
            "node": "synthesizer",
            "status": "completed",
            "message": "Report assembled",
        }
    ]


def test_synthesizer_uses_llm_summary_when_provider_succeeds(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "groq")
    monkeypatch.setattr(settings, "groq_api_key", "gsk-test-key")

    class WorkingModel:
        async def ainvoke(self, _prompt):
            return SimpleNamespace(content="Board-ready summary grounded in the tender PDF.")

    monkeypatch.setattr(llm_module, "get_chat_model", lambda: WorkingModel())
    out = synthesizer_node(_state())

    assert "Board-ready summary grounded in the tender PDF." in out["report"]
    assert "## Findings and evidence status" in out["report"]
    assert len(out["verification_hash"]) == 64


def test_verifier_adjudication_timeout_falls_back_to_deterministic_verdict(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(llm_module, "LLM_TIMEOUT_SECONDS", 0.05)

    class StalledModel:
        async def ainvoke(self, _prompt):
            await asyncio.sleep(5)
            return SimpleNamespace(content='{"status":"UNVERIFIED","confidence":0.1,"rationale":"late"}')

    monkeypatch.setattr(llm_module, "get_chat_model", lambda: StalledModel())
    verdict = score_claim_entailment(
        "Minimum turnover requirement is INR 5 crore for eligibility.",
        [
            {
                "source_id": "pdf-tender-p2-c0",
                "title": "tender.pdf",
                "page_number": 2,
                "citation": "[tender.pdf · Page 2]",
                "excerpt": "Bidders must have minimum turnover requirement of INR 5 crore for eligibility.",
                "source_type": "pdf",
            }
        ],
    )
    assert verdict["status"] == "SUPPORTED"
    assert verdict["citations"] == ["[tender.pdf · Page 2]"]


def test_cancel_endpoint_cancels_active_job_and_is_idempotent():
    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            create_resp = await client.post(
                "/api/research",
                json={
                    "question": "Check statutory compliance requirements for municipal procurement.",
                    "scope": "India",
                },
            )
            job_id = create_resp.json()["research_id"]
            deadline = asyncio.get_running_loop().time() + 5
            while asyncio.get_running_loop().time() < deadline:
                data = (await client.get(f"/api/research/{job_id}")).json()
                if data["status"] == "awaiting_approval":
                    break
                await asyncio.sleep(0.02)
            assert data["status"] == "awaiting_approval"

            cancel_resp = await client.post(f"/api/research/{job_id}/cancel")
            assert cancel_resp.status_code == 200
            assert cancel_resp.json()["status"] == "cancelled"

            job = (await client.get(f"/api/research/{job_id}")).json()
            assert job["status"] == "cancelled"

            again = await client.post(f"/api/jobs/{job_id}/cancel")
            assert again.status_code == 200
            assert again.json()["status"] == "cancelled"

            missing = await client.post("/api/research/does-not-exist/cancel")
            assert missing.status_code == 404

    asyncio.run(_run())
