# AI Tech Consultant

A connected three-service system for a Brilliant Directories SaaS & web consulting agency:

1. **Task 1 — Knowledge Brain (`task1-knowledge-brain/`, Python + FastAPI, `:8001`)**: Polite, resumable sitemap crawler, Freshdesk HTML + screenshot vision parser, heading-aware chunking, hybrid retrieval (SQLite FTS5 + dense vector RRF), source citations, daily incremental sync, and human expert escalation.
2. **Task 2 — Inbox Agent (`task2-inbox-agent/`, TypeScript + Express, `:8002`)**: Consumes Task 1 over HTTP, classifies 7 customer email categories, drafts Zod-validated replies with prompt-injection guards, tracks human edits/approvals, and enforces the 20-consecutive-approval rule with safety blocks on financial/complaint categories.
3. **Task 3 — Meeting to Scope (`task3-meeting-to-scope/`, Python + FastAPI, `:8003`)**: Staged long-transcript analysis, Task 1 feasibility checks, Scope of Work, Low/Likely/High hour estimates, client proposal, baseline diffing against approved revisions, and mandatory human approval gate.
4. **Unified Web UI (`ui/`, React + Vite, `:5173`)**: Three screens (Knowledge Chat, Inbox Review, Scope Builder) with live service health pills and explicit failure banners.

## Prerequisites
- **Python 3.12+** managed via `uv` (`uv --version`)
- **Node.js 24+** (`node --version`, uses built-in `node:sqlite`) and `npm`
- **Anthropic API Key** (for live Claude Sonnet / Haiku calls & Vision extraction; offline grounded fallbacks work without a key for local testing)

## Configuration
```powershell
Copy-Item .env.example .env
# Edit .env and set ANTHROPIC_API_KEY=sk-ant-...
```

## One-Command Startup
From the repository root (`d:\AI Tech Consultants`):
```powershell
.\start.ps1
```
Pass `-Install` on a fresh machine to install all Python virtualenvs and npm packages first:
```powershell
.\start.ps1 -Install
```
Once running:
- Web UI: `http://localhost:5173`
- Task 1 Knowledge Brain API docs: `http://localhost:8001/docs`
- Task 2 Inbox Agent health: `http://localhost:8002/health`
- Task 3 Meeting-to-Scope API docs: `http://localhost:8003/docs`

## Running Tests & Evaluations
Run all unit/integration tests and the UI production build:
```powershell
.\run_all_tests.ps1
```
Run the evaluation suites (start Task 1 on `:8001` first for integrated Task 2 & Task 3 runs):
```powershell
cd task1-knowledge-brain; .\.venv\Scripts\python.exe -m evaluation.run_evals
cd ..\task2-inbox-agent; npm run eval
cd ..\task3-meeting-to-scope; .\.venv\Scripts\python.exe -m evaluation.run_evals
```
Run daily incremental sitemap sync manually:
```powershell
cd task1-knowledge-brain; .\.venv\Scripts\python.exe -m ingestion.daily_sync --limit 25
```
