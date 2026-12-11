from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path

from app.config import Settings
from app.db import init_db
from app.models import QueryRequest
from app.rag import answer_question
from ingestion.crawler import run_seed_ingestion


async def run_chunk_experiment() -> None:
    cases = json.loads((Path(__file__).parent / "eval_cases.json").read_text(encoding="utf-8"))
    configs = [(600, 100), (1200, 150), (2000, 200)]

    for max_chars, overlap in configs:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / f"chunk_{max_chars}.db"
            init_db(db_path)
            settings = Settings(
                db_path=db_path,
                images_dir=tmp_path / "img",
                seed_file=Path(__file__).resolve().parents[1] / "data" / "seed_articles.json",
                chunk_max_chars=max_chars,
                chunk_overlap_chars=overlap,
            )
            await run_seed_ingestion(settings, force_reprocess=True)

            passed = 0
            latencies = []
            for case in cases:
                req = QueryRequest(question=case["question"], retrieval_mode="hybrid", auto_escalate=False)
                resp = await answer_question(settings, req, f"chunk-{case['case_id']}")
                latencies.append(resp.latency_ms)
                retrieved_ids = [s.article_id for s in resp.sources]
                retrieval_hit = case["expected_article_id"] in retrieved_ids if case["expected_article_id"] else True
                if case["should_answer"]:
                    kw_hits = sum(1 for kw in case["expected_keywords"] if kw.lower() in resp.answer.lower())
                    ok = resp.status == "answered" and retrieval_hit and (kw_hits / max(1, len(case["expected_keywords"]))) >= 0.5
                else:
                    ok = resp.status == "insufficient_evidence" and resp.needs_human
                if ok:
                    passed += 1

            avg_lat = sum(latencies) / len(latencies)
            print(f"max_chars={max_chars}, overlap={overlap}: pass={passed}/{len(cases)} ({passed/len(cases):.1%}), avg_latency={avg_lat:.2f}ms")


if __name__ == "__main__":
    asyncio.run(run_chunk_experiment())
