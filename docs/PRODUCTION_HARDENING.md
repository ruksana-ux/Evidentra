# Production hardening checklist

## Required before real customers
- [ ] Authentication (OIDC/Clerk/Auth0) and authorization on every endpoint.
- [ ] Tenant isolation: derive tenant identity from verified JWT; enforce PostgreSQL RLS.
- [ ] Replace process-local JOBS/EVENTS/QUEUES with durable PostgreSQL job state and Redis Streams or a managed queue.
- [ ] Replace InMemorySaver with LangGraph PostgresSaver; run supported migrations; test crash/restart and resume.
- [ ] Persist documents in private object storage; virus scan, MIME sniff, size/page limits, OCR policy and retention controls.
- [ ] Implement pgvector embeddings and tenant-filtered similarity search; do not query across tenants.
- [ ] Add URL allowlists/SSRF protections, source-domain trust tiers, robots/terms review, timeouts and rate limits.
- [ ] Treat retrieved PDFs/web pages as untrusted data; defend against prompt injection and tool-output instructions.
- [ ] Use structured LLM outputs; validate schemas; never allow model output to execute arbitrary tools.
- [ ] Implement citation entailment checks, source freshness, duplicate detection, conflict resolution and human review.
- [ ] Add retries with backoff, idempotency keys, cancellation, deadlines and per-tenant quotas.
- [ ] Add tracing, structured logs, metrics, token/cost budgets, audit trail and alerting.
- [ ] Add encryption in transit/at rest, secrets manager, backups, restore drills and data deletion workflow.
- [ ] Security test upload handling, authorization, tenant isolation, SSE access and prompt injection.
- [ ] Evaluate on a curated benchmark of tender/policy questions with expert-labelled evidence.

## Current starter limitations
The graph checkpointer, job store, event queues and uploaded document store are in process memory. They reset on restart and do not work across multiple backend workers. PDF text is extracted but not embedded into pgvector yet. The demo verifier deliberately labels extracted excerpts UNVERIFIED instead of claiming they are verified. Replace these parts before production.
