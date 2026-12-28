# Evidentra

[![CI](https://github.com/ruksana-ux/Evidentra/actions/workflows/ci.yml/badge.svg)](https://github.com/ruksana-ux/Evidentra/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![DOI](https://zenodo.org/badge/github/1510009172.svg)](https://doi.org/10.5281/zenodo.25708745)

Evidence-verified autonomous research platform: LangGraph + FastAPI + Next.js.

## What this starter includes
- FastAPI API for creating research jobs, approving plans, and streaming job events over SSE.
- LangGraph workflow with a human approval interrupt.
- Planner, web researcher, PDF researcher, verifier, critic, and synthesizer nodes.
- Tavily web search integration and PDF text extraction.
- Claim-level evidence status model: SUPPORTED, CONFLICTING, UNVERIFIED.
- Next.js dashboard with plan approval and live event timeline.
- PostgreSQL schema with pgvector extension and Docker Compose for local infrastructure.

## Important maturity note
This is a development starter, not a certified production due-diligence product. The included event broker and local job registry are process-local to make the first run easy. Before multi-instance production, replace them with Redis Streams/PubSub or a durable event table, add authentication/tenant isolation, durable upload storage, rate limits, observability, migrations, and security review. Never treat an LLM's status label as legal or financial assurance.

## System Architecture

```mermaid
flowchart LR
    subgraph Client["Frontend"]
        FE["Next.js 16 Frontend<br/>(Plan Approval Editor & Live SSE Timeline)"]
    end

    subgraph API["API & Event Broker"]
        FA["FastAPI API & SSE Event Broker"]
    end

    subgraph Graph["LangGraph Stateful Orchestrator"]
        PL["Planner"] --> INT["interrupt() Human Approval"]
        INT --> WR["Web Researcher"]
        INT --> PR["PDF Researcher"]
        WR --> VER["Verifier<br/>[SUPPORTED / CONFLICTING / UNVERIFIED]"]
        PR --> VER
        VER --> CR["Critic"]
        CR --> SYN["Synthesizer"]
    end

    subgraph Storage["Storage & Retrieval Layer"]
        PG["Supabase PostgreSQL + pgvector<br/>(document_chunks 384-dim)"]
        CP["AsyncPostgresSaver<br/>(MemorySaver in demo mode)"]
        RD["Upstash Redis Streams<br/>(evidentra:sse:{job_id})"]
        PDF["PyMuPDF + all-MiniLM-L6-v2"]
        TAV["Tavily Search Service"]
    end

    FE <-->|"REST + SSE Events"| FA
    FA <-->|"Invoke / Resume (thread_id)"| Graph
    FA <-->|"Publish / Replay"| RD
    Graph <--> CP
    FA <--> PG
    PR <--> PDF
    PDF <--> PG
    WR <--> TAV
```

## Requirements
- Python 3.12+
- Node.js 20.9+
- Docker Desktop (optional for local PostgreSQL/Redis)
- API key for an LLM provider and Tavily for live web search

## Backend
```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env   # Windows
# cp .env.example .env   # macOS/Linux
uvicorn app.main:app --reload --port 8000
```
Open http://localhost:8000/docs

Run the offline backend test suite:
```bash
cd backend
pytest
```

The graph has a deterministic demo mode when `LLM_PROVIDER=demo`; this allows you to test the workflow without API keys or external databases. Set `LLM_PROVIDER` to `openai`, `gemini`, or `groq` with the corresponding API key (`OPENAI_API_KEY`, `GEMINI_API_KEY`, or `GROQ_API_KEY`) to enable LLM synthesis. Set `TAVILY_API_KEY` for live web research.

When `DATABASE_URL` is configured (e.g. Supabase PostgreSQL + `pgvector`) and `LLM_PROVIDER!=demo`, Evidentra uses `AsyncPostgresSaver` for durable `interrupt()` pause/resume across restarts and indexes PDF chunks (`all-MiniLM-L6-v2`, 384-dim) in `document_chunks` for hybrid cosine similarity retrieval. When `REDIS_URL` is configured (e.g. Upstash `rediss://`), SSE events are published and replayed via Redis Streams under `evidentra:sse:{job_id}`.

## Frontend
```bash
cd frontend
npm install
# copy .env.example to .env.local
npm run dev
```
Open http://localhost:3000

## Local infrastructure
```bash
docker compose -f infrastructure/docker-compose.yml up -d
```
Then configure `DATABASE_URL` and `REDIS_URL` in backend/.env. The starter currently uses the in-process graph checkpointer for the simplest first run; see `docs/PRODUCTION_HARDENING.md` before deploying. Add a compatible LangGraph Postgres checkpointer and run migrations before enabling durable pause/resume in production.

## Main workflow
1. Create a research request.
2. Planner creates sub-questions and the graph pauses at `interrupt()`.
3. User edits/approves the plan.
4. Resume the graph with the same `thread_id`.
5. Research nodes collect sources; verifier labels claims; critic checks gaps; synthesizer writes the report.
6. Browser receives progress via SSE.

## Evidence policy
- SUPPORTED: at least one cited source directly supports the claim.
- CONFLICTING: retrieved sources materially disagree.
- UNVERIFIED: available evidence does not establish the claim.
These labels are triage signals. They do not replace expert review. The demo verifier is intentionally conservative and should be replaced with stronger entailment checks and human QA before high-stakes use.
