# 10-Minute Demo Walkthrough Script

Follow this checklist when recording your <= 10-minute submission video:

## 0:00 – 0:30 | Camera Intro & Business Problem
- Stay on camera for the first 30 seconds.
- Explain: Small agencies face 3 bottlenecks—searching changing product docs + screenshots, replying to repetitive customer emails safely, and turning vague client meetings into accurate scopes without missing existing features.
- Highlight: One shared Knowledge Brain API (`:8001`) powers both the TypeScript Inbox Agent (`:8002`) and Python Meeting-to-Scope (`:8003`), avoiding duplicated RAG logic.

## 0:30 – 3:00 | Task 1: Knowledge Brain (`1. Knowledge Chat`)
1. Ask a **screenshot-dependent question**: `"What is the default Logo Max Height in Design Settings?"` -> point out `"65"` came from the screenshot vision description, plus the clickable citation URL.
2. Click **Try Unanswerable** (`Apple Vision Pro spatial directory SDK`) -> show `insufficient_evidence`, `needs_human: true`, and the new open **Escalation ID**.
3. Resolve the escalation in the left panel as an expert -> re-run the question to show the expert answer now appears in retrieval.
4. Briefly show `Reload Seed Articles` / `Crawl Live Sitemap (15)` and explain daily hash diffing & deactivation of removed pages.

## 3:00 – 5:00 | Task 2: Inbox Agent (`2. Inbox Review`)
1. Select a `how_to` email (e.g., `EM-001`) -> click **Generate Grounded Draft** -> show Task 1 retrieved evidence + structured draft.
2. Select a `refund_cancellation` email (`EM-029`) or prompt-injection email (`EM-032`) -> show `Risk: high` and mandatory `Human Approval Required` lock (never promises a refund).
3. Edit a draft, enter a correction reason, click **Save Edit & Send**, and show **20-Consecutive-Approval Autonomy** streak reset + **Prompt Versions -> Learn from Edits**.

## 5:00 – 7:45 | Task 3: Meeting to Scope (`3. Scope Builder`)
1. Select `PRJ-ARTFAIR` -> click **1. Analyze Initial Transcript** -> show extracted requirements with `[timestamp] Speaker: "quote"`, Task 1 feasibility classifications (`existing_config` vs `custom_dev`), SOW, and Low/Likely/High hour estimates.
2. Try clicking **Send Proposal to Client** *before* approving -> show the **409 approval lock** (intentional failure/safety demo).
3. Click **Approve v1**, then click **2. Run Follow-Up (Meeting C)** -> show the **Scope Diff** table (`removed: AI search`, `modified: Mobile slide-up drawer`, `out_of_scope: Save Search & Export CSV/PDF`, `timeline_change: Feb 20`).

## 7:45 – 9:00 | Failure Demo & Evaluation Evidence
- Stop Task 1 (`Ctrl+C` or stop `:8001`) and try drafting an email or refreshing Knowledge Chat -> show the explicit **`Knowledge service unavailable`** banner (no fabricated answer).
- Walk through `EVALS.md` metrics: hybrid vs keyword vs vector retrieval, `claude-sonnet-5-5` vs `claude-haiku-5-5` cost/latency/quality, and one genuine failed case + mitigation.

## 9:00 – 10:00 | Limitations & Next Steps
- Summarize simulated email/proposal delivery, SQLite local store vs pgvector for scale, and next steps.
