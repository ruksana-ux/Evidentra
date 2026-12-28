<div align="center">

# 🧭 Evidentra: Evidence-Verified Autonomous Research & Due Diligence Platform

**Autonomous due diligence with human-in-the-loop plan approval, two-stage claim verification, SHA-256 provenance, and executive report exports.**

[![CI passing](https://img.shields.io/badge/CI-passing-brightgreen?style=for-the-badge&logo=githubactions&logoColor=white)](https://github.com/ruksana-ux/Evidentra/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-005571?style=for-the-badge&logo=fastapi)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?style=for-the-badge&logo=langchain&logoColor=white)](https://www.langchain.com/langgraph)
[![Next.js](https://img.shields.io/badge/Next.js-16-000000?style=for-the-badge&logo=nextdotjs&logoColor=white)](https://nextjs.org/)
[![Supabase](https://img.shields.io/badge/Supabase-PostgreSQL_+_pgvector-3ECF8E?style=for-the-badge&logo=supabase&logoColor=white)](https://supabase.com/)
[![Upstash Redis Streams](https://img.shields.io/badge/Upstash-Redis_Streams-00E9A3?style=for-the-badge&logo=redis&logoColor=black)](https://upstash.com/)
[![Tavily Search](https://img.shields.io/badge/Tavily-Search-FF6B35?style=for-the-badge)](https://tavily.com/)
[![Clerk B2B Auth](https://img.shields.io/badge/Clerk-B2B_Auth-6C47FF?style=for-the-badge)](https://clerk.com/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg?style=for-the-badge)](LICENSE)
[![DOI](https://img.shields.io/badge/DOI-10.5281/zenodo.25708745-1682D4?style=for-the-badge&logo=zenodo&logoColor=white)](https://doi.org/10.5281/zenodo.25708745)

[**🏗️ Architecture**](#-system-architecture) • [**📊 Benchmarks**](#-benchmarks) • [**⚡ Features**](#-key-features) • [**🚀 Quickstart**](#-quickstart)

</div>

---

## 🎥 Demo Preview

```text
┌────────────────────────────────────────────────────────────────────────────────────┐
│  ❓ Research Question                                                              │
│      │                                                                             │
│      ▼                                                                             │
│  🧭 Planner ──► ⏸️ interrupt() Approval ──► Parallel Web & PDF Researchers         │
│                                               ├── 🌐 Tavily web search             │
│                                               └── 📄 PyMuPDF research              │
│      │                                                                             │
│      ▼                                                                             │
│  🧪 Two-Stage Verifier: Decompose ──► Entailment                                  │
│     SUPPORTED · CONFLICTING · UNVERIFIED                                          │
│      │                                                                             │
│      ▼                                                                             │
│  🔁 Critic Loop (max 1) ──► Follow-up Retrieval ──► Two-Stage Verifier            │
│      │                                                                             │
│      ▼                                                                             │
│  🧾 SHA-256 Synthesizer ──► Report + Provenance Hash + MD · JSON · PDF Exports     │
│      │                                                                             │
│      ▼                                                                             │
│  📡 SSE Timeline ──► Next.js Evidence Matrix, Source Cards & Human Review          │
│                                                                                    │
│  Flow: Planner ──► interrupt() Approval ──► Parallel Web & PDF Researchers         │
│        ──► Two-Stage Verifier ──► Critic Loop ──► SHA-256 Synthesizer              │
└────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 🏗️ System Architecture

```mermaid
flowchart LR
    subgraph Client["Frontend"]
        FE["Next.js 16 Frontend · Plan Editor, Evidence Matrix, Exports"]
    end

    subgraph API["API & Event Broker"]
        FA["FastAPI API · SSE Broker · Export Engine (MD / JSON / PDF)"]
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
        AUTH["Clerk B2B Auth (CLERK_JWKS_URL)"]
    end

    FE <-->|"REST + SSE Events"| FA
    FA <-->|"Invoke / Resume (thread_id)"| Graph
    FA <-->|"Publish / Replay"| RD
    FA <-->|"Verify JWT"| AUTH
    Graph <--> CP
    FA <--> PG
    PR <--> PDF
    PDF <--> PG
    WR <--> TAV
```

### 🛠️ Tech Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| **Frontend** | Next.js 16, React 19, TypeScript | Plan approval editor, live SSE timeline, evidence matrix, report exports |
| **Backend API** | FastAPI, Uvicorn, Pydantic v2 | Research job lifecycle, plan approval, SSE streaming, export endpoints |
| **Orchestration** | LangGraph + `AsyncPostgresSaver` | Human-in-the-loop `interrupt()` pause/resume with durable checkpoints |
| **Retrieval** | Tavily Search, PyMuPDF, `all-MiniLM-L6-v2`, pgvector | Web search + 384-dim PDF chunk indexing and hybrid cosine retrieval |
| **Verification** | Two-stage deterministic verifier + optional live LLM adjudication | Atomic claim decomposition, entailment scoring, conflict detection |
| **Event Streaming** | Upstash Redis Streams (`evidentra:sse:{job_id}`) | Reconnectable SSE replay with in-memory fallback |
| **Database** | Supabase PostgreSQL + pgvector | Document chunk embeddings and production persistence |
| **Auth** | Clerk B2B (`CLERK_JWKS_URL`) | JWT verification and multi-tenant organization access |
| **Provenance** | SHA-256 audit hashes + MD / JSON / PDF exports | Tamper-evident verification trail and executive deliverables |

---

## 📊 Benchmarks

### Evaluation Benchmark (`evals/`)

Evidentra ships a reproducible **30-case due-diligence verification benchmark** (`evals/dataset.json`) covering 10 `SUPPORTED`, 10 `CONFLICTING` (PDF vs. web snippets), and 10 `UNVERIFIED` claims with missing evidence. `evals/run_eval.py` executes the production `verifier_node` and compares it against an unverified single-pass baseline that naively marks every drafted claim `SUPPORTED`.

| Metric | Evidentra Two-Stage Verifier | Unverified Single-Pass Baseline | Delta |
| :--- | :--- | :--- | :--- |
| **Overall Accuracy (30 cases)** | **96.7%** (29/30) | 33.3% (10/30) | **+63.3 pts** |
| **Unsupported-Claim Catch Rate** | **95.0%** (19/20) | 0.0% (0/20) | **+95.0 pts** |
| `SUPPORTED` Precision / Recall / F1 | 90.9% / 100.0% / 95.2% | 33.3% / 100.0% / 50.0% | — |
| `CONFLICTING` Precision / Recall / F1 | 100.0% / 90.0% / 94.7% | 0.0% / 0.0% / 0.0% | — |
| `UNVERIFIED` Precision / Recall / F1 | 100.0% / 100.0% / 100.0% | 0.0% / 0.0% / 0.0% | — |

Reproduce the offline deterministic benchmark and regenerate `evals/results.json`:

```bash
python evals/run_eval.py
```

Run the same 30 cases through optional live LLM adjudication (requires `LLM_PROVIDER` and the matching `OPENAI_API_KEY`, `GEMINI_API_KEY`, or `GROQ_API_KEY`):

```bash
python evals/run_eval.py --mode live
```

The verifier falls back to deterministic scoring if a live provider is unavailable, and the report records `mode`, per-class precision/recall/F1, unsupported-claim catch rate, and the baseline comparison.

---

## ⚡ Key Features

- 🧭 **Human-in-the-Loop Research Planning**: FastAPI creates research jobs and pauses LangGraph at `interrupt()` so a reviewer can edit and approve the research plan before execution resumes with the same `thread_id`.
- 🗄️ **Durable LangGraph Checkpointing**: `AsyncPostgresSaver` persists approvals and resumes across restarts when `DATABASE_URL` is configured; `MemorySaver` provides an offline fallback.
- 🌐 **Web + PDF Evidence Retrieval**: Parallel-ready Tavily web search and PyMuPDF page-offset PDF chunking, with `all-MiniLM-L6-v2` (384-dim) pgvector hybrid retrieval.
- 🧪 **Two-Stage Claim Verification**: Decomposes evidence into atomic claims, then scores entailment, numeric contradictions, and polarity conflicts as `SUPPORTED`, `CONFLICTING`, or `UNVERIFIED` with confidence scores and rationales.
- 🔁 **Bounded Critic Loop**: A critic reviews verification gaps and triggers at most one targeted follow-up retrieval loop (`max_critic_loops=1`) before synthesis.
- 🔐 **SHA-256 Provenance**: Computes a canonical tamper-evident hash over `(job_id, thread_id, sorted claims, verdicts, citations)` plus a UTC verification timestamp.
- 📡 **Reconnectable SSE Event Broker**: Upstash Redis Streams under `evidentra:sse:{job_id}` publish and replay events, with an automatic in-memory fallback for local development.
- 📊 **Color-Coded Evidence Matrix**: Next.js dashboard renders plan approval, live node events, verdict pills, confidence scores, expandable source snippets, and copyable SHA-256 hashes.
- 📤 **Executive Report Exports**: One-click `md`, `json`, and `pdf` exports include the verification matrix, exact `[filename · Page X]` / URL citations, and provenance hash.
- 🔐 **Clerk B2B Auth Wiring**: Deployment config supports `CLERK_JWKS_URL` and `DEV_BYPASS_AUTH=false` for production JWT verification and multi-tenant access.
- 🧪 **Offline Verification Benchmark**: 30-case benchmark with per-class precision/recall/F1 and unsupported-claim catch-rate reporting.

> [!NOTE]
> Never treat an automated verification label as legal, financial, or compliance advice without qualified human review. See `docs/PRODUCTION_HARDENING.md` for multi-tenant deployment guidance.

This is a development starter, not a certified production due-diligence product. Replace process-local state, add authentication/tenant isolation, durable storage, rate limits, observability, migrations, and security review before multi-instance production. Never treat an LLM's status label as legal or financial assurance.

---

## 🚀 Quickstart

### Requirements

- Python 3.12+
- Node.js 20.9+
- Docker Desktop (optional for local PostgreSQL / Redis)
- API key for an LLM provider and Tavily for live web search

### 1. Backend setup

```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env   # Windows
# cp .env.example .env   # macOS / Linux
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000/docs

Run the offline backend test suite:

```bash
cd backend
pytest
```

Evidentra runs in deterministic demo mode with `LLM_PROVIDER=demo`, so no API keys or external databases are required for local testing. Set `LLM_PROVIDER` to `openai`, `gemini`, or `groq` with the matching API key to enable LLM synthesis and optional live verifier adjudication. Set `TAVILY_API_KEY` for live web research.

When `DATABASE_URL` (Supabase PostgreSQL + `pgvector`) is configured and `LLM_PROVIDER!=demo`, Evidentra uses `AsyncPostgresSaver` for durable `interrupt()` pause/resume across restarts and indexes PDF chunks (`all-MiniLM-L6-v2`, 384-dim) in `document_chunks` for hybrid cosine retrieval. When `REDIS_URL` (Upstash `rediss://`) is configured, SSE events are published and replayed via Redis Streams under `evidentra:sse:{job_id}`.

### 2. Frontend setup

```bash
cd frontend
npm install
# copy .env.example to .env.local
npm run dev
```

Open http://localhost:3000

### 3. Local infrastructure

```bash
docker compose -f infrastructure/docker-compose.yml up -d
```

Then configure `DATABASE_URL` and `REDIS_URL` in `backend/.env`. When `DATABASE_URL` is set and `LLM_PROVIDER!=demo`, Evidentra uses `AsyncPostgresSaver` and `pgvector` automatically.

### 4. Run the verification benchmark

```bash
python evals/run_eval.py
```

---

## 📤 Executive Report Exports

Completed jobs can be exported via `GET /api/jobs/{job_id}/export?format=md|json|pdf` (or directly from the dashboard), including:

- Color-coded claim verification matrix (`SUPPORTED`, `CONFLICTING`, `UNVERIFIED`) with confidence scores and rationales
- Exact `[filename · Page X]` PDF and web URL citations
- Canonical `SHA-256` provenance verification hash and UTC timestamp

---

## ☁️ Production Deployment

See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) and [`render.yaml`](render.yaml) for step-by-step instructions to deploy the FastAPI backend on **Render** and the Next.js 16 frontend on **Vercel** with Supabase `pgvector`, Upstash Redis, Tavily, Clerk B2B auth, and Gemini/OpenAI/Groq LLM keys.

| Component | Recommended host | Root |
| :--- | :--- | :--- |
| `backend/` FastAPI API | Render | `backend` |
| `frontend/` Next.js 16 | Vercel | `frontend` |
| PostgreSQL + pgvector | Supabase | `infrastructure/postgres/schema.sql` |
| Redis Streams | Upstash | `rediss://` TLS URL |

---

## 🧭 Main Workflow

1. Create a research request.
2. Planner creates sub-questions and the graph pauses at `interrupt()`.
3. User edits and approves the plan.
4. Resume the graph with the same `thread_id`.
5. Web and PDF researchers collect sources; the two-stage verifier labels claims; the critic checks gaps and optionally triggers one follow-up retrieval loop.
6. Synthesizer writes the report and computes the SHA-256 provenance hash.
7. Browser receives progress via SSE (`evidentra:sse:{job_id}`).

---

## 🧾 Evidence Policy

- `SUPPORTED`: at least one cited source directly supports the claim.
- `CONFLICTING`: retrieved sources materially disagree.
- `UNVERIFIED`: available evidence does not establish the claim.

These labels are triage signals. They do not replace expert review. Replace the deterministic verifier with stronger entailment checks and human QA before high-stakes use.

---

## 📄 License

Distributed under the Apache-2.0 License. See [`LICENSE`](LICENSE) for more information.

[![DOI](https://img.shields.io/badge/DOI-10.5281/zenodo.25708745-1682D4?style=for-the-badge&logo=zenodo&logoColor=white)](https://doi.org/10.5281/zenodo.25708745)
