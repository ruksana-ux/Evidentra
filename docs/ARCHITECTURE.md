# Architecture

## Request lifecycle
1. Browser sends a research question to FastAPI.
2. FastAPI creates a research ID and starts LangGraph with a stable thread ID.
3. Planner writes sub-questions.
4. `interrupt()` suspends the graph for human approval.
5. Approval endpoint resumes the same thread with `Command(resume=...)`.
6. Web and PDF research nodes retrieve evidence.
7. Verifier emits claim status and evidence IDs.
8. Critic evaluates gaps; synthesizer assembles a report.
9. Browser receives progress via SSE.

## Why LangGraph
A StateGraph makes execution explicit and inspectable. A checkpointer stores graph snapshots by thread ID; interrupts pause execution and allow a human decision before resuming. This starter uses InMemorySaver only for local development. Use a PostgreSQL-backed checkpointer for durable production workflows.

## Evidence design
Every evidence item has a stable source_id, source type, title, URL or page number, and excerpt. A claim points to evidence IDs. Store full documents separately from extracted chunks. Keep original file hash, ingestion timestamp, tenant ID, permissions and source metadata.

## Production topology
Next.js -> API gateway/auth -> FastAPI API -> durable job queue/event stream -> LangGraph workers -> PostgreSQL/Supabase pgvector + object storage + external search APIs. Redis is for coordination and transient event delivery, not the only durable record.
