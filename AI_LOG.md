# AI Coding Assistant Log

Assistant used: **Antigravity** (conversation history retained in workspace session).

## Five Useful Prompts / Engineering Decisions
1. **Sitemap DOM inspection before writing the crawler:** Checked `support.brilliantdirectories.com/support/sitemap.xml` and `robots.txt` first. Discovered the sitemap mixes category hubs (`/support/solutions/<id>`) with actual articles (`/support/solutions/articles/<id>`), and articles contain promo marketplace banner images (`marketplacebannertest6.jpg`). Built explicit filtering in `ingestion/sitemap.py` and `ingestion/parser.py` to exclude noisy hubs and ad banners.
2. **Windows `node:sqlite` + Python `uv` environment setup:** Chose Node 24's built-in `node:sqlite` for Task 2 instead of `better-sqlite3` to avoid native C++ compilation failures on Windows, and isolated Python 3.12 environments per task via `uv`.
3. **Atomic SQLite FTS5 + Vector store:** Kept chunks, FTS5 full-text index, vector blobs, and `article_revisions` in a single SQLite database so article updates, deactivations, and version rollbacks remain transactionally consistent.
4. **Prompt-injection boundary & non-commitment guardrails in Task 2:** Isolated customer text inside `<untrusted_email>` tags, validated Claude responses with Zod, and enforced policy overrides in TypeScript (`HIGH_RISK_CATEGORIES`) so refunds, complaints, quotes, and project requests remain human-locked even after 20 unedited approvals.
5. **Approved-baseline diffing in Task 3:** Enforced `409 Conflict` if a follow-up meeting is run before a baseline revision is approved, and ensured `compare_against_baseline` diffs Meeting C strictly against `approved_version` rather than unapproved AI drafts.

## One Rejected AI-Generated Approach (and Why)
During Task 1 retrieval implementation, the initial hybrid RRF scorer normalized scores by dividing by the query's own maximum RRF score (`rrf_val / max_rrf`). When tested against an off-topic query (`"Does Brilliant Directories support quantum ledger sync for Mars colonies?"`), FTS5 matched common words like `"Brilliant"` and `"Directories"`, inflating the top result's normalized RRF score above `0.55` and causing the system to answer confidently instead of abstaining and escalating.

**Fix:** Rejected that normalization, stripped brand/stopwords from `_meaningful_tokens`, scaled RRF against the theoretical maximum (`2 / (rrf_k + 1)`), and blended in query token coverage—immediately fixing abstention and escalation triggering in `test_api_query_and_escalation_flow`.
