from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pathlib import Path
from uuid import uuid4
import asyncio, json, shutil
from app.core.config import settings
from app.schemas.research import ResearchCreate, PlanApproval
from app.graph.workflow import graph
from app.services.pdf import extract_pdf
from langgraph.types import Command

app = FastAPI(title="Evidentra API", version="0.1.0")
app.add_middleware(
    CORSMiddleware, allow_origins=[settings.frontend_origin],
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"]
)

JOBS: dict[str, dict] = {}
DOCUMENT_STORE: dict[str, list[dict]] = {}
EVENTS: dict[str, list[dict]] = {}
EVENT_OFFSETS: dict[str, int] = {}
QUEUES: dict[str, asyncio.Queue] = {}

def publish(job_id: str, event: dict):
    EVENTS.setdefault(job_id, []).append(event)
    q = QUEUES.get(job_id)
    if q:
        q.put_nowait(event)

async def run_graph(job_id: str, initial=None, command=None):
    job = JOBS[job_id]
    config = {"configurable": {"thread_id": job_id}}
    try:
        if command is not None:
            result = await graph.ainvoke(command, config=config)
        else:
            result = await graph.ainvoke(initial, config=config)
        all_events = result.get("events", [])
        offset = EVENT_OFFSETS.get(job_id, 0)
        for event in all_events[offset:]:
            publish(job_id, event)
        EVENT_OFFSETS[job_id] = len(all_events)
        snapshot = await graph.aget_state(config)
        if snapshot and snapshot.next:
            job["status"] = "awaiting_approval"
            job["plan"] = snapshot.values.get("plan", [])
            publish(job_id, {"type":"status","status":"awaiting_approval","message":"Review and approve the research plan"})
        else:
            job["status"] = "completed" if result.get("report") else "cancelled"
            job["report"] = result.get("report")
            job["claims"] = result.get("claims", [])
            publish(job_id, {"type":"result","status":job["status"],"message":"Workflow finished","report":job.get("report")})
    except Exception as exc:
        job["status"] = "failed"
        publish(job_id, {"type":"error","message":str(exc)})

@app.get("/health")
async def health():
    return {"status":"ok","service":"evidentra-api"}

@app.post("/api/research")
async def create_research(payload: ResearchCreate):
    job_id = str(uuid4())
    JOBS[job_id] = {"id":job_id,"question":payload.question,"scope":payload.scope,"status":"planning","report":None,"claims":[]}
    EVENTS[job_id] = []
    EVENT_OFFSETS[job_id] = 0
    QUEUES[job_id] = asyncio.Queue()
    initial = {"research_id":job_id,"question":payload.question,"scope":payload.scope,"document_ids":payload.document_ids}
    asyncio.create_task(run_graph(job_id, initial=initial))
    return {"research_id":job_id,"status":"planning","events_url":f"/api/research/{job_id}/events"}

@app.get("/api/research/{job_id}")
async def get_research(job_id: str):
    if job_id not in JOBS: raise HTTPException(404, "Research job not found")
    return JOBS[job_id]

@app.post("/api/research/{job_id}/approve")
async def approve_plan(job_id: str, payload: PlanApproval):
    if job_id not in JOBS: raise HTTPException(404, "Research job not found")
    if JOBS[job_id]["status"] != "awaiting_approval":
        raise HTTPException(409, "Job is not waiting for plan approval")
    if not payload.approved:
        JOBS[job_id]["status"] = "cancelled"
        publish(job_id, {"type":"status","status":"cancelled","message":"User rejected the plan"})
        return {"status":"cancelled"}
    JOBS[job_id]["status"] = "running"
    asyncio.create_task(run_graph(job_id, command=Command(resume={
        "approved":True, "sub_questions":payload.sub_questions,
        "constraints":payload.constraints
    })))
    return {"status":"running"}

@app.get("/api/research/{job_id}/events")
async def stream_events(job_id: str):
    if job_id not in JOBS: raise HTTPException(404, "Research job not found")
    async def event_stream():
        # Replay current in-memory events, then stream new events.
        for item in EVENTS.get(job_id, []):
            yield f"data: {json.dumps(item)}\n\n"
        q = QUEUES.setdefault(job_id, asyncio.Queue())
        while JOBS[job_id]["status"] not in ("completed","failed","cancelled"):
            try:
                item = await asyncio.wait_for(q.get(), timeout=15)
                yield f"data: {json.dumps(item)}\n\n"
            except asyncio.TimeoutError:
                yield ": keep-alive\n\n"
        yield "event: done\ndata: {}\n\n"
    return StreamingResponse(event_stream(), media_type="text/event-stream",
        headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})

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
    DOCUMENT_STORE[doc_id] = extract_pdf(str(destination))
    return {"document_id":doc_id,"filename":file.filename,"pages_extracted":len(DOCUMENT_STORE[doc_id])}
