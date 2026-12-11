from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import asdict

from app.config import get_settings
from app.db import init_db
from ingestion.crawler import run_live_sitemap_ingestion, run_seed_ingestion


async def run_daily_sync(limit: int | None = None, vision: bool = True) -> dict:
    settings = get_settings()
    init_db(settings.db_path)
    try:
        summary = await run_live_sitemap_ingestion(
            settings,
            limit=limit,
            resume=True,
            vision_enabled=vision,
        )
        return asdict(summary)
    except Exception as exc:
        # Fallback report when running offline
        seed_summary = await run_seed_ingestion(settings)
        report = asdict(seed_summary)
        report["live_error"] = str(exc)
        return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Daily incremental sitemap sync for Task 1 Knowledge Brain")
    parser.add_argument("--limit", type=int, default=None, help="Optional max articles to check (omit for full sitemap)")
    parser.add_argument("--no-vision", action="store_true", help="Skip vision model calls during sync")
    args = parser.parse_args()

    result = asyncio.run(run_daily_sync(limit=args.limit, vision=not args.no_vision))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
