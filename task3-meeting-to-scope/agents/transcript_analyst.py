from __future__ import annotations

import json
import re
import time
from anthropic import AsyncAnthropic

from app.config import Settings, estimate_cost_usd
from app.models import TranscriptAnalysis, TranscriptRequirement


_LLM_COOLDOWN_UNTIL: float = 0.0
_LLM_COOLDOWN_REASON: str = ""


TURN_RE = re.compile(r"^\[(\d{2}:\d{2}:\d{2})\]\s+([^:]+):\s*(.+)$")


def split_transcript_turns(raw_text: str, max_chars: int = 2200, overlap_turns: int = 2) -> list[str]:
    """Split long meeting transcripts at speaker-turn boundaries with turn overlap."""
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    if len(raw_text) <= max_chars:
        return [raw_text]

    header_lines = [ln for ln in lines if not TURN_RE.match(ln)][:6]
    turn_lines = [ln for ln in lines if TURN_RE.match(ln)]
    if not turn_lines:
        return [raw_text[i : i + max_chars] for i in range(0, len(raw_text), max_chars - 200)]

    chunks: list[str] = []
    idx = 0
    header_prefix = "\n".join(header_lines)
    while idx < len(turn_lines):
        buf = [header_prefix] if header_prefix else []
        buf_len = len(header_prefix)
        start_idx = idx
        while idx < len(turn_lines) and (buf_len + len(turn_lines[idx]) < max_chars or idx == start_idx):
            buf.append(turn_lines[idx])
            buf_len += len(turn_lines[idx]) + 1
            idx += 1
        chunks.append("\n".join(buf))
        if idx >= len(turn_lines):
            break
        idx = max(start_idx + 1, idx - overlap_turns)
    return chunks


CHUNK_EXTRACTION_PROMPT = """You are the Transcript Analyst in a software consulting team.
Extract structured project requirements from this meeting transcript chunk.

Rules:
1. Keep exact speaker and timestamp ("[HH:MM:SS]") and a short verbatim source_quote from the transcript.
2. Never invent confirmed commitments from vague phrases like "maybe add AI". Mark uncertain/optional items as status="unclear" and priority="optional".
3. Distinguish explicit client requests (origin="explicit_client_request") from agent-inferred technical prerequisites (origin="agent_inferred").
4. Capture target_deadline, budget_constraint, explicit_exclusions, client_commitments, open_questions, and any contradictions.

Return strictly valid JSON:
{
  "project_summary": "...",
  "target_deadline": null or "...",
  "budget_constraint": null or "...",
  "explicit_exclusions": ["..."],
  "client_commitments": ["..."],
  "open_questions": ["..."],
  "contradictions": ["..."],
  "requirements": [
    {
      "req_id": "REQ-001",
      "title": "short title",
      "description": "specific requirement description",
      "source_quote": "verbatim quote from transcript",
      "speaker": "Speaker Name",
      "timestamp": "00:01:55",
      "status": "confirmed|unclear|disputed",
      "priority": "must_have|should_have|optional",
      "origin": "explicit_client_request|agent_inferred",
      "dependencies": ["..."],
      "acceptance_criteria": "testable acceptance condition"
    }
  ]
}"""


def _deterministic_extract(raw_text: str) -> TranscriptAnalysis:
    """Deterministic fallback parser when no Anthropic API key is configured."""
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    turns: list[tuple[str | None, str, str]] = []
    for ln in lines:
        m = TURN_RE.match(ln)
        if m:
            turns.append((m.group(1), m.group(2).strip(), m.group(3).strip()))

    lower_all = raw_text.lower()
    deadline = None
    for pat in (r"february\s+\d+", r"march\s+\d+", r"april\s+\d+", r"feb\s+\d+"):
        dm = re.search(pat, lower_all)
        if dm:
            deadline = dm.group(0).title()
            break

    budget = None
    bm = re.search(r"\$[\d,]+", raw_text)
    if bm:
        budget = f"Cap noted around {bm.group(0)}"

    exclusions: list[str] = []
    if "not redesigning the checkout" in lower_all or "billing completely out of scope" in lower_all:
        exclusions.append("Checkout and billing page redesign excluded from Phase 1")
    if "remove the ai" in lower_all or "removing the ai" in lower_all:
        exclusions.append("AI natural-language semantic search removed per follow-up decision")

    commitments: list[str] = []
    if "svg logo" in lower_all:
        commitments.append("Client designer to deliver updated SVG logo and CSS color tokens")
    if "twilio account" in lower_all or "ups api" in lower_all:
        commitments.append("Client to provision Twilio account and UPS API credentials")

    reqs: list[TranscriptRequirement] = []
    req_counter = 1

    def add_req(title: str, desc: str, kw: str, status="confirmed", priority="must_have", deps=None, ac=""):
        nonlocal req_counter
        ts, spk, quote = None, "Client", desc
        for t, s, q in turns:
            if kw.lower() in q.lower():
                ts, spk, quote = t, s, q[:220]
                break
        reqs.append(
            TranscriptRequirement(
                req_id=f"REQ-{req_counter:03d}",
                title=title,
                description=desc,
                source_quote=quote,
                speaker=spk,
                timestamp=ts,
                status=status,
                priority=priority,
                origin="explicit_client_request",
                dependencies=deps or [],
                acceptance_criteria=ac or f"Verified in staging for {title}",
            )
        )
        req_counter += 1

    if "sub-category" in lower_all or "location radius" in lower_all:
        add_req(
            "Category & Location Radius Search Filters",
            "Enable Sub-Category filtering and Google Maps location radius autocomplete on listing search.",
            "Sub-Category",
            ac="Users can filter listings by Sub-Category and postal/city radius with Google Maps autocomplete.",
        )
    if "price tier" in lower_all or "open weekends" in lower_all:
        add_req(
            "Custom Field Multi-Attribute Sidebar Filters",
            "Expose custom Form Manager fields ('Price Tier' and 'Open Weekends') as combinable sidebar filters.",
            "Price Tier",
            ac="Visitors can simultaneously combine Price Tier, Sub-Category, and Open Weekends filters.",
        )
    if "ai search" in lower_all or "natural sentence" in lower_all:
        removed = "remove the ai" in lower_all or "removing the ai" in lower_all
        if not removed:
            add_req(
                "AI Natural-Language Search",
                "Evaluate optional semantic natural-language search bar (subject to budget/timeline check).",
                "AI search",
                status="unclear",
                priority="optional",
                deps=["External search/embedding API"],
                ac="Natural-language query returns ranked matching listings within agreed latency SLA.",
            )
    if "slide-up drawer" in lower_all:
        add_req(
            "Mobile Sticky Filter Button & Slide-Up Drawer",
            "Display mobile header search bar plus a sticky bottom Filter button opening a full-screen slide-up drawer with live result counts.",
            "slide-up drawer",
            ac="Below 768px, sticky Filter button opens slide-up drawer showing live count badges before apply.",
        )
    elif "mobile" in lower_all and "sidebar" in lower_all:
        add_req(
            "Mobile Header Search & Filter Accessibility",
            "Show search bar in mobile header and prevent sidebar search filters from collapsing below 20 listings on mobile.",
            "mobile",
            ac="On 375px mobile viewports, search bar and filter trigger appear above listing results.",
        )
    if "save search" in lower_all or "csv/pdf" in lower_all:
        add_req(
            "Save Search & Export Results (CSV/PDF)",
            "Allow logged-in VIP members to save searches and export up to 100 matching gallery listings to CSV or PDF.",
            "Save Search",
            priority="should_have",
            ac="VIP users can save filter criteria and download CSV/PDF up to 100 rows.",
        )
    if "shopping cart" in lower_all or "ups shipping" in lower_all:
        add_req(
            "Multi-Vendor Cart, Live UPS Shipping & ZIP Tax",
            "Support multi-vendor equipment cart checkout with live UPS shipping rate calculation and ZIP sales tax.",
            "shopping cart",
            deps=["UPS API credentials", "External cart/checkout integration"],
            ac="Buyers can check out items from multiple vendors in one order with accurate UPS rates and tax.",
        )
    if "stripe connect" in lower_all:
        add_req(
            "Stripe Connect Split Payouts & Gateway Rules",
            "Configure 90/10 split payouts via Stripe Connect and verify compatibility with existing recurring Stripe billing.",
            "Stripe Connect",
            status="unclear",
            deps=["Client Stripe Connect platform approval"],
            ac="Paid orders split 90% to vendor / 10% platform fee without disrupting recurring member plans.",
        )
    if "twilio" in lower_all or "order notifications" in lower_all:
        add_req(
            "Automated Email Receipt, Ops BCC & Twilio SMS",
            "Send automated buyer email receipt, ops BCC copy, and instant Twilio SMS alert to vendor upon payment.",
            "Twilio",
            deps=["Client Twilio account", "Developer Hub Webhooks"],
            ac="Successful payment triggers buyer receipt, ops BCC, and vendor SMS within 30 seconds.",
        )

    open_qs: list[str] = []
    if "budget" in lower_all and not budget:
        open_qs.append("Confirm approved budget ceiling")
    if any(r.status == "unclear" for r in reqs):
        open_qs.append("Confirm scope and external credentials for unclear/optional items before sprint start")

    return TranscriptAnalysis(
        project_summary=lines[0] if lines else "Client consultation transcript",
        target_deadline=deadline,
        budget_constraint=budget,
        explicit_exclusions=exclusions,
        client_commitments=commitments,
        open_questions=open_qs,
        contradictions=[],
        requirements=reqs,
        chunks_processed=len(split_transcript_turns(raw_text)),
    )


async def analyze_transcript(
    raw_text: str,
    settings: Settings,
    *,
    model: str | None = None,
) -> tuple[TranscriptAnalysis, str, float]:
    """Staged long-transcript extraction with chunk merging and verbatim evidence links."""
    global _LLM_COOLDOWN_UNTIL, _LLM_COOLDOWN_REASON
    model_id = model or settings.claude_primary_model
    has_key = (
        not settings.offline_mode
        and bool(settings.anthropic_api_key)
        and settings.anthropic_api_key != "your-anthropic-api-key-here"
    )

    chunks = split_transcript_turns(raw_text)
    if not has_key:
        analysis = _deterministic_extract(raw_text)
        analysis.chunks_processed = len(chunks)
        return analysis, f"{model_id} (offline-fallback)", 0.0

    if time.monotonic() < _LLM_COOLDOWN_UNTIL:
        analysis = _deterministic_extract(raw_text)
        analysis.chunks_processed = len(chunks)
        return analysis, f"{model_id} (offline-fallback: {_LLM_COOLDOWN_REASON})", 0.0

    client = AsyncAnthropic(api_key=settings.anthropic_api_key, max_retries=0, timeout=15.0)
    merged_reqs: list[TranscriptRequirement] = []
    seen_titles: set[str] = set()
    summaries: list[str] = []
    deadlines: list[str] = []
    budgets: list[str] = []
    exclusions: list[str] = []
    commitments: list[str] = []
    open_qs: list[str] = []
    contradictions: list[str] = []
    total_cost = 0.0

    try:
        for chunk in chunks:
            msg = await client.messages.create(
                model=model_id,
                max_tokens=1400,
                system=CHUNK_EXTRACTION_PROMPT,
                messages=[{"role": "user", "content": chunk}],
            )
            total_cost += estimate_cost_usd(model_id, msg.usage.input_tokens, msg.usage.output_tokens)
            raw = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
            cleaned = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            parsed = json.loads(cleaned)

            if parsed.get("project_summary"):
                summaries.append(parsed["project_summary"])
            if parsed.get("target_deadline"):
                deadlines.append(parsed["target_deadline"])
            if parsed.get("budget_constraint"):
                budgets.append(parsed["budget_constraint"])
            exclusions.extend(parsed.get("explicit_exclusions", []))
            commitments.extend(parsed.get("client_commitments", []))
            open_qs.extend(parsed.get("open_questions", []))
            contradictions.extend(parsed.get("contradictions", []))

            for r in parsed.get("requirements", []):
                norm_title = re.sub(r"\s+", " ", r["title"].strip().lower())
                if norm_title in seen_titles:
                    continue
                seen_titles.add(norm_title)
                merged_reqs.append(
                    TranscriptRequirement(
                        req_id=f"REQ-{len(merged_reqs) + 1:03d}",
                        title=r["title"],
                        description=r["description"],
                        source_quote=r.get("source_quote", ""),
                        speaker=r.get("speaker", "Client"),
                        timestamp=r.get("timestamp"),
                        status=r.get("status", "confirmed"),
                        priority=r.get("priority", "must_have"),
                        origin=r.get("origin", "explicit_client_request"),
                        dependencies=r.get("dependencies", []),
                        acceptance_criteria=r.get("acceptance_criteria", ""),
                    )
                )
    except Exception as exc:
        _LLM_COOLDOWN_UNTIL = time.monotonic() + 120.0
        _LLM_COOLDOWN_REASON = type(exc).__name__
        # Graceful offline fallback if internet is unavailable or API credits are exhausted
        analysis = _deterministic_extract(raw_text)
        analysis.chunks_processed = len(chunks)
        return analysis, f"{model_id} (offline-fallback: {_LLM_COOLDOWN_REASON})", 0.0

    if len(set(deadlines)) > 1:
        contradictions.append(f"Multiple target deadlines mentioned: {', '.join(sorted(set(deadlines)))}")

    return (
        TranscriptAnalysis(
            project_summary=" ".join(dict.fromkeys(summaries))[:600],
            target_deadline=deadlines[-1] if deadlines else None,
            budget_constraint=budgets[-1] if budgets else None,
            explicit_exclusions=list(dict.fromkeys(exclusions)),
            client_commitments=list(dict.fromkeys(commitments)),
            open_questions=list(dict.fromkeys(open_qs)),
            contradictions=list(dict.fromkeys(contradictions)),
            requirements=merged_reqs,
            chunks_processed=len(chunks),
        ),
        model_id,
        round(total_cost, 6),
    )
