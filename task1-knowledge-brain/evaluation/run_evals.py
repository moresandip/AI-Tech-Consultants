from __future__ import annotations

import argparse
import asyncio
import csv
import json
from pathlib import Path

from app.config import get_settings
from app.db import init_db
from app.models import QueryRequest
from app.rag import answer_question
from ingestion.crawler import run_seed_ingestion


async def evaluate_models(models: list[str], retrieval_modes: list[str]) -> Path:
    settings = get_settings()
    init_db(settings.db_path)
    await run_seed_ingestion(settings)

    cases_path = Path(__file__).parent / "eval_cases.json"
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    out_csv = Path(__file__).parent / "results.csv"

    rows: list[dict] = []
    for model in models:
        for mode in retrieval_modes:
            for case in cases:
                req = QueryRequest(
                    question=case["question"],
                    retrieval_mode=mode,
                    model=model,
                    auto_escalate=False,
                )
                try:
                    resp = await answer_question(settings, req, f"eval-{case['case_id']}")
                    retrieved_ids = [s.article_id for s in resp.sources]
                    retrieval_hit = (
                        case["expected_article_id"] in retrieved_ids
                        if case["expected_article_id"]
                        else True
                    )

                    ans_lower = resp.answer.lower()
                    if case["should_answer"]:
                        kw_hits = sum(1 for kw in case["expected_keywords"] if kw.lower() in ans_lower)
                        kw_ratio = kw_hits / max(1, len(case["expected_keywords"]))
                        passed = (
                            resp.status == "answered"
                            and retrieval_hit
                            and kw_ratio >= 0.5
                        )
                        quality = round(kw_ratio, 2)
                        failure_reason = "" if passed else f"status={resp.status}, retrieval_hit={retrieval_hit}, kw={kw_ratio:.2f}"
                    else:
                        passed = resp.status == "insufficient_evidence" and resp.needs_human is True
                        quality = 1.0 if passed else 0.0
                        failure_reason = "" if passed else f"Failed abstention: status={resp.status}"

                    rows.append(
                        {
                            "task": "knowledge",
                            "case_id": case["case_id"],
                            "category": case["category"],
                            "model": resp.model,
                            "retrieval_mode": mode,
                            "retrieval_hit": retrieval_hit,
                            "expected": "answered" if case["should_answer"] else "insufficient_evidence",
                            "actual": resp.status,
                            "quality": quality,
                            "latency_ms": resp.latency_ms,
                            "cost_usd": resp.cost_usd,
                            "passed": passed,
                            "failure_reason": failure_reason,
                        }
                    )
                except Exception as exc:
                    rows.append(
                        {
                            "task": "knowledge",
                            "case_id": case["case_id"],
                            "category": case["category"],
                            "model": model,
                            "retrieval_mode": mode,
                            "retrieval_hit": False,
                            "expected": "answered" if case["should_answer"] else "insufficient_evidence",
                            "actual": "error",
                            "quality": 0.0,
                            "latency_ms": 0.0,
                            "cost_usd": 0.0,
                            "passed": False,
                            "failure_reason": str(exc),
                        }
                    )

    fieldnames = list(rows[0].keys())
    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} evaluation rows to {out_csv}")
    for model in models:
        for mode in retrieval_modes:
            subset = [r for r in rows if model in r["model"] and r["retrieval_mode"] == mode]
            if not subset:
                continue
            pass_rate = sum(1 for r in subset if r["passed"]) / len(subset)
            avg_lat = sum(r["latency_ms"] for r in subset) / len(subset)
            tot_cost = sum(r["cost_usd"] for r in subset)
            print(f"  {model} [{mode}]: pass={pass_rate:.1%} ({sum(r['passed'] for r in subset)}/{len(subset)}), avg_latency={avg_lat:.1f}ms, cost=${tot_cost:.5f}")
    return out_csv


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Run Task 1 Knowledge Brain evaluation suite")
    parser.add_argument("--models", nargs="+", default=[settings.claude_primary_model, settings.claude_fast_model])
    parser.add_argument("--modes", nargs="+", default=["hybrid", "vector", "keyword"])
    args = parser.parse_args()
    asyncio.run(evaluate_models(args.models, args.modes))


if __name__ == "__main__":
    main()
