# Antigravity setup — beginner steps

1. Extract `Evidentra.zip` to a simple path such as `C:\AI-Projects\Evidentra`.
2. Open Antigravity and choose Open Folder. Select the extracted `Evidentra` folder (the root, not backend or frontend alone).
3. Open the integrated terminal.
4. Start backend:
   - `cd backend`
   - `python -m venv .venv`
   - `.venv\\Scripts\\Activate.ps1` (PowerShell)
   - `pip install -r requirements.txt`
   - Copy `.env.example` to `.env`
   - `uvicorn app.main:app --reload --port 8000`
5. Open a second terminal for frontend:
   - `cd frontend`
   - Copy `.env.example` to `.env.local`
   - `npm install`
   - `npm run dev`
6. Open `http://localhost:3000`.
7. Start with the prefilled tender-analysis question. In demo mode, the app demonstrates the planner, human approval, graph execution and report lifecycle without pretending it has live web evidence.
8. To enable web search, add your Tavily key to `backend/.env`. To enable model calls, set `LLM_PROVIDER=openai` and add `OPENAI_API_KEY`.
9. Do not paste API keys into source code or commit `.env` files.

## Antigravity prompt
Read README.md, docs/ARCHITECTURE.md and docs/PRODUCTION_HARDENING.md first. Explain the repository structure to me as a beginner. Then help me run the backend and frontend separately. Do not rewrite working files without explaining the change. Implement one feature at a time, add tests, and never claim production readiness unless the production-hardening checklist has been completed and tested.
