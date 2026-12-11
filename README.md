# AI Tech Consultant

An integrated three-service AI platform for software and SaaS agencies supporting **Brilliant Directories** clients. One shared Knowledge Brain API powers customer support email drafting and meeting-to-scope estimation without duplicating retrieval logic.

## System Overview

| Component | Stack | Port | Core Responsibility |
| :--- | :--- | :---: | :--- |
| **Task 1 — Knowledge Brain** | Python 3.12 · FastAPI · SQLite FTS5 + Vector | `:8001` | Polite sitemap crawling, screenshot vision extraction, hybrid RAG with citations, daily sync, and human expert escalation |
| **Task 2 — Inbox Agent** | TypeScript · Express · `node:sqlite` · Zod | `:8002` | Email classification, Anthropic `tool_use` KB lookup, policy-guarded drafts, feedback prompt learning, and 20-approval autonomy |
| **Task 3 — Meeting to Scope** | Python 3.12 · FastAPI · SQLite | `:8003` | Staged transcript analysis, Task 1 feasibility checks, SOW, Low/Likely/High estimates, baseline diffing, and approval gate |
| **Unified Web UI** | React · Vite · TypeScript | `:5173` | 3-screen operator workspace (Knowledge Chat, Inbox Review, Scope Builder) with live health and failure banners |

## Repository Structure

```text
├── task1-knowledge-brain/   # Crawler, HTML/vision parsers, hybrid store, RAG API, evals & tests
├── task2-inbox-agent/       # Typed KB client, tool-calling drafter, 50 emails, feedback & autonomy
├── task3-meeting-to-scope/  # Multi-agent pipeline, 3 transcripts, baseline diff, approval gate
├── ui/                      # 3-screen React workspace
├── shared-docs/             # Versioned Task 1 HTTP contract (api-contract.md)
├── start.ps1                # One-command launcher for all 4 processes
└── run_all_tests.ps1        # Runs all unit/integration tests and UI production build
```

## Prerequisites & Configuration

- **Python 3.12+** via `uv` (`uv --version`) and **Node.js 24+** (`node --version`, uses built-in `node:sqlite`)
- **Anthropic API Key** (for live Claude Sonnet/Haiku calls and screenshot vision; offline grounded fallbacks work without a key)

```powershell
Copy-Item .env.example .env
# Edit .env and set ANTHROPIC_API_KEY=sk-ant-...
```

## One-Command Startup

From the repository root (pass `-Install` on first setup to install all dependencies):

```powershell
.\start.ps1 -Install   # first run
.\start.ps1            # subsequent runs
```

Endpoints once running:
- **Web UI:** `http://localhost:5173`
- **Task 1 Knowledge Brain API Docs:** `http://localhost:8001/docs`
- **Task 2 Inbox Agent Health:** `http://localhost:8002/health`
- **Task 3 Meeting-to-Scope API Docs:** `http://localhost:8003/docs`

## Tests, Evaluations & Daily Sync

```powershell
# 1. Run all unit/integration tests and UI typecheck/build
.\run_all_tests.ps1

# 2. Run evaluations (start Task 1 on :8001 first for Task 2 & Task 3)
cd task1-knowledge-brain; .\.venv\Scripts\python.exe -m evaluation.run_evals
cd ..\task2-inbox-agent; npm run eval
cd ..\task3-meeting-to-scope; .\.venv\Scripts\python.exe -m evaluation.run_evals

# 3. Trigger incremental sitemap sync manually
cd ..\task1-knowledge-brain; .\.venv\Scripts\python.exe -m ingestion.daily_sync --limit 25
```

## Documentation

- [DESIGN.md](DESIGN.md) — Business problem, architecture diagram, storage/model trade-offs, and deferred features
- [EVALS.md](EVALS.md) — Evaluation methodology, 22+ cases per task, real measurements, and failure analysis
- [AI_LOG.md](AI_LOG.md) — Key prompts, design decisions, and rejected AI output
- [shared-docs/api-contract.md](shared-docs/api-contract.md) — Task 1 HTTP contract consumed by Tasks 2 and 3
