import asyncio
import json

import fitz
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.main import DOCUMENT_STORE, EVENT_OFFSETS, EVENTS, JOBS, QUEUES, app


@pytest.fixture(autouse=True)
def reset_in_memory_state(monkeypatch):
    JOBS.clear()
    DOCUMENT_STORE.clear()
    EVENTS.clear()
    EVENT_OFFSETS.clear()
    QUEUES.clear()
    monkeypatch.setattr(settings, "tavily_api_key", "")
    monkeypatch.setattr(settings, "llm_provider", "demo")


async def _wait_for_status(client: AsyncClient, job_id: str, target: str, timeout: float = 5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        resp = await client.get(f"/api/research/{job_id}")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] == target:
            return data
        await asyncio.sleep(0.02)
    raise AssertionError(f"Job {job_id} did not reach status {target!r} in time")


def test_research_lifecycle_and_sse_event_ordering():
    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            create_resp = await client.post(
                "/api/research",
                json={
                    "question": "Analyze eligibility, deadlines, and financial thresholds in this tender.",
                    "scope": "India",
                    "document_ids": [],
                },
            )
            assert create_resp.status_code == 200
            created = create_resp.json()
            job_id = created["research_id"]
            assert created["status"] == "planning"
            assert created["events_url"] == f"/api/research/{job_id}/events"

            paused_job = await _wait_for_status(client, job_id, "awaiting_approval")
            assert len(paused_job["plan"]) == 4

            edited_sub_questions = [
                "Verify eligibility criteria in primary tender document",
                "Verify bid submission deadline and EMD amount",
            ]
            approve_resp = await client.post(
                f"/api/research/{job_id}/approve",
                json={
                    "approved": True,
                    "sub_questions": edited_sub_questions,
                    "constraints": ["Only cite primary sources"],
                },
            )
            assert approve_resp.status_code == 200
            assert approve_resp.json()["status"] == "running"

            completed_job = await _wait_for_status(client, job_id, "completed")
            assert "# Research report" in completed_job["report"]
            assert completed_job["claims"][0]["status"] == "UNVERIFIED"

            sse_resp = await client.get(f"/api/research/{job_id}/events")
            assert sse_resp.status_code == 200
            assert sse_resp.headers["content-type"].startswith("text/event-stream")

            lines = sse_resp.text.splitlines()
            parsed_events = [
                json.loads(line.removeprefix("data: "))
                for line in lines
                if line.startswith("data: ") and line != "data: {}"
            ]
            assert "event: done" in lines

            sequence = [
                (ev.get("type"), ev.get("node") or ev.get("status"))
                for ev in parsed_events
            ]
            assert sequence == [
                ("node", "planner"),
                ("status", "awaiting_approval"),
                ("status", "running"),
                ("node", "web_researcher"),
                ("node", "pdf_researcher"),
                ("node", "verifier"),
                ("node", "critic"),
                ("node", "synthesizer"),
                ("result", "completed"),
            ]

    asyncio.run(_run())


def test_reject_plan_cancels_job():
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
            await _wait_for_status(client, job_id, "awaiting_approval")

            reject_resp = await client.post(
                f"/api/research/{job_id}/approve",
                json={"approved": False, "sub_questions": [], "constraints": []},
            )
            assert reject_resp.status_code == 200
            assert reject_resp.json()["status"] == "cancelled"

            job = await client.get(f"/api/research/{job_id}")
            assert job.json()["status"] == "cancelled"

    asyncio.run(_run())


def test_upload_pdf_and_run_research_with_document(tmp_path, monkeypatch):
    async def _run():
        monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))

        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 72), "Bid security EMD is INR 2,00,000 payable online.")
        pdf_bytes = doc.tobytes()
        doc.close()

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            upload_resp = await client.post(
                "/api/documents",
                files={"file": ("emd_clause.pdf", pdf_bytes, "application/pdf")},
            )
            assert upload_resp.status_code == 200
            doc_id = upload_resp.json()["document_id"]
            assert upload_resp.json()["pages_extracted"] == 1

            create_resp = await client.post(
                "/api/research",
                json={
                    "question": "What is the bid security EMD requirement in the uploaded PDF?",
                    "scope": "India",
                    "document_ids": [doc_id],
                },
            )
            job_id = create_resp.json()["research_id"]
            await _wait_for_status(client, job_id, "awaiting_approval")

            await client.post(
                f"/api/research/{job_id}/approve",
                json={"approved": True, "sub_questions": ["Check EMD clause"], "constraints": []},
            )
            completed = await _wait_for_status(client, job_id, "completed")
            assert "Bid security EMD is INR 2,00,000" in completed["report"]

    asyncio.run(_run())
