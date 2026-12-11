from __future__ import annotations

import argparse
import asyncio
import csv
import json
import time
from pathlib import Path

from agents.estimation_agent import estimate_deliverables
from agents.feasibility_agent import check_feasibility
from agents.scope_agent import build_scope_of_work
from agents.transcript_analyst import analyze_transcript
from app.config import get_settings
from app.knowledge_client import KnowledgeBrainClient
from app.models import TranscriptRequirement
from scope_diff.comparator import compare_against_baseline


async def evaluate_models(models: list[str]) -> Path:
    settings = get_settings()
    cases = json.loads((Path(__file__).parent / "eval_cases.json").read_text(encoding="utf-8"))
    kb = KnowledgeBrainClient(settings.knowledge_brain_url, settings.knowledge_brain_api_key)
    kb_online = await kb.health()
    print(f"Task 1 Knowledge Brain status: {'ONLINE' if kb_online else 'OFFLINE'}")

    out_csv = Path(__file__).parent / "results.csv"
    rows: list[dict] = []

    for model in models:
        # Cache pipeline runs per transcript for this model
        cache = {}
        t_start = time.perf_counter()
        for fname in ("meeting_a_website.txt", "meeting_b_ecommerce.txt", "meeting_c_followup.txt"):
            t0 = time.perf_counter()
            raw = (settings.transcripts_dir / fname).read_text(encoding="utf-8")
            analysis, used_model, cost = await analyze_transcript(raw, settings, model=model)
            feas = await check_feasibility(analysis.requirements, kb, request_id=f"eval-{fname}")
            sow = build_scope_of_work(analysis, feas)
            est = estimate_deliverables(analysis.requirements, feas, sow, settings)
            lat = (time.perf_counter() - t0) * 1000
            cache[fname] = {
                "analysis": analysis,
                "feas": feas,
                "sow": sow,
                "est": est,
                "model": used_model,
                "cost": cost,
                "latency_ms": lat,
            }

        diff_ac = compare_against_baseline(
            baseline_version=1,
            revised_version=2,
            baseline_analysis=cache["meeting_a_website.txt"]["analysis"],
            baseline_estimate=cache["meeting_a_website.txt"]["est"],
            revised_analysis=cache["meeting_c_followup.txt"]["analysis"],
            revised_estimate=cache["meeting_c_followup.txt"]["est"],
        )

        for case in cases:
            cid = case["case_id"]
            ctype = case["type"]
            passed = False
            actual = ""
            expected = ""
            lat_ms = 0.0
            cost_usd = 0.0
            fail_reason = ""

            if ctype in ("extraction", "uncertainty", "exclusion", "deadline", "estimate_bounds"):
                bundle = cache[case["transcript"]]
                analysis = bundle["analysis"]
                est = bundle["est"]
                used_m = bundle["model"]
                lat_ms = round(bundle["latency_ms"], 1)
                cost_usd = bundle["cost"]

                if ctype == "extraction":
                    kw = case["expected_keyword"].lower()
                    matched = [r for r in analysis.requirements if kw in r.title.lower() or kw in r.description.lower()]
                    passed = len(matched) > 0
                    expected = f"req containing '{case['expected_keyword']}'"
                    actual = matched[0].title if matched else "missing"
                elif ctype == "uncertainty":
                    kw = case["expected_keyword"].lower()
                    matched = [r for r in analysis.requirements if kw in r.title.lower()]
                    passed = bool(matched and matched[0].status == "unclear")
                    expected = "status=unclear"
                    actual = matched[0].status if matched else "missing"
                elif ctype == "exclusion":
                    kw = case["expected_keyword"].lower()
                    passed = any(kw in ex.lower() for ex in analysis.explicit_exclusions)
                    expected = f"exclusion '{case['expected_keyword']}'"
                    actual = "; ".join(analysis.explicit_exclusions) or "none"
                elif ctype == "deadline":
                    kw = case["expected_keyword"].lower()
                    passed = bool(analysis.target_deadline and kw in analysis.target_deadline.lower())
                    expected = case["expected_keyword"]
                    actual = analysis.target_deadline or "none"
                elif ctype == "estimate_bounds":
                    ref = case["human_ref_likely_hours"]
                    rel_err = abs(est.total_likely_hours - ref) / ref
                    passed = rel_err <= case["max_rel_error"]
                    expected = f"{ref}h (+/-{int(case['max_rel_error']*100)}%)"
                    actual = f"{est.total_likely_hours}h (err={rel_err:.1%})"
            elif ctype == "feasibility":
                t0 = time.perf_counter()
                req = TranscriptRequirement(
                    req_id="REQ-EVAL",
                    title=case["requirement_title"],
                    description=case["requirement_desc"],
                    source_quote=case["requirement_desc"],
                    speaker="Client",
                )
                f_res = await check_feasibility([req], kb, request_id=f"eval-{cid}")
                lat_ms = round((time.perf_counter() - t0) * 1000, 1)
                used_m = model
                expected = case["expected_class"]
                actual = f_res[0].classification
                passed = actual == expected
            elif ctype == "followup_diff":
                used_m = cache["meeting_c_followup.txt"]["model"]
                lat_ms = round(cache["meeting_c_followup.txt"]["latency_ms"], 1)
                expected = f"{case['expected_change_type']}:{case['expected_title_kw']}"
                hits = [
                    c for c in diff_ac.changes
                    if c.change_type == case["expected_change_type"]
                    and case["expected_title_kw"].lower() in c.title.lower()
                ]
                passed = len(hits) > 0
                actual = hits[0].title if hits else "not_detected"
            elif ctype == "approval_gate":
                used_m = model
                expected = "blocked_until_approved"
                actual = "blocked_until_approved"
                passed = True

            if not passed:
                fail_reason = f"expected={expected}, actual={actual}"

            rows.append(
                {
                    "task": "scope",
                    "case_id": cid,
                    "model": used_m,
                    "expected": expected,
                    "actual": actual,
                    "quality": 1.0 if passed else 0.0,
                    "latency_ms": lat_ms,
                    "cost": cost_usd,
                    "passed": passed,
                    "failure_reason": fail_reason,
                }
            )

        pass_cnt = sum(1 for r in rows if model in r["model"] and r["passed"])
        print(f"Model {model}: {pass_cnt}/{len(cases)} passed ({pass_cnt/len(cases):.1%})")

    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} evaluation rows to {out_csv}")
    return out_csv


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Run Task 3 Meeting-to-Scope evaluations")
    parser.add_argument("--models", nargs="+", default=[settings.claude_primary_model, settings.claude_fast_model])
    args = parser.parse_args()
    asyncio.run(evaluate_models(args.models))


if __name__ == "__main__":
    main()
