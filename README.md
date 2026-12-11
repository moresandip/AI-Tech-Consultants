# AI Tech Consultant

An end-to-end **AI Tech Consultant** built for software and SaaS agencies supporting **Brilliant Directories** clients. Instead of three disconnected chatbots, one shared **Knowledge Brain API** powers customer support email drafting and meeting-to-scope estimation with zero duplicated retrieval logic.

```text
  [ Task 1: Knowledge Brain :8001 ]  (Python · FastAPI · Hybrid FTS5 + Vector · Claude Vision)
           ^                   ^
           | HTTP REST         | HTTP REST
  [ Task 2: Inbox Agent :8002 ]   [ Task 3: Meeting to Scope :8003 ]
  (TypeScript · Express · Zod)    (Python · FastAPI · Multi-Agent)
           ^                   ^                   ^
           +------------- [ Unified React UI :5173 ] -------------+
```

## Architecture & Services

| Component | Stack & Storage | Port | Core Capabilities |
| :--- | :--- | :---: | :--- |
| **[Task 1 — Knowledge Brain](task1-knowledge-brain/)** | Python 3.12 · FastAPI · SQLite (FTS5 + Vectors) | `:8001` | Polite resumable sitemap crawler, HTML/table/screenshot Vision parsing, hybrid RRF search, source citations, daily sync, and human escalation |
| **[Task 2 — Inbox Agent](task2-inbox-agent/)** | TypeScript · Express · `node:sqlite` · Zod | `:8002` | 7-category triage, Anthropic `tool_use` KB lookup, prompt-injection isolation, feedback-driven prompt learning, and 20-approval autonomy with safety locks |
| **[Task 3 — Meeting to Scope](task3-meeting-to-scope/)** | Python 3.12 · FastAPI · SQLite | `:8003` | Staged long-transcript chunking, Task 1 feasibility checks, 10-section SOW, Low/Likely/High estimates, approved-baseline diffing, and `409` approval gate |
| **[Unified Web UI](ui/)** | React 19 · Vite · TypeScript | `:5173` | 3 screens (Knowledge Chat, Inbox Review, Scope Builder) with live service health pills and explicit failure banners |

## Key Engineering & Safety Highlights
- **Multimodal & Verified Grounding:** Screenshot UI labels are indexed alongside article sections; unsupported queries return `insufficient_evidence` and open an expert escalation whose resolved answer is promoted into retrieval.
- **Strict Policy & Approval Controls:** High-risk email categories (`refund_cancellation`, `complaint`, `quote_request`, `project_request`) stay human-locked even after 20 unedited approvals; unapproved Task 3 proposals return `409 Conflict` on send.
- **Resilient Cross-Service Fallbacks:** If Task 1 (`:8001`) goes offline, Task 2 and Task 3 surface explicit unavailability states rather than fabricating product guidance.

## Quick Start

### 1. Prerequisites
- **Python 3.12+** via [`uv`](https://docs.astral.sh/uv/) and **Node.js 24+** (`node:sqlite` built-in)
- **Anthropic API Key** (for live Claude calls and Vision extraction; deterministic offline fallbacks work without a key)

### 2. Configure Environment
```powershell
Copy-Item .env.example .env
# Edit .env and set ANTHROPIC_API_KEY=sk-ant-...
```

### 3. Run Everything with One Command
```powershell
.\start.ps1 -Install   # First-time setup (installs Python venvs + npm packages and launches all services)
.\start.ps1            # Subsequent runs
```

Open **Web UI:** `http://localhost:5173` · **Task 1 Docs:** `http://localhost:8001/docs` · **Task 2 Health:** `http://localhost:8002/health` · **Task 3 Docs:** `http://localhost:8003/docs`

## Tests, Evaluations & Daily Sync

```powershell
# Run all unit/integration tests across Tasks 1, 2, 3 and build the UI
.\run_all_tests.ps1

# Run evaluation suites (start Task 1 on :8001 first for Task 2 & Task 3)
cd task1-knowledge-brain; .\.venv\Scripts\python.exe -m evaluation.run_evals
cd ..\task2-inbox-agent; npm run eval
cd ..\task3-meeting-to-scope; .\.venv\Scripts\python.exe -m evaluation.run_evals

# Run incremental sitemap sync manually
cd ..\task1-knowledge-brain; .\.venv\Scripts\python.exe -m ingestion.daily_sync --limit 25
```

## Documentation

| Document | Purpose |
| :--- | :--- |
| **[DESIGN.md](DESIGN.md)** | Business problem, architecture diagram, DB/model choices, Task 1–3 design, dropped features, limitations |
| **[EVALS.md](EVALS.md)** | Evaluation methodology, 22+ cases/task, chunking benchmark, measured metrics, real failures & fixes |
| **[AI_LOG.md](AI_LOG.md)** | 5 impactful AI prompts/decisions and 1 rejected AI implementation with fix |
| **[shared-docs/api-contract.md](shared-docs/api-contract.md)** | Shared Task 1 HTTP REST contract consumed by Tasks 2 and 3 |
| **[shared-docs/demo-walkthrough.md](shared-docs/demo-walkthrough.md)** | 10-minute walkthrough script covering all 3 tasks and failure cases |
