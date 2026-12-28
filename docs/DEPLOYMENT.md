# Production Deployment Guide (Render + Vercel)

This guide walks through deploying Evidentra's FastAPI backend on **Render** and the Next.js 16 frontend on **Vercel**, backed by **Supabase PostgreSQL + pgvector**, **Upstash Redis Streams**, **Tavily Search**, **Clerk B2B Auth**, and an LLM provider.

---

## 1. Prerequisites

1. **Supabase PostgreSQL + `pgvector`**
   - Create a Supabase project.
   - Open the SQL Editor and run `infrastructure/postgres/schema.sql` to enable the `vector` extension and create the 384-dim `document_chunks` table.
   - Copy the PostgreSQL connection URI for `DATABASE_URL` (use the pooler/session connection string supported by `psycopg`).
2. **Upstash Redis**
   - Create a Redis database on Upstash.
   - Copy the TLS URL (`rediss://...`) for `REDIS_URL`.
   - Evidentra isolates SSE streams under `evidentra:sse:{job_id}`.
3. **API Keys**
   - `TAVILY_API_KEY` for live web research.
   - `GEMINI_API_KEY` (or `OPENAI_API_KEY` / `GROQ_API_KEY`) matching `LLM_PROVIDER`.
   - `CLERK_JWKS_URL` for Clerk B2B JWT verification in production.
4. **GitHub repository**
   - Push the repository to `https://github.com/ruksana-ux/Evidentra` with branch `main`.

---

## 2. Deploy Backend on Render (`backend/`)

Evidentra includes a root [`render.yaml`](../render.yaml) Blueprint with `rootDir: backend`, `healthCheckPath: /health`, and the service startup command.

### Option A — Render Blueprint (recommended)

1. Sign in to the [Render Dashboard](https://dashboard.render.com/).
2. Click **New +** → **Blueprint**.
3. Connect the GitHub repository `ruksana-ux/Evidentra`.
4. Render detects the root `render.yaml` and proposes the `evidentra-api` Python web service:
   - **Root Directory:** `backend`
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path:** `/health`
5. Click **Apply** and enter the secret environment variables in the Render service's **Environment** tab:

| Key | Required | Value / Notes |
| :--- | :---: | :--- |
| `DATABASE_URL` | Yes | Supabase PostgreSQL URI |
| `REDIS_URL` | Yes | Upstash `rediss://...` TLS URI |
| `TAVILY_API_KEY` | Yes | Tavily API key |
| `LLM_PROVIDER` | Yes | `gemini`, `openai`, or `groq` |
| `GEMINI_API_KEY` | Yes* | Gemini API key (*or the key matching `LLM_PROVIDER`) |
| `OPENAI_API_KEY` | Optional | OpenAI API key |
| `GROQ_API_KEY` | Optional | Groq API key |
| `CLERK_JWKS_URL` | Yes | Clerk JWKS endpoint, e.g. `https://<clerk-domain>/.well-known/jwks.json` |
| `DEV_BYPASS_AUTH` | Yes | `false` in production |
| `FRONTEND_ORIGIN` | Yes | `https://<your-vercel-domain>.vercel.app` |
| `APP_ENV` | Yes | `production` |

6. Trigger **Manual Deploy** → **Deploy latest commit**.
7. Verify the deployed API health check:

```bash
curl https://<your-render-service>.onrender.com/health
# {"status":"ok","service":"evidentra-api"}
```

### Option B — Manual Web Service

1. In Render, click **New +** → **Web Service** and connect `ruksana-ux/Evidentra`.
2. Set **Root Directory** to `backend`, **Runtime** to `Python`, **Build Command** to `pip install -r requirements.txt`, and **Start Command** to `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
3. Set **Health Check Path** to `/health`.
4. Add the same environment variables listed in the table above, with `DEV_BYPASS_AUTH=false`.
5. Click **Create Web Service** and wait for the deploy to become live.

> Keep `LLM_PROVIDER` different from `demo` in production so LangGraph uses `AsyncPostgresSaver` with `DATABASE_URL` for durable human-approval resumes.

---

## 3. Deploy Frontend on Vercel (`frontend/`)

1. Sign in to the [Vercel Dashboard](https://vercel.com/dashboard).
2. Click **Add New...** → **Project**.
3. Import the GitHub repository `ruksana-ux/Evidentra`.
4. Configure the project:
   - **Framework Preset:** Next.js
   - **Root Directory:** `frontend`
   - **Build Command:** `npm run build`
   - **Install Command:** `npm install`
5. Add the production environment variable:
   - `NEXT_PUBLIC_API_URL` = `https://<your-render-service>.onrender.com`
6. Click **Deploy**.
7. Copy the resulting Vercel URL (`https://<your-vercel-domain>.vercel.app`).
8. Return to Render → `evidentra-api` → **Environment** and set `FRONTEND_ORIGIN` to that exact Vercel URL, then save and redeploy the backend so CORS allows REST, SSE, and export downloads.

---

## 4. Post-Deploy Verification

1. Open the Vercel frontend URL and start a research request.
2. Confirm the dashboard pauses at the plan approval interrupt.
3. Approve the plan and confirm SSE node events stream to the timeline.
4. Confirm the completed job renders verdict pills (`SUPPORTED`, `CONFLICTING`, `UNVERIFIED`), source cards, a 64-character SHA-256 hash, and MD/JSON/PDF export links.
5. Check Render logs for successful `/health` checks and no CORS/SSE errors.

## 5. Troubleshooting

- **CORS or SSE errors:** Confirm Render `FRONTEND_ORIGIN` exactly matches the Vercel origin (`https://...`, no trailing slash) and redeploy the backend.
- **Jobs reset on restart:** Confirm `DATABASE_URL` is set and `LLM_PROVIDER` is not `demo` so `AsyncPostgresSaver` is active.
- **No live web results:** Confirm `TAVILY_API_KEY` is set on Render.
- **LLM calls fail:** Confirm `LLM_PROVIDER` matches the configured API key and model provider.
