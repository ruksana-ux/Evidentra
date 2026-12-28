import asyncio
import base64
import copy
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import fitz
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from langgraph.types import Command

from app.core.config import settings
import app.graph.workflow as workflow_module
from app.schemas.research import PlanApproval, ResearchCreate, TranslationRequest
from app.services.events import TERMINAL_STATUSES, event_broker
from app.services.export import (
    render_json_audit_trail,
    render_markdown_report,
    render_pdf_report,
)
from app.services.languages import (
    DEFAULT_LANGUAGE,
    language_label,
    list_languages,
    normalize_language_code,
)
from app.services.pdf import extract_pdf, prewarm_embedder
from app.services.translator import (
    extract_executive_summary,
    translate_job_payload,
)

JOBS: dict[str, dict] = {}
JOB_TASKS: dict[str, asyncio.Task] = {}
DOCUMENT_STORE: dict[str, list[dict]] = {}
DOCUMENT_META: dict[str, dict[str, Any]] = {}
EVENT_OFFSETS: dict[str, int] = {}


def _start_job_task(job_id: str, coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    JOB_TASKS[job_id] = task

    def _cleanup(done: asyncio.Task, jid: str = job_id) -> None:
        if JOB_TASKS.get(jid) is done:
            JOB_TASKS.pop(jid, None)

    task.add_done_callback(_cleanup)
    return task


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Warm the local SentenceTransformer in the background so the first
    # PDF-aware run doesn't pay the ~17s cold-start model load.
    threading.Thread(
        target=prewarm_embedder,
        name="evidentra-embedder-prewarm",
        daemon=True,
    ).start()
    if workflow_module.should_use_postgres_checkpointer():
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        async with AsyncPostgresSaver.from_conn_string(settings.database_url) as checkpointer:
            await checkpointer.setup()
            workflow_module.graph = workflow_module.build_graph(checkpointer=checkpointer)
            yield
    else:
        workflow_module.graph = workflow_module.build_graph()
        yield
    await event_broker.close()


app = FastAPI(title="Evidentra API", version="0.3.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


async def run_graph(job_id: str, initial=None, command=None):
    job = JOBS[job_id]
    config = {"configurable": {"thread_id": job_id}}
    active_graph = workflow_module.graph
    try:
        if command is not None:
            result = await active_graph.ainvoke(command, config=config)
        else:
            result = await active_graph.ainvoke(initial, config=config)

        if job.get("status") == "cancelled":
            return

        result_data = result if isinstance(result, dict) else {}
        all_events = result_data.get("events", [])
        offset = EVENT_OFFSETS.get(job_id, 0)
        pending_events = list(all_events[offset:])
        EVENT_OFFSETS[job_id] = len(all_events)

        # A stalled Postgres checkpoint read must never block completion; the
        # in-memory graph result already carries the full report and claims.
        snapshot = None
        try:
            snapshot = await asyncio.wait_for(
                active_graph.aget_state(config), timeout=3.0
            )
        except Exception:
            snapshot = None

        awaiting_approval = bool(snapshot and snapshot.next)
        if snapshot is None and not result_data.get("report"):
            if result_data.get("approved") is not False:
                awaiting_approval = True

        if awaiting_approval:
            job["status"] = "awaiting_approval"
            if snapshot is not None:
                job["plan"] = snapshot.values.get("plan", [])
            else:
                job["plan"] = result_data.get("plan", [])
            for event in pending_events:
                await event_broker.publish(job_id, event)
            await event_broker.publish(
                job_id,
                {
                    "type": "status",
                    "status": "awaiting_approval",
                    "message": "Review and approve the research plan",
                },
            )
            return

        if job.get("status") == "cancelled":
            return
        job["status"] = "completed" if result_data.get("report") else "cancelled"
        job["report"] = result_data.get("report")
        job["executive_summary"] = result_data.get("executive_summary", "")
        job["target_language"] = result_data.get(
            "target_language", job.get("target_language", DEFAULT_LANGUAGE)
        )
        job["language_label"] = language_label(job["target_language"])
        job["claims"] = result_data.get("claims", [])
        job["sources"] = result_data.get("web_evidence", []) + result_data.get("pdf_evidence", [])
        job["critique"] = result_data.get("critique", "")
        job["verification_hash"] = result_data.get("verification_hash")
        job["verified_at"] = result_data.get("verified_at")
        # Canonical snapshot used as the translation source; translated
        # views never overwrite these fields or the SHA-256 hash.
        job["original_report"] = result_data.get("report")
        job["original_claims"] = copy.deepcopy(result_data.get("claims", []))
        job["original_executive_summary"] = result_data.get("executive_summary", "")

        # Job status/report/claims are persisted before event delivery so
        # GET /api/jobs/{job_id} polling sees completion immediately.
        for event in pending_events:
            await event_broker.publish(job_id, event)
        await event_broker.publish(
            job_id,
            {
                "type": "result",
                "status": job["status"],
                "message": "Workflow finished",
                "report": job.get("report"),
                "claims": job.get("claims", []),
                "verification_hash": job.get("verification_hash"),
            },
        )
        if job["status"] == "completed":
            await event_broker.publish(
                job_id,
                {
                    "type": "status",
                    "status": "completed",
                    "message": "Report completed and verified",
                    "report": job.get("report"),
                    "claims": job.get("claims", []),
                    "verification_hash": job.get("verification_hash"),
                    "verified_at": job.get("verified_at"),
                },
            )
    except asyncio.CancelledError:
        if job.get("status") not in {"completed", "failed"}:
            job["status"] = "cancelled"
        raise
    except Exception as exc:
        if job.get("status") == "cancelled":
            return
        job["status"] = "failed"
        await event_broker.publish(
            job_id,
            {"type": "error", "status": "failed", "message": str(exc)},
        )


@app.get("/health")
async def health():
    return {"status": "ok", "service": "evidentra-api"}


@app.get("/api/languages")
async def get_languages():
    languages = list_languages()
    return {"count": len(languages), "languages": languages}


@app.post("/api/research")
async def create_research(payload: ResearchCreate):
    target_language = normalize_language_code(payload.target_language or DEFAULT_LANGUAGE)
    if target_language is None:
        raise HTTPException(400, f"Unsupported target_language: {payload.target_language}")
    job_id = str(uuid4())
    JOBS[job_id] = {
        "id": job_id,
        "question": payload.question,
        "scope": payload.scope,
        "target_language": target_language,
        "language_label": language_label(target_language),
        "status": "planning",
        "report": None,
        "executive_summary": None,
        "original_report": None,
        "original_claims": [],
        "original_executive_summary": None,
        "claims": [],
        "sources": [],
        "document_ids": [str(doc_id) for doc_id in payload.document_ids],
        "verification_hash": None,
        "verified_at": None,
        "translations": {},
    }
    EVENT_OFFSETS[job_id] = 0
    event_broker.init_job(job_id)
    initial = {
        "research_id": job_id,
        "question": payload.question,
        "scope": payload.scope,
        "target_language": target_language,
        "document_ids": payload.document_ids,
    }
    _start_job_task(job_id, run_graph(job_id, initial=initial))
    return {
        "research_id": job_id,
        "status": "planning",
        "events_url": f"/api/research/{job_id}/events",
    }


@app.get("/api/research/{job_id}")
@app.get("/api/jobs/{job_id}")
async def get_research(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "Research job not found")
    return JOBS[job_id]


@app.post("/api/research/{job_id}/approve")
async def approve_plan(job_id: str, payload: PlanApproval):
    if job_id not in JOBS:
        raise HTTPException(404, "Research job not found")
    if JOBS[job_id]["status"] != "awaiting_approval":
        raise HTTPException(409, "Job is not waiting for plan approval")
    if not payload.approved:
        JOBS[job_id]["status"] = "cancelled"
        await event_broker.publish(
            job_id,
            {"type": "status", "status": "cancelled", "message": "User rejected the plan"},
        )
        return {"status": "cancelled"}
    JOBS[job_id]["status"] = "running"
    _start_job_task(
        job_id,
        run_graph(
            job_id,
            command=Command(
                resume={
                    "approved": True,
                    "sub_questions": payload.sub_questions,
                    "constraints": payload.constraints,
                }
            ),
        ),
    )
    return {"status": "running"}


@app.post("/api/jobs/{job_id}/share")
@app.post("/api/research/{job_id}/share")
async def share_job(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "Research job not found")
    job = JOBS[job_id]
    share_path = f"/?job={job_id}"
    share_url = f"{settings.frontend_origin.rstrip('/')}{share_path}"
    job["shared"] = True
    return {
        "job_id": job_id,
        "status": job["status"],
        "share_url": share_url,
        "url": share_url,
        "share_path": share_path,
        "shared": True,
    }


@app.delete("/api/jobs/{job_id}")
@app.delete("/api/research/{job_id}")
async def delete_job(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "Research job not found")
    task = JOB_TASKS.pop(job_id, None)
    if task is not None and not task.done():
        task.cancel()
    JOBS.pop(job_id, None)
    EVENT_OFFSETS.pop(job_id, None)
    event_broker.delete_job(job_id)
    return {"deleted": True, "job_id": job_id, "status": "deleted"}


def _ensure_original_snapshot(job: dict[str, Any]) -> None:
    if "original_claims" not in job or job.get("original_claims") is None:
        job["original_claims"] = copy.deepcopy(job.get("claims") or [])
    if job.get("original_report") is None:
        job["original_report"] = job.get("report")
    if not job.get("original_executive_summary"):
        job["original_executive_summary"] = extract_executive_summary(
            job.get("original_report") or job.get("report"),
            job.get("executive_summary"),
        )


@app.post("/api/jobs/{job_id}/translate")
@app.post("/api/research/{job_id}/translate")
async def translate_report(job_id: str, payload: TranslationRequest):
    if job_id not in JOBS:
        raise HTTPException(404, "Research job not found")
    job = JOBS[job_id]
    if job["status"] != "completed":
        raise HTTPException(409, "Report translation is available only for completed jobs")
    target_language = normalize_language_code(payload.target_language)
    if target_language is None:
        raise HTTPException(400, f"Unsupported target_language: {payload.target_language}")
    _ensure_original_snapshot(job)
    translations = job.setdefault("translations", {})
    cached = translations.get(target_language)
    result = dict(cached) if isinstance(cached, dict) else translate_job_payload(job, target_language)
    translations[target_language] = result
    job.update(
        {
            "target_language": result["target_language"],
            "language_label": result["language_label"],
            "translation_mode": result["translation_mode"],
            "executive_summary": result["executive_summary"],
            "claims": copy.deepcopy(result["claims"]),
            "report": result["report"],
            "translated_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    # Canonical provenance hash is immutable across translations.
    job["verification_hash"] = job.get("verification_hash") or result["verification_hash"]
    return {
        **job,
        "job_id": job_id,
        "language": result["target_language"],
        "translated": True,
    }


@app.post("/api/research/{job_id}/cancel")
@app.post("/api/jobs/{job_id}/cancel")
async def cancel_research(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "Research job not found")
    job = JOBS[job_id]
    if job["status"] in TERMINAL_STATUSES:
        return {"status": job["status"], "job_id": job_id}
    job["status"] = "cancelled"
    task = JOB_TASKS.pop(job_id, None)
    if task is not None and not task.done():
        task.cancel()
    await event_broker.publish(
        job_id,
        {"type": "status", "status": "cancelled", "message": "Run cancelled by user"},
    )
    return {"status": "cancelled", "job_id": job_id}


@app.get("/api/research/{job_id}/events")
@app.get("/api/jobs/{job_id}/events")
async def stream_events(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "Research job not found")
    return StreamingResponse(
        event_broker.stream(job_id, lambda jid: JOBS.get(jid, {}).get("status", "cancelled")),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/jobs/{job_id}/export")
@app.get("/api/research/{job_id}/export")
async def export_report(
    job_id: str,
    format: Literal["md", "json", "pdf"] = Query(default="md"),
):
    if job_id not in JOBS:
        raise HTTPException(404, "Research job not found")
    job = JOBS[job_id]
    if job["status"] != "completed":
        raise HTTPException(409, "Report export is available only for completed jobs")

    if format == "md":
        content = render_markdown_report(job)
        return Response(
            content=content,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="evidentra-{job_id}.md"'},
        )
    if format == "json":
        content = render_json_audit_trail(job)
        return Response(
            content=content,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="evidentra-{job_id}.json"'},
        )
    pdf_bytes = render_pdf_report(job)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="evidentra-{job_id}.pdf"'},
    )


@app.post("/api/documents")
async def upload_document(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported in this starter")
    upload_dir = Path(settings.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    doc_id = str(uuid4())
    destination = upload_dir / f"{doc_id}.pdf"
    size = 0
    with destination.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > settings.max_upload_mb * 1024 * 1024:
                destination.unlink(missing_ok=True)
                raise HTTPException(413, "PDF exceeds configured upload limit")
            out.write(chunk)
    DOCUMENT_STORE[doc_id] = extract_pdf(str(destination), filename=file.filename)
    DOCUMENT_META[doc_id] = {
        "filename": file.filename,
        "path": str(destination),
        "size_bytes": size,
    }
    chunks = DOCUMENT_STORE[doc_id]
    return {
        "document_id": doc_id,
        "filename": file.filename,
        "pages_extracted": len(chunks),
        "chunks_extracted": len(chunks),
        "bbox_extracted": sum(1 for chunk in chunks if chunk.get("bbox")),
    }


def _resolve_document_for_job(
    job_id: str, filename: str
) -> tuple[str | None, dict[str, Any] | None]:
    """Resolve a citation filename to an uploaded document (prefer job attachments)."""
    job = JOBS.get(job_id, {})
    wanted = filename.strip()
    ordered_ids: list[str] = [str(doc_id) for doc_id in (job.get("document_ids") or [])]
    for source in job.get("sources") or []:
        title = str(source.get("title") or "")
        if source.get("source_type") == "pdf" and title == wanted:
            for doc_id, meta in DOCUMENT_META.items():
                if meta.get("filename") == title and doc_id not in ordered_ids:
                    ordered_ids.append(doc_id)
    for doc_id in DOCUMENT_META:
        if doc_id not in ordered_ids:
            ordered_ids.append(doc_id)

    for doc_id in ordered_ids:
        meta = DOCUMENT_META.get(doc_id)
        if meta and meta.get("filename") == wanted:
            return doc_id, meta
    for doc_id in ordered_ids:
        meta = DOCUMENT_META.get(doc_id)
        if meta and str(meta.get("filename", "")).casefold() == wanted.casefold():
            return doc_id, meta
    for doc_id, chunks in DOCUMENT_STORE.items():
        if chunks and chunks[0].get("title") == wanted:
            return doc_id, DOCUMENT_META.get(doc_id)
    return None, None


def _proof_bbox(chunk: dict[str, Any], page_width: float, page_height: float):
    raw_bbox = chunk.get("bbox")
    if not raw_bbox or len(raw_bbox) != 4:
        return None, None
    bbox = [round(float(value), 2) for value in raw_bbox]
    normalized = chunk.get("normalized_bbox")
    if not normalized or len(normalized) != 4:
        if page_width <= 0 or page_height <= 0:
            normalized = None
        else:
            normalized = [
                round(max(0.0, min(1.0, bbox[0] / page_width)), 6),
                round(max(0.0, min(1.0, bbox[1] / page_height)), 6),
                round(max(0.0, min(1.0, bbox[2] / page_width)), 6),
                round(max(0.0, min(1.0, bbox[3] / page_height)), 6),
            ]
    return bbox, normalized


@app.get("/api/jobs/{job_id}/documents/{filename}/page/{page_number}")
async def get_document_page_proof(
    job_id: str,
    filename: str,
    page_number: int,
    source_id: str | None = Query(default=None),
):
    """Render a PDF page as PNG with bbox metadata for visual citation proof."""
    if job_id not in JOBS:
        raise HTTPException(404, "Research job not found")
    if page_number < 1:
        raise HTTPException(400, "page_number must be >= 1")

    doc_id, meta = _resolve_document_for_job(job_id, filename)
    if not doc_id or not meta or not Path(str(meta.get("path", ""))).exists():
        raise HTTPException(404, "Document page not found")

    chunks = [
        chunk
        for chunk in DOCUMENT_STORE.get(doc_id, [])
        if int(chunk.get("page_number") or chunk.get("page") or 0) == page_number
    ]

    doc = fitz.open(str(meta["path"]))
    try:
        if page_number > doc.page_count:
            raise HTTPException(404, "Page number out of range")
        page = doc[page_number - 1]
        page_width = round(float(page.rect.width), 2)
        page_height = round(float(page.rect.height), 2)
        pixmap = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
        png_bytes = pixmap.tobytes("png")
    finally:
        doc.close()

    primary = next(
        (c for c in chunks if source_id and c.get("source_id") == source_id), None
    )
    if primary is None and chunks:
        primary = chunks[0]

    highlights = []
    chunk_payload = []
    for chunk in chunks:
        bbox, normalized_bbox = _proof_bbox(chunk, page_width, page_height)
        is_primary = primary is not None and chunk.get("source_id") == primary.get("source_id")
        chunk_payload.append(
            {
                "source_id": chunk.get("source_id"),
                "excerpt": chunk.get("excerpt", ""),
                "paragraph_index": chunk.get("paragraph_index"),
                "chunk_index": chunk.get("chunk_index"),
                "char_start": chunk.get("char_start"),
                "char_end": chunk.get("char_end"),
                "bbox": bbox,
                "normalized_bbox": normalized_bbox,
                "page_width": chunk.get("page_width", page_width),
                "page_height": chunk.get("page_height", page_height),
                "is_primary": is_primary,
            }
        )
        if bbox is not None:
            highlights.append(
                {
                    "source_id": chunk.get("source_id"),
                    "excerpt": chunk.get("excerpt", ""),
                    "bbox": bbox,
                    "normalized_bbox": normalized_bbox,
                    "is_primary": is_primary,
                }
            )

    return {
        "job_id": job_id,
        "document_id": doc_id,
        "filename": meta.get("filename") or filename,
        "page_number": page_number,
        "page_width": page_width,
        "page_height": page_height,
        "image": "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii"),
        "mime_type": "image/png",
        "source_id": (primary or {}).get("source_id") if primary else source_id,
        "chunks": chunk_payload,
        "highlights": highlights,
    }
