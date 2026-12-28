import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from langgraph.types import Command

from app.core.config import settings
import app.graph.workflow as workflow_module
from app.schemas.research import PlanApproval, ResearchCreate
from app.services.events import event_broker
from app.services.export import (
    render_json_audit_trail,
    render_markdown_report,
    render_pdf_report,
)
from app.services.pdf import extract_pdf

JOBS: dict[str, dict] = {}
DOCUMENT_STORE: dict[str, list[dict]] = {}
EVENT_OFFSETS: dict[str, int] = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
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

        all_events = result.get("events", [])
        offset = EVENT_OFFSETS.get(job_id, 0)
        for event in all_events[offset:]:
            await event_broker.publish(job_id, event)
        EVENT_OFFSETS[job_id] = len(all_events)

        snapshot = await active_graph.aget_state(config)
        if snapshot and snapshot.next:
            job["status"] = "awaiting_approval"
            job["plan"] = snapshot.values.get("plan", [])
            await event_broker.publish(
                job_id,
                {
                    "type": "status",
                    "status": "awaiting_approval",
                    "message": "Review and approve the research plan",
                },
            )
        else:
            job["status"] = "completed" if result.get("report") else "cancelled"
            job["report"] = result.get("report")
            job["claims"] = result.get("claims", [])
            job["sources"] = result.get("web_evidence", []) + result.get("pdf_evidence", [])
            job["verification_hash"] = result.get("verification_hash")
            job["verified_at"] = result.get("verified_at")
            await event_broker.publish(
                job_id,
                {
                    "type": "result",
                    "status": job["status"],
                    "message": "Workflow finished",
                    "report": job.get("report"),
                    "verification_hash": job.get("verification_hash"),
                },
            )
    except Exception as exc:
        job["status"] = "failed"
        await event_broker.publish(job_id, {"type": "error", "message": str(exc)})


@app.get("/health")
async def health():
    return {"status": "ok", "service": "evidentra-api"}


@app.post("/api/research")
async def create_research(payload: ResearchCreate):
    job_id = str(uuid4())
    JOBS[job_id] = {
        "id": job_id,
        "question": payload.question,
        "scope": payload.scope,
        "status": "planning",
        "report": None,
        "claims": [],
        "sources": [],
        "verification_hash": None,
        "verified_at": None,
    }
    EVENT_OFFSETS[job_id] = 0
    event_broker.init_job(job_id)
    initial = {
        "research_id": job_id,
        "question": payload.question,
        "scope": payload.scope,
        "document_ids": payload.document_ids,
    }
    asyncio.create_task(run_graph(job_id, initial=initial))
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
    asyncio.create_task(
        run_graph(
            job_id,
            command=Command(
                resume={
                    "approved": True,
                    "sub_questions": payload.sub_questions,
                    "constraints": payload.constraints,
                }
            ),
        )
    )
    return {"status": "running"}


@app.get("/api/research/{job_id}/events")
@app.get("/api/jobs/{job_id}/events")
async def stream_events(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "Research job not found")
    return StreamingResponse(
        event_broker.stream(job_id, lambda jid: JOBS[jid]["status"]),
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
    return {
        "document_id": doc_id,
        "filename": file.filename,
        "pages_extracted": len(DOCUMENT_STORE[doc_id]),
    }
