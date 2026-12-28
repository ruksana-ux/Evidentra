import asyncio
import base64

import fitz
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.main import DOCUMENT_META, DOCUMENT_STORE, EVENT_OFFSETS, JOBS, app
from app.services.events import event_broker
from app.services.pdf import extract_pdf


@pytest.fixture(autouse=True)
def reset_in_memory_state(monkeypatch):
    JOBS.clear()
    DOCUMENT_STORE.clear()
    DOCUMENT_META.clear()
    EVENT_OFFSETS.clear()
    event_broker.clear()
    monkeypatch.setattr(settings, "tavily_api_key", "")
    monkeypatch.setattr(settings, "llm_provider", "demo")
    monkeypatch.setattr(settings, "database_url", "")
    monkeypatch.setattr(settings, "redis_url", "")


def _make_pdf(path) -> None:
    doc = fitz.open()
    page1 = doc.new_page(width=595, height=842)
    page1.insert_text((72, 72), "Bid security EMD is INR 2,00,000 payable online.")
    page1.insert_text((72, 190), "Liquidated damages are capped at 10 percent of contract value.")
    doc.new_page(width=595, height=842)  # Blank page 2 should be skipped.
    page3 = doc.new_page(width=595, height=842)
    page3.insert_text((72, 72), "Page three clause about arbitration seated in New Delhi.")
    doc.save(path)
    doc.close()


def test_extract_pdf_stores_bbox_page_dimensions_and_normalized_coordinates(tmp_path):
    pdf_path = tmp_path / "tender_clauses.pdf"
    _make_pdf(pdf_path)

    chunks = extract_pdf(str(pdf_path))
    assert len(chunks) == 3

    for chunk in chunks:
        bbox = chunk["bbox"]
        normalized = chunk["normalized_bbox"]
        assert len(bbox) == 4
        assert len(normalized) == 4
        assert chunk["page_width"] == 595.0
        assert chunk["page_height"] == 842.0
        x0, y0, x1, y1 = bbox
        assert 0 <= x0 < x1 <= 595
        assert 0 <= y0 < y1 <= 842
        for norm_value, raw_value, dimension in zip(
            normalized, bbox, (595.0, 842.0, 595.0, 842.0)
        ):
            assert 0.0 <= norm_value <= 1.0
            assert abs(norm_value - raw_value / dimension) < 1e-4

    first = chunks[0]
    second = chunks[1]
    third = chunks[2]

    # Page 1, paragraph 0 starts at the left margin near the top baseline (72, 72).
    assert first["page_number"] == 1
    assert first["paragraph_index"] == 0
    assert 70 <= first["bbox"][0] <= 74
    assert first["bbox"][1] < 72 < first["bbox"][3]
    assert first["bbox"][2] > 200
    assert "INR 2,00,000" in first["excerpt"]

    # Second paragraph on the same page has a lower, distinct highlight box.
    assert second["page_number"] == 1
    assert second["paragraph_index"] == 1
    assert second["bbox"][1] > first["bbox"][3]
    assert second["bbox"] != first["bbox"]
    assert "10 percent" in second["excerpt"]

    # Blank page 2 is skipped; page 3 keeps its real 1-indexed page number and bbox.
    assert third["page_number"] == 3
    assert third["page"] == 3
    assert third["citation"] == "[tender_clauses.pdf · Page 3]"
    assert 0 <= third["bbox"][1] < 72 < third["bbox"][3] <= 842
    assert "arbitration" in third["excerpt"]


def test_page_proof_endpoint_renders_page_png_and_overlays_requested_chunk(
    tmp_path, monkeypatch
):
    async def _run():
        monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
        pdf_path = tmp_path / "emd_clause.pdf"
        _make_pdf(pdf_path)
        pdf_bytes = pdf_path.read_bytes()

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            upload_resp = await client.post(
                "/api/documents",
                files={"file": ("emd_clause.pdf", pdf_bytes, "application/pdf")},
            )
            assert upload_resp.status_code == 200
            upload_data = upload_resp.json()
            assert upload_data["filename"] == "emd_clause.pdf"
            assert upload_data["pages_extracted"] == 3
            assert upload_data["bbox_extracted"] == 3
            doc_id = upload_data["document_id"]

            create_resp = await client.post(
                "/api/research",
                json={
                    "question": "What are the EMD and liquidated damages clauses in the uploaded PDF?",
                    "scope": "India",
                    "document_ids": [doc_id],
                },
            )
            job_id = create_resp.json()["research_id"]

            # Wait until the graph pauses for plan approval so no background task races cleanup.
            deadline = asyncio.get_running_loop().time() + 5.0
            while asyncio.get_running_loop().time() < deadline:
                state = (await client.get(f"/api/research/{job_id}")).json()
                if state["status"] == "awaiting_approval":
                    break
                await asyncio.sleep(0.02)
            else:
                raise AssertionError("Job did not reach awaiting_approval")

            stored_chunks = DOCUMENT_STORE[doc_id]
            target = next(
                chunk for chunk in stored_chunks if "INR 2,00,000" in chunk["excerpt"]
            )

            proof_resp = await client.get(
                f"/api/jobs/{job_id}/documents/emd_clause.pdf/page/1",
                params={"source_id": target["source_id"]},
            )
            assert proof_resp.status_code == 200
            proof = proof_resp.json()
            assert proof["filename"] == "emd_clause.pdf"
            assert proof["document_id"] == doc_id
            assert proof["page_number"] == 1
            assert proof["page_width"] == 595.0
            assert proof["page_height"] == 842.0
            assert proof["image"].startswith("data:image/png;base64,")
            decoded = base64.b64decode(proof["image"].split(",", 1)[1])
            assert decoded.startswith(b"\x89PNG")
            assert proof["source_id"] == target["source_id"]
            assert len(proof["chunks"]) == 2
            assert len(proof["highlights"]) == 2

            primary = [highlight for highlight in proof["highlights"] if highlight["is_primary"]]
            assert len(primary) == 1
            assert primary[0]["source_id"] == target["source_id"]
            assert primary[0]["bbox"] == target["bbox"]
            assert primary[0]["normalized_bbox"] == target["normalized_bbox"]
            assert 0 <= primary[0]["bbox"][0] < primary[0]["bbox"][2] <= 595
            assert 0 <= primary[0]["bbox"][1] < primary[0]["bbox"][3] <= 842

            out_of_range = await client.get(
                f"/api/jobs/{job_id}/documents/emd_clause.pdf/page/99"
            )
            assert out_of_range.status_code == 404

            unknown_doc = await client.get(
                f"/api/jobs/{job_id}/documents/missing.pdf/page/1"
            )
            assert unknown_doc.status_code == 404

    asyncio.run(_run())
