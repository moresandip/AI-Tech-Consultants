# System Design — AI Tech Consultant

## 1. Business Problem & Architectural Goal
A small SaaS and web consulting agency running on **Brilliant Directories** loses time and margin across three workflows:
1. Support staff repeatedly hunt through hundreds of help articles and UI screenshots to answer configuration and billing questions.
2. Inbox operators read, triage, and draft repetitive customer emails while risking inconsistent tone or unauthorized refund/pricing commitments.
3. Solution architects turn vague client discovery meetings into scopes of work, hour estimates, and proposals—often missing existing platform settings or failing to track follow-up scope creep against an approved baseline.

Instead of building three isolated chatbots with duplicated scraping and RAG logic, the system implements **one shared Knowledge Brain API** consumed strictly over HTTP by two independent downstream applications.

## 2. System Architecture

```mermaid
flowchart LR
    UI["Unified Web UI (React + Vite :5173)"]
    T1["Task 1: Knowledge Brain (Python FastAPI :8001)"]
    T2["Task 2: Inbox Agent (TypeScript Express :8002)"]
    T3["Task 3: Meeting to Scope (Python FastAPI :8003)"]
    DB1[("SQLite + FTS5 + Vector Blobs")]
    DB2[("SQLite: Emails, Feedback, Autonomy")]
    DB3[("SQLite: Projects, Baseline Revisions")]
    BD["Brilliant Directories Sitemap & Screenshots"]
    Claude["Anthropic Claude API (Sonnet 5.5 / Haiku 5.5)"]

    UI --> T1
    UI --> T2
    UI --> T3
    T2 -- "POST /query (HTTP + X-API-Key)" --> T1
    T3 -- "POST /query (HTTP + X-API-Key)" --> T1
    T1 --> BD
    T1 --> DB1
    T2 --> DB2
    T3 --> DB3
    T1 --> Claude
    T2 --> Claude
    T3 --> Claude
```

### Why Task 1 Is a Shared Service
- **Single source of truth:** Updating, deleting, or promoting an expert escalation answer in Task 1 immediately propagates to both Inbox replies and Meeting-to-Scope feasibility checks without re-syncing downstream databases.
- **Language-agnostic contract:** Task 2 is written in TypeScript and Task 3 in Python; both communicate with Task 1 via a versioned JSON REST contract (`shared-docs/api-contract.md`) with `X-Request-ID` tracing and retry/timeout handling.
- **Graceful degradation:** If Task 1 is unreachable, Task 2 refuses to fabricate product steps and routes the email for human review; Task 3 marks requirements `knowledge_unavailable` instead of guessing native capabilities.

## 3. Storage, Embedding & Model Choices

| Component | Choice | Rationale |
| :--- | :--- | :--- |
| **Database** | SQLite (WAL mode) per service | Zero external daemon overhead for local reproducibility; Python stdlib `sqlite3` (with FTS5) and Node 24 built-in `node:sqlite` eliminate native C++ driver build issues on Windows. |
| **Retrieval Store** | SQLite FTS5 (BM25) + Float32 Vector Blobs (`fastembed` `BAAI/bge-small-en-v1.5` or offline hashed n-gram fallback) | Keeps full-text, dense embeddings, metadata, and revision history in one transactional store so article updates/deletions are atomic—no out-of-sync vector index. |
| **Primary Reasoning Model** | `claude-sonnet-5-5` | Strong structured JSON adherence, nuance in multi-turn transcript extraction, and conservative abstention on missing evidence. |
| **Fast / Vision Model** | `claude-haiku-5-5` | 20x lower input cost ($0.10/MTok vs $2.00/MTok), well suited for screenshot UI-label extraction and high-volume email triage evaluation. |

## 4. Component Design Details

### Task 1 — Knowledge Brain (`task1-knowledge-brain/`)
- **Sitemap & Resumable Crawler (`ingestion/sitemap.py`, `ingestion/crawler.py`):** Parses `support.brilliantdirectories.com/support/sitemap.xml`, filters to `/support/solutions/articles/` URLs (avoiding noisy folder hubs), deduplicates, and diffs against `ingestion_manifest` to classify `new`, `changed`, `unchanged`, and `removed`. Uses an `asyncio.Semaphore` rate limit, configurable delay, exponential backoff for transient 5xx/timeouts, and immediate stop on 403/404.
- **HTML & Multimodal Screenshot Parsing (`ingestion/parser.py`, `multimodal/vision.py`):** Extracts `<article id="article-body">`, strips marketplace promo banners, converts tables to markdown, and binds every `<img>` to its section heading and nearby paragraphs. Vision extraction records visible labels/buttons and explicit `uncertainty_note`s rather than inventing illegible text.
- **Heading-Aware Chunking & Hybrid RRF (`retrieval/chunker.py`, `retrieval/store.py`):** Splits at heading boundaries, repeats table headers across split tables, and injects `[Screenshot ...]` summaries directly into searchable chunk text. Hybrid search blends Reciprocal Rank Fusion (RRF), raw best vector/BM25 signal, and meaningful-token coverage (`_meaningful_tokens` removes brand/stopwords like `"brilliant"` and `"directories"` so unrelated queries do not pass the relevance threshold).
- **Escalations & Rollback (`app/rag.py`, `retrieval/store.py`):** Low-confidence or unsupported queries return `status: "insufficient_evidence"`, open an escalation task, and on expert resolution create a versioned `expert_knowledge` record (with optional expiration date) plus append the case to `evaluation/escalated_cases.jsonl`. Prior article revisions are archived in `article_revisions` for one-click rollback.

### Task 2 — Inbox Agent (`task2-inbox-agent/`)
- **Pipeline & Guardrails (`src/drafting/drafter.ts`, `src/drafting/prompts.ts`):** Classifies across 7 categories (`how_to`, `troubleshooting`, `project_request`, `refund_cancellation`, `complaint`, `quote_request`, `follow_up`), queries Task 1 over HTTP, validates Claude's JSON output with Zod (`DraftOutputSchema`), and enforces hard policy guardrails: customer email bodies are wrapped in `<untrusted_email>` tags, and high-risk categories always set `requiresHumanApproval = true`.
- **Feedback Learning & 20-Consecutive-Approval Rule (`src/feedback/store.ts`):** Every interaction stores original redacted email, retrieved sources, generated draft, human edits, prompt version (`v1` vs `v2`), and outcome. `isDraftUnedited` compares normalized text (`normalizeForDiff`) rather than trusting an "Approve" click. Reaching 20 consecutive unedited approvals unlocks eligibility only for low/moderate risk categories (`how_to`, `troubleshooting`, `follow_up`), while `refund_cancellation`, `complaint`, `quote_request`, and `project_request` remain permanently safety-locked. Any edit/rejection resets the streak to `0` and disables autonomous sending. Duplicate deliveries are blocked via `idempotency_key` in `sent_log`.

### Task 3 — Meeting to Scope (`task3-meeting-to-scope/`)
- **Staged Multi-Agent Pipeline (`agents/`):**
  1. `transcript_analyst.py`: Splits long transcripts on speaker-turn boundaries with overlap, extracts verbatim quotes/speakers/timestamps, separates `explicit_client_request` from `agent_inferred`, and keeps vague wishes (`"maybe add AI"`) as `status="unclear"`.
  2. `feasibility_agent.py`: Queries Task 1 for each requirement and classifies it into `existing_config`, `existing_with_limitation`, `custom_dev`, `needs_clarification`, or `knowledge_unavailable`.
  3. `scope_agent.py`: Generates a 10-section Scope of Work with testable acceptance criteria and explicit exclusions.
  4. `estimation_agent.py`: Breaks deliverables into tasks with Low/Likely/High hour bounds and configurable hourly rate/currency/tax.
  5. `proposal_agent.py`: Builds a client-ready markdown proposal aligned strictly with verified feasibility.
- **Baseline Diff & Approval Gate (`scope_diff/comparator.py`, `app/main.py`):** Follow-up transcripts (Meeting C) are blocked (`409 Conflict`) until an initial baseline revision is human-approved, and are always diffed against `approved_version` (never unapproved drafts). Unapproved revisions cannot be sent (`409 Conflict`).

## 5. Dropped / Deferred Features & Known Limitations
- **Real SMTP / IMAP & OAuth Email Integration:** Deliberately replaced with a curated 50-email dataset (`emails_50.json`) and idempotent `sent_log` simulation so grading and testing remain deterministic without mailbox credentials.
- **PostgreSQL + pgvector:** Replaced with local SQLite + FTS5 + float32 blobs for zero-setup single-command execution; migrating to pgvector is straightforward behind `retrieval/store.py`.
- **Offline Embedding Fallback:** In sandboxed/offline mode, `LocalEmbedder` uses deterministic 384-d hashed n-gram vectors unless `USE_FASTEMBED=true` is enabled with cached/downloaded ONNX weights (`BAAI/bge-small-en-v1.5`).
- **Automated Regression on Live BD Changes:** `daily_sync.py` detects and reports added/updated/removed pages on demand or via an optional background loop, rather than running an external cron daemon.
