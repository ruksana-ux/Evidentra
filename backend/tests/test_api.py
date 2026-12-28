import asyncio
import json

import fitz
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.main import DOCUMENT_STORE, EVENT_OFFSETS, JOBS, app
from app.services.events import event_broker


@pytest.fixture(autouse=True)
def reset_in_memory_state(monkeypatch):
    JOBS.clear()
    DOCUMENT_STORE.clear()
    EVENT_OFFSETS.clear()
    event_broker.clear()
    monkeypatch.setattr(settings, "tavily_api_key", "")
    monkeypatch.setattr(settings, "llm_provider", "demo")
    monkeypatch.setattr(settings, "database_url", "")
    monkeypatch.setattr(settings, "redis_url", "")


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
                ("node", "follow_up_research"),
                ("node", "verifier"),
                ("node", "critic"),
                ("node", "synthesizer"),
                ("result", "completed"),
                ("status", "completed"),
            ]
            assert len(completed_job["verification_hash"]) == 64

            # Verify executive report exports (md, json, pdf)
            md_export = await client.get(f"/api/jobs/{job_id}/export?format=md")
            assert md_export.status_code == 200
            assert completed_job["verification_hash"] in md_export.text

            json_export = await client.get(f"/api/jobs/{job_id}/export?format=json")
            assert json_export.status_code == 200
            audit = json_export.json()
            assert audit["verification_hash"] == completed_job["verification_hash"]
            assert len(audit["claims"]) >= 1

            pdf_export = await client.get(f"/api/jobs/{job_id}/export?format=pdf")
            assert pdf_export.status_code == 200
            assert pdf_export.headers["content-type"] == "application/pdf"
            assert pdf_export.content.startswith(b"%PDF")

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
            assert "[emd_clause.pdf · Page 1]" in completed["report"]

            # Verify /api/jobs/{job_id}/events alias replays all events
            alias_sse = await client.get(f"/api/jobs/{job_id}/events")
            assert alias_sse.status_code == 200
            assert "event: done" in alias_sse.text
            assert "synthesizer" in alias_sse.text

    asyncio.run(_run())


def test_completed_event_published_to_memory_and_redis(monkeypatch):
    from app.services.events import stream_key

    fake_streams: dict[str, list[tuple[str, dict]]] = {}

    class FakeRedis:
        async def xadd(self, key: str, fields: dict):
            entries = fake_streams.setdefault(key, [])
            entry_id = f"{len(entries) + 1}-0"
            entries.append((entry_id, fields))
            return entry_id

        async def xrange(self, key: str, min: str = "-", max: str = "+"):
            return list(fake_streams.get(key, []))

        async def xread(self, streams: dict, block: int = 0, count: int = 10):
            return []

        async def aclose(self):
            return None

    monkeypatch.setattr(settings, "redis_url", "rediss://default:token@upstate.example:6379")
    monkeypatch.setattr(event_broker, "_redis", FakeRedis())
    monkeypatch.setattr(event_broker, "_redis_retry_after", 0.0)

    async def _run():
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            create_resp = await client.post(
                "/api/research",
                json={
                    "question": "Analyze eligibility, deadlines, and financial thresholds in this tender.",
                    "scope": "India",
                },
            )
            job_id = create_resp.json()["research_id"]
            await _wait_for_status(client, job_id, "awaiting_approval")
            approve = await client.post(
                f"/api/research/{job_id}/approve",
                json={"approved": True, "sub_questions": ["Check EMD"], "constraints": []},
            )
            assert approve.status_code == 200
            completed = await _wait_for_status(client, job_id, "completed")
            assert "# Research report" in completed["report"]
            assert len(completed["verification_hash"]) == 64
            assert completed["verification_hash"] in completed["report"]
            assert completed["claims"]

            memory_events = event_broker._events.get(job_id, [])
            assert any(
                ev.get("type") == "status"
                and ev.get("status") == "completed"
                and ev.get("report") == completed["report"]
                for ev in memory_events
            )

            redis_entries = fake_streams.get(stream_key(job_id), [])
            redis_events = [json.loads(fields["data"]) for _, fields in redis_entries]
            assert any(
                ev.get("type") == "status"
                and ev.get("status") == "completed"
                and ev.get("verification_hash") == completed["verification_hash"]
                for ev in redis_events
            )

    asyncio.run(_run())


def test_redis_streams_sse_namespace_and_replay(monkeypatch):
    import json as _json
    from app.services.events import EventBroker, stream_key

    assert stream_key("job-42") == "evidentra:sse:job-42"

    fake_streams: dict[str, list[tuple[str, dict]]] = {}

    class FakeRedis:
        async def xadd(self, key: str, fields: dict):
            entries = fake_streams.setdefault(key, [])
            entry_id = f"{len(entries) + 1}-0"
            entries.append((entry_id, fields))
            return entry_id

        async def xrange(self, key: str, min: str = "-", max: str = "+"):
            return list(fake_streams.get(key, []))

        async def xread(self, streams: dict, block: int = 0, count: int = 10):
            return []

        async def aclose(self):
            return None

    async def _run():
        broker = EventBroker()
        monkeypatch.setattr(settings, "redis_url", "rediss://default:token@upstash.example:6379")
        broker._redis = FakeRedis()

        await broker.publish("job-42", {"type": "node", "node": "planner", "status": "completed"})
        await broker.publish("job-42", {"type": "status", "status": "awaiting_approval"})

        assert "evidentra:sse:job-42" in fake_streams
        history = await broker.history("job-42")
        assert [e["type"] for e in history] == ["node", "status"]

        chunks = []
        async for chunk in broker.stream("job-42", lambda _jid: "completed"):
            chunks.append(chunk)
        assert any("planner" in c for c in chunks)
        assert chunks[-1] == "event: done\ndata: {}\n\n"
        _json.loads(chunks[0].removeprefix("data: ").strip())

    asyncio.run(_run())
