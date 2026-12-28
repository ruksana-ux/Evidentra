# Evidentra

[![CI](https://github.com/ruksana-ux/Evidentra/actions/workflows/ci.yml/badge.svg)](https://github.com/ruksana-ux/Evidentra/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![DOI](https://zenodo.org/badge/github/1510009172.svg)](https://doi.org/10.5281/zenodo.25708745)

Evidence-verified autonomous research platform: LangGraph + FastAPI + Next.js.

## Overview
- FastAPI API for creating research jobs, approving plans, streaming job events over SSE, and exporting executive reports (`md`, `json`, `pdf`).
- Durable LangGraph workflow with human-in-the-loop `interrupt()` pause/resume via `AsyncPostgresSaver` (and `MemorySaver` offline fallback).
- Two-stage claim entailment verifier (`SUPPORTED`, `CONFLICTING`, `UNVERIFIED`) with confidence scores, rationales, and a bounded `critic` follow-up loop (`max_critic_loops=1`).
- Tamper-evident `SHA-256` provenance hashes computed over `(job_id, thread_id, sorted claims, verdicts, citations)`.
- Upstash Redis Streams (`evidentra:sse:{job_id}`) event broker with reconnect replay and in-memory fallback.
- PyMuPDF page-offset chunking + `all-MiniLM-L6-v2` (384-dim) `pgvector` hybrid retrieval and Tavily web search.
- Next.js dashboard with plan approval, color-coded evidence matrix, expandable source cards, copyable SHA-256 hash, and 1-click report exports.

> [!NOTE]
> Never treat an automated verification label as legal, financial, or compliance advice without qualified human review. See `docs/PRODUCTION_HARDENING.md` for multi-tenant deployment guidance.

## System Architecture

```mermaid
flowchart LR
    subgraph Client["Frontend"]
        FE["Next.js 16 Frontend - Plan Editor, Evidence Matrix, Exports"]
    end

    subgraph API["API & Event Broker"]
        FA["FastAPI API, SSE Broker, Export Engine (MD / JSON / PDF)"]
    end

    subgraph Graph["LangGraph Stateful Orchestrator"]
        PL["Planner"] --> INT["interrupt() Human Approval"]
        INT --> WR["Web Researcher"]
        INT --> PR["PDF Researcher"]
        WR --> VER["Two-Stage Verifier (SUPPORTED / CONFLICTING / UNVERIFIED)"]
        PR --> VER
        VER --> CR["Critic (max_critic_loops=1)"]
        CR -->|Unverified & loop=0| FU["Follow-up Retrieval"]
        FU --> VER
        CR -->|Done| SYN["Synthesizer + SHA-256 Provenance"]
    end

    subgraph Storage["Storage & Retrieval Layer"]
        PG["Supabase PostgreSQL + pgvector (document_chunks 384-dim)"]
        CP["AsyncPostgresSaver (MemorySaver in demo mode)"]
        RD["Upstash Redis Streams (evidentra:sse:{job_id})"]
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
Then configure `DATABASE_URL` and `REDIS_URL` in `backend/.env`. When `DATABASE_URL` is set and `LLM_PROVIDER!=demo`, Evidentra uses `AsyncPostgresSaver` and `pgvector` automatically; see `docs/PRODUCTION_HARDENING.md` for production hardening checklists.

## Executive Report Exports
Completed jobs can be exported via `GET /api/jobs/{job_id}/export?format=md|json|pdf` (or directly from the dashboard), including:
- Color-coded claim verification matrix (`SUPPORTED`, `CONFLICTING`, `UNVERIFIED`) with confidence scores and rationales
- Exact `[filename · Page X]` PDF and web URL citations
- Canonical `SHA-256` provenance verification hash and UTC timestamp

## Evaluation Benchmark (`evals/`)
Evidentra includes a reproducible 30-case due-diligence verification benchmark (`evals/dataset.json`: 10 `SUPPORTED`, 10 `CONFLICTING`, 10 `UNVERIFIED`) comparing the two-stage verifier against an unverified single-pass baseline:

| Metric | Evidentra Two-Stage Verifier | Unverified Single-Pass Baseline |
| --- | --- | --- |
| Overall Accuracy (30 cases) | **96.7%** (29/30) | 33.3% (10/30) |
| Unsupported-Claim Catch Rate | **95.0%** (19/20) | 0.0% (0/20) |
| `SUPPORTED` (P / R / F1) | 90.9% / 100.0% / 95.2% | 33.3% / 100.0% / 50.0% |
| `CONFLICTING` (P / R / F1) | 100.0% / 90.0% / 94.7% | 0.0% / 0.0% / 0.0% |
| `UNVERIFIED` (P / R / F1) | 100.0% / 100.0% / 100.0% | 0.0% / 0.0% / 0.0% |

Reproduce offline and regenerate `evals/results.json`:
```bash
python evals/run_eval.py
```

## Production Deployment
See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) and [`render.yaml`](render.yaml) for deploying the FastAPI backend on **Render** and the Next.js 16 frontend on **Vercel** with Supabase `pgvector` and Upstash Redis.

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
