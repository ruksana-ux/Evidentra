# Frontend
Install Node.js 20.9+, copy `.env.example` to `.env.local`, run `npm install` and `npm run dev`.
The page uses native EventSource for SSE. For authenticated deployments, use a short-lived stream token or a fetch-based SSE client that can attach authorization headers; native EventSource cannot set arbitrary headers.
