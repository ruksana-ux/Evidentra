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
| **Frontend** | Next.js 16, React 19, TypeScript | Plan approval editor, live SSE timeline, evidence matrix, Visual Document Proof drawer, PDF upload, report exports |
| **Backend API** | FastAPI, Uvicorn, Pydantic v2 | Research job lifecycle, plan approval, SSE streaming, export endpoints |
| **Orchestration** | LangGraph + `AsyncPostgresSaver` | Human-in-the-loop `interrupt()` pause/resume with durable checkpoints |
| **Retrieval** | Tavily Search, PyMuPDF, `all-MiniLM-L6-v2`, pgvector | Web search + 384-dim PDF chunk indexing, bounding-box metadata, and hybrid cosine retrieval |
| **Verification** | Two-stage deterministic verifier + AST/Decimal `math_verifier` + optional live LLM adjudication | Atomic claim decomposition, entailment scoring, deterministic financial reconciliation, conflict detection |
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

## 🧮 Deterministic Math Cross-Checker & Visual Document Proof

Two audit-grade differentiators run on top of the standard verification pipeline:

### 1. Deterministic Numerical & Financial Cross-Checker (`math_verifier`)

`backend/app/services/math_verifier.py` never calls `eval()`. It parses arithmetic with a minimal `ast` allow-list (numeric literals, parentheses, unary `+/-`, binary `+ - * /`) and evaluates with `decimal.Decimal` for exact, reproducible results.

- Extracts currencies and percentages across claims and retrieved PDF/web snippets: `₹`, `$`, `Rs.`, `INR`/`USD`, `Cr`/`Crore`, `Lakh`/`Lac`, `M`/Million, `B`/Billion, and `%`/`percent`.
- Normalizes Indian and Western units deterministically (`₹50 Lakh` = `INR 0.5 Cr` = `INR 5,000,000`) before comparison.
- Reconciles multi-quarter sums (Q1–Q4), line-item breakdowns, and explicit equations (`₹10 Cr + ₹20 Cr = ₹30 Cr`), both internally and across claim vs. source figures.
- Runs last inside `verifier_node` (`score_claim_entailment`) so neither deterministic lexical scoring nor live LLM adjudication can override an arithmetic failure. Contradictions force `CONFLICTING` with `detail: "MATH_DISCREPANCY"`, confidence `>= 0.97`, and a human-readable deterministic calculation breakdown in `math_breakdown` / `math_discrepancies`.

Example breakdown: *"Arithmetic discrepancy in [annual_report.pdf · Page 3]: Q1 (₹1 Cr) + Q2 (₹50 Lakh) + Q3 (₹2 Cr) + Q4 (₹50 Lakh) = ₹4 Cr (computed), but reported total is ₹5 Cr; delta -₹1 Cr."*

### 2. Visual PDF Bounding-Box Citations

- `backend/app/services/pdf.py` extracts `bbox: [x0, y0, x1, y1]` (PDF points), `normalized_bbox` (0–1), `page_width`, and `page_height` for every PDF chunk using PyMuPDF (`page.get_text("dict", sort=True)` line/block coordinates), persisting them alongside the chunk in `document_chunks` (with an automatic `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` migration) and in the in-memory fallback.
- `GET /api/jobs/{job_id}/documents/{filename}/page/{page_number}?source_id=...` renders the exact PDF page to PNG and returns chunk-level bbox metadata plus the rendered page as a data URL.
- In the Next.js **Evidence Verification Matrix**, PDF citation badges (`[Document.pdf · Page X]`) open a **Visual Document Proof** side-drawer showing the rendered page with a translucent amber bounding-box highlight over the exact matched paragraph, the matched excerpt and bbox coordinates, and the deterministic math reconciliation breakdown/discrepancies.
- Supporting PDFs can be uploaded directly from the dashboard before starting a research run (`POST /api/documents` -> `document_ids` passed to `POST /api/research`).

---

## 🖥️ Executive Dashboard (`frontend/`)

The Next.js home dashboard ships an executive dark-slate SaaS interface (`#0B1120` background, subtle glass borders, crisp system typography) while preserving every existing backend API contract and the Visual Document Proof drawer:

- **Top navigation bar**: Evidentra compass logo, active workspace badge (`org_dev_default` by default, configurable via `NEXT_PUBLIC_CLERK_ORG_ID` / `NEXT_PUBLIC_DEFAULT_ORG_ID`), and a live monthly report quota pill (`used / limit reports`) stored per calendar month in `localStorage` (`evidentra:quota:YYYY-MM`, limit from `NEXT_PUBLIC_MONTHLY_REPORT_QUOTA`, default `25`). Opening a shared audit link is read-only and does not consume quota.
- **PDF Evidence Upload dropzone**: Drag-and-drop or click-to-browse zone beside the Research Question composer. Supports multiple PDFs, shows removable file chips with chunk counts, uploads through `POST /api/documents`, and passes `document_ids` to `POST /api/research`.
- **Live Agent Execution Graph**: Horizontal `Planner -> Human Approval -> Web & PDF Research -> Two-Stage Verifier -> Critic Loop -> SHA-256 Synthesizer` pipeline with glowing active/completed node states, status pill, and a collapsible execution log driven by SSE events and job status.
- **Claim Verification Matrix**: Responsive table with emerald `SUPPORTED`, rose `CONFLICTING`, and amber `UNVERIFIED` verdict pills, deterministic math chips/breakdowns, confidence meters, and clickable `[Document.pdf · Page X]` proof triggers that open the Visual Document Proof drawer.
- **Executive actions**: 1-click **Export PDF / Markdown / JSON** (`GET /api/jobs/{job_id}/export?format=...`), **Share Audit Link** (`?job=<job_id>`), copyable SHA-256 provenance bar, expandable source vault, and Markdown report preview. Shared `?job=` links hydrate the completed audit on mount.
- **Stop / Cancel Run**: an active planning, approval, or running job shows a **Stop / Cancel Run** button in the composer that calls `POST /api/research/{job_id}/cancel` (also aliased at `/api/jobs/{job_id}/cancel`), immediately cancels the background task, and emits a terminal `cancelled` SSE status so the UI unlocks cleanly.
- **Always-Visible Toolbar Share & Delete**: whenever a `job_id` exists, the investigation action bar beside **Start autonomous research** / **Stop / Cancel Run** always shows **Share Link** (`POST /api/jobs/{job_id}/share`, copies the share URL and shows a `"Copied!"` toast) and **Delete Job** (`DELETE /api/jobs/{job_id}`, requires confirmation, cancels any active task, clears job state/events, removes `?job=` from the URL, and resets the dashboard).
- **Multilingual Input & 1-Click Report Translator**: choose a **Target report language** beside **Geographic / policy scope** before starting a run, and switch any completed report to another language right from the report header using the **Translate Report** dropdown + button.

### 🌐 Multilingual Due Diligence & 1-Click Report Translator

Evidentra supports **17 domestic Indian and global languages** across input/report targeting and one-click completed-report translation:

| Region | Language codes |
| :--- | :--- |
| India | `en` English, `hi` Hindi, `kn` Kannada, `ta` Tamil, `te` Telugu, `mr` Marathi, `bn` Bengali, `gu` Gujarati, `ml` Malayalam, `pa` Punjabi |
| Global | `es` Spanish, `fr` French, `de` German, `ja` Japanese, `ar` Arabic, `zh` Mandarin, `pt` Portuguese |

- `GET /api/languages` returns the 17 supported codes, English labels, and native names.
- `POST /api/research` accepts an optional `target_language` (default `en`) so synthesis writes the executive summary in the selected language; `POST /api/jobs/{job_id}/translate` (alias `/api/research/{job_id}/translate`) accepts `{"target_language": "hi"}` and returns the translated `executive_summary`, `claims`, rebuilt `report`, `language_label`, `translation_mode`, and unchanged `verification_hash`.
- Translation calls Gemini, OpenAI, or Groq through the same strict **25s timeout** helper (`services/llm.py`) and uses a clean **deterministic offline fallback** when `LLM_PROVIDER=demo`, on rate limits, or on timeout.
- Translated views are derived from canonical `original_report` / `original_claims` / `original_executive_summary` snapshots, so switching languages repeatedly never double-translates. Claim **statuses** (`SUPPORTED` / `CONFLICTING` / `UNVERIFIED`), confidence scores, `evidence_ids`, `[Document.pdf · Page X]` citations, math reconciliation details, and the canonical **SHA-256 verification hash** are always preserved verbatim. Results are cached per language for the lifetime of the job.

Frontend environment variables (see `frontend/.env.example`):

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | FastAPI backend base URL |
| `NEXT_PUBLIC_CLERK_ORG_ID` | — | Active Clerk organization ID shown in the workspace badge |
| `NEXT_PUBLIC_DEFAULT_ORG_ID` | `org_dev_default` | Fallback workspace badge when Clerk org is not configured |
| `NEXT_PUBLIC_MONTHLY_REPORT_QUOTA` | `25` | Monthly report quota shown in the top-bar quota pill |

---

## ⚡ Key Features

- 🧭 **Human-in-the-Loop Research Planning**: FastAPI creates research jobs and pauses LangGraph at `interrupt()` so a reviewer can edit and approve the research plan before execution resumes with the same `thread_id`.
- 🗄️ **Durable LangGraph Checkpointing**: `AsyncPostgresSaver` persists approvals and resumes across restarts when `DATABASE_URL` is configured; `MemorySaver` provides an offline fallback.
- 🌐 **Web + PDF Evidence Retrieval**: Parallel-ready Tavily web search and PyMuPDF page-offset PDF chunking, with `all-MiniLM-L6-v2` (384-dim) pgvector hybrid retrieval.
- 🧪 **Two-Stage Claim Verification**: Decomposes evidence into atomic claims, then scores entailment, numeric contradictions, and polarity conflicts as `SUPPORTED`, `CONFLICTING`, or `UNVERIFIED` with confidence scores and rationales.
- 🧮 **Deterministic Math Verifier**: AST/Decimal financial cross-checker parses `₹`/`$`/`Cr`/`Lakh`/`M`/`B` and percentages, reconciles Q1–Q4, line-item, and explicit-equation arithmetic, and forces `CONFLICTING` with `MATH_DISCREPANCY` plus an exact calculation breakdown when numbers fail.
- 📐 **Visual PDF Bounding-Box Citations**: Every PDF chunk stores `[x0, y0, x1, y1]` bbox, normalized coordinates, and page dimensions; clicking a `[Document.pdf · Page X]` badge opens a Visual Document Proof drawer with an amber highlight overlay and the math reconciliation trail.
- ⏱️ **25s LLM Timeout & Deterministic Synthesis Fallback**: Every Gemini, OpenAI, and Groq call is wrapped in `asyncio.wait_for(..., timeout=25.0)` (with client retries disabled), and `synthesizer_node` automatically falls back to a complete deterministic report plus SHA-256 verification hash on timeout, `429` rate limit, or network error so jobs always reach `completed`.
- 🛑 **Cancel Active Runs**: `POST /api/research/{job_id}/cancel` cancels the tracked background task and publishes a terminal `cancelled` event; the dashboard exposes a **Stop / Cancel Run** button while a job is active.
- 🌐 **17-Language Multilingual Reports & 1-Click Translator**: Target report language selector, localized synthesis summaries, and `POST /api/jobs/{job_id}/translate` with Gemini/OpenAI/Groq or deterministic offline fallback; preserves statuses, citations, and the SHA-256 provenance hash across language switches.
- 🧰 **Always-Visible Share Link & Delete Job Toolbar**: `POST /api/jobs/{job_id}/share` copies a shareable audit URL with a `"Copied!"` toast, and `DELETE /api/jobs/{job_id}` confirms, cancels active work, and resets the dashboard.
- 🔁 **Bounded Critic Loop**: A critic reviews verification gaps and triggers at most one targeted follow-up retrieval loop (`max_critic_loops=1`) before synthesis.
- 🔐 **SHA-256 Provenance**: Computes a canonical tamper-evident hash over `(job_id, thread_id, sorted claims, verdicts, citations)` plus a UTC verification timestamp.
- 📡 **Reconnectable SSE Event Broker**: Upstash Redis Streams under `evidentra:sse:{job_id}` publish and replay events, with an automatic in-memory fallback for local development.
- 🖥️ **Executive Dark-Slate Dashboard**: Sticky top bar with compass logo, workspace badge, and live monthly quota pill; drag-and-drop PDF evidence dropzone; animated horizontal agent execution graph; sleek claim verification matrix table with clickable proof badges and confidence meters.
- 📤 **Executive Report Exports & Sharing**: One-click `md`, `json`, and `pdf` exports include the verification matrix, exact `[filename · Page X]` / URL citations, and provenance hash; Share Audit Link copies a `?job=<job_id>` URL that rehydrates the completed audit.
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
copy .env.example .env.local   # Windows (cp on macOS / Linux)
npm run dev
```

Open http://localhost:3000. `.env.local` can optionally set `NEXT_PUBLIC_CLERK_ORG_ID`, `NEXT_PUBLIC_DEFAULT_ORG_ID`, and `NEXT_PUBLIC_MONTHLY_REPORT_QUOTA` for the top-bar workspace badge and quota pill.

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

Completed jobs can be exported via `GET /api/jobs/{job_id}/export?format=md|json|pdf` (or directly from the dashboard) in their currently selected report language, including:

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
- `CONFLICTING`: retrieved sources materially disagree, or the deterministic math verifier finds an arithmetic mismatch or source-figure contradiction (`detail: "MATH_DISCREPANCY"`).
- `UNVERIFIED`: available evidence does not establish the claim.

These labels are triage signals. They do not replace expert review. Replace the deterministic verifier with stronger entailment checks and human QA before high-stakes use.

---

## 📄 License

Distributed under the Apache-2.0 License. See [`LICENSE`](LICENSE) for more information.

[![DOI](https://img.shields.io/badge/DOI-10.5281/zenodo.25708745-1682D4?style=for-the-badge&logo=zenodo&logoColor=white)](https://doi.org/10.5281/zenodo.25708745)
