# Shared Knowledge Brain API Contract (v0.1)

Tasks 2 (TypeScript Inbox Agent) and 3 (Python Meeting-to-Scope) consume Task 1 exclusively over HTTP using this contract. Neither downstream service reads Task 1's SQLite database or imports Task 1 modules.

## Authentication & Tracing
- Optional Header: `X-API-Key: <KNOWLEDGE_BRAIN_API_KEY>` (enforced when provided; defaults to `local-dev-token` in `.env.example`).
- Tracing Header: `X-Request-ID` echoed back in all responses and logged to Task 1 `audit_logs`.

## Core Endpoints

### `POST /query`
Request:
```json
{
  "question": "How do I upload a website logo?",
  "context": "Optional thread or project context",
  "top_k": 6,
  "retrieval_mode": "hybrid",
  "model": "claude-sonnet-5-5",
  "auto_escalate": true
}
```
Response (`200 OK`):
```json
{
  "request_id": "req-a1b2c3d4",
  "answer": "...",
  "status": "answered",
  "sources": [
    {
      "article_id": "bd-1200000101",
      "title": "How to Upload or Change Your Website Logo",
      "url": "https://support.brilliantdirectories.com/support/solutions/articles/1200000101-how-to-upload-and-change-website-logo",
      "section_heading": "Uploading a Header Logo",
      "relevance": 0.87,
      "excerpt": "..."
    }
  ],
  "images": [],
  "confidence": 0.86,
  "needs_human": false,
  "escalation_id": null,
  "missing_info": null,
  "model": "claude-sonnet-5-5",
  "retrieval_mode": "hybrid",
  "latency_ms": 420.5,
  "cost_usd": 0.0012
}
```

### Other Endpoints
- `GET /health` — Readiness, active articles/chunks, open escalations, Anthropic key status.
- `POST /ingestion/run` — Trigger `live_sitemap` or `seed` ingestion in the background.
- `GET /ingestion/status` — Latest job counters (`added`, `updated`, `removed`, `unchanged`, `failed`) and manifest counts.
- `GET /escalations`, `POST /escalations`, `POST /escalations/{id}/resolve` — Create and resolve human expert tasks, promoting approved answers to versioned `expert_knowledge`.
- `POST /articles/{id}/rollback` — Restore prior archived article revision.
