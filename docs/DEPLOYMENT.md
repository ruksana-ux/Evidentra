# Production Deployment Guide (Render + Vercel)

This guide covers deploying Evidentra's FastAPI backend on **Render** and Next.js 16 frontend on **Vercel**, backed by **Supabase PostgreSQL + pgvector** and **Upstash Redis**.

---

## 1. Prerequisites

1. **Supabase PostgreSQL + `pgvector`**:
   - Create a Supabase project and copy the connection string (`DATABASE_URL`).
   - Run `infrastructure/postgres/schema.sql` in the Supabase SQL Editor to enable the `vector` extension and create `document_chunks` (384-dim).
2. **Upstash Redis**:
   - Create a Redis database on Upstash and copy the `rediss://` TLS URL (`REDIS_URL`).
   - All Evidentra SSE streams are isolated under `evidentra:sse:{job_id}`.
3. **API Keys**:
   - `TAVILY_API_KEY` for live web research.
   - `GEMINI_API_KEY` (or `OPENAI_API_KEY` / `GROQ_API_KEY`) matching `LLM_PROVIDER`.
   - `CLERK_JWKS_URL` for JWT verification in multi-tenant production.

---

## 2. Deploy Backend on Render (`backend/`)

Evidentra includes a root [`render.yaml`](../render.yaml) Blueprint:

1. In the Render Dashboard, click **New +** -> **Blueprint** and connect `ruksana-ux/Evidentra`.
2. Render detects `render.yaml` (`rootDir: backend`, `healthCheckPath: /health`, `uvicorn app.main:app --host 0.0.0.0 --port $PORT`).
3. Set the required environment variables in Render:
   - `DATABASE_URL` = your Supabase PostgreSQL URI
   - `REDIS_URL` = your Upstash `rediss://` URI
   - `LLM_PROVIDER` = `gemini` (or `openai` / `groq`)
   - `GEMINI_API_KEY` = your Gemini API key
   - `TAVILY_API_KEY` = your Tavily API key
   - `CLERK_JWKS_URL` = your Clerk JWKS endpoint
   - `DEV_BYPASS_AUTH` = `false`
   - `FRONTEND_ORIGIN` = `https://<your-vercel-domain>.vercel.app`
4. Trigger deploy and verify `https://<your-render-service>.onrender.com/health` returns `{"status":"ok","service":"evidentra-api"}`.

---

## 3. Deploy Frontend on Vercel (`frontend/`)

1. In the Vercel Dashboard, click **Add New...** -> **Project** and import `ruksana-ux/Evidentra`.
2. Set **Root Directory** to `frontend`.
3. Add environment variable:
   - `NEXT_PUBLIC_API_URL` = `https://<your-render-service>.onrender.com`
4. Click **Deploy**.
5. Copy the resulting Vercel URL (`https://<your-vercel-domain>.vercel.app`) back into Render's `FRONTEND_ORIGIN` variable so CORS allows SSE and export downloads.
