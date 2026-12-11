from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
import httpx
from anthropic import AsyncAnthropic

from app.config import Settings
from app.db import get_conn, utc_now
from ingestion.parser import ExtractedImage, ExtractedSection, ParsedArticle, parse_article_html
from ingestion.sitemap import SitemapEntry, diff_manifest, parse_sitemap_xml
from multimodal.vision import VisionResult, process_article_image
from retrieval.chunker import chunk_article
from retrieval.store import deactivate_article_by_url, upsert_article_and_chunks


PERMANENT_HTTP_ERRORS = {400, 401, 403, 404, 410}


@dataclass
class IngestionSummary:
    job_id: str
    mode: str
    status: str
    total_urls: int
    added: int
    updated: int
    removed: int
    unchanged: int
    failed: int


def _load_existing_manifest(db_path: Path) -> dict[str, dict]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM ingestion_manifest").fetchall()
    return {row["url"]: dict(row) for row in rows}


def _update_manifest_row(
    db_path: Path,
    *,
    url: str,
    article_id: str,
    lastmod: str | None,
    content_hash: str | None,
    status: str,
    attempts: int,
    last_error: str | None,
    title: str | None,
    is_active: int = 1,
) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ingestion_manifest
            (url, article_id, lastmod, content_hash, status, attempts, last_error, title, updated_at, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                lastmod = excluded.lastmod,
                content_hash = COALESCE(excluded.content_hash, ingestion_manifest.content_hash),
                status = excluded.status,
                attempts = excluded.attempts,
                last_error = excluded.last_error,
                title = COALESCE(excluded.title, ingestion_manifest.title),
                updated_at = excluded.updated_at,
                is_active = excluded.is_active
            """,
            (
                url,
                article_id,
                lastmod,
                content_hash,
                status,
                attempts,
                last_error,
                title,
                utc_now(),
                is_active,
            ),
        )


async def _fetch_with_backoff(
    client: httpx.AsyncClient,
    url: str,
    max_retries: int,
) -> tuple[str | None, str | None]:
    """Fetch URL with exponential backoff on transient failures; stop immediately on 404/403."""
    last_err = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = await client.get(url, timeout=20.0, follow_redirects=True)
            if resp.status_code == 200:
                return resp.text, None
            if resp.status_code in PERMANENT_HTTP_ERRORS:
                return None, f"HTTP {resp.status_code} (permanent)"
            last_err = f"HTTP {resp.status_code}"
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"

        if attempt < max_retries:
            await asyncio.sleep(min(8.0, 0.8 * (2 ** (attempt - 1))))

    return None, last_err or "Unknown fetch error"


async def run_seed_ingestion(
    settings: Settings,
    *,
    job_id: str | None = None,
    force_reprocess: bool = False,
) -> IngestionSummary:
    """Load curated offline seed articles so the Knowledge Brain works even without live internet."""
    job_id = job_id or f"job-{uuid.uuid4().hex[:8]}"
    with get_conn(settings.db_path) as conn:
        conn.execute(
            """
            INSERT INTO ingestion_jobs (job_id, mode, status, started_at)
            VALUES (?, 'seed', 'running', ?)
            """,
            (job_id, utc_now()),
        )

    raw_items = json.loads(settings.seed_file.read_text(encoding="utf-8"))
    manifest = _load_existing_manifest(settings.db_path)

    added = updated = unchanged = failed = 0
    for item in raw_items:
        url = item["url"]
        prev = manifest.get(url)
        if not force_reprocess and prev and prev.get("content_hash") == item["content_hash"] and prev.get("status") == "indexed":
            unchanged += 1
            continue

        try:
            sections = [
                ExtractedSection(
                    heading=s["heading"],
                    level=s.get("level", 2),
                    text=s["text"],
                    image_urls=s.get("image_ids", []),
                )
                for s in item["sections"]
            ]
            images = [
                ExtractedImage(
                    image_id=im["image_id"],
                    url=im["url"],
                    alt_text=im.get("alt_text", ""),
                    section_heading=im.get("section_heading", "Overview"),
                    nearby_text=im.get("nearby_text", ""),
                )
                for im in item.get("images", [])
            ]
            vision_map = {
                im["image_id"]: VisionResult(
                    local_path=None,
                    image_hash=None,
                    description=im.get("vision_description", im.get("alt_text", "")),
                    uncertainty_note=im.get("uncertainty_note"),
                    model_used="seed-curated",
                )
                for im in item.get("images", [])
            }
            parsed = ParsedArticle(
                article_id=item["article_id"],
                url=url,
                title=item["title"],
                sections=sections,
                raw_text="\n\n".join(f"## {s.heading}\n{s.text}" for s in sections),
                images=images,
                content_hash=item["content_hash"],
            )
            img_desc_map = {k: (v.description, v.uncertainty_note) for k, v in vision_map.items()}
            chunks = chunk_article(
                parsed,
                image_descriptions=img_desc_map,
                max_chars=settings.chunk_max_chars,
                overlap_chars=settings.chunk_overlap_chars,
            )
            action, _ = upsert_article_and_chunks(
                settings.db_path,
                article=parsed,
                lastmod=item.get("lastmod"),
                vision_results=vision_map,
                chunks=chunks,
            )
            if action == "added":
                added += 1
            else:
                updated += 1
            _update_manifest_row(
                settings.db_path,
                url=url,
                article_id=parsed.article_id,
                lastmod=item.get("lastmod"),
                content_hash=parsed.content_hash,
                status="indexed",
                attempts=1,
                last_error=None,
                title=parsed.title,
            )
        except Exception as exc:
            failed += 1
            _update_manifest_row(
                settings.db_path,
                url=url,
                article_id=item["article_id"],
                lastmod=item.get("lastmod"),
                content_hash=None,
                status="failed",
                attempts=1,
                last_error=str(exc),
                title=item.get("title"),
            )

    with get_conn(settings.db_path) as conn:
        conn.execute(
            """
            UPDATE ingestion_jobs
            SET status = 'completed', finished_at = ?, total_urls = ?, processed = ?,
                added = ?, updated = ?, removed = 0, unchanged = ?, failed = ?
            WHERE job_id = ?
            """,
            (utc_now(), len(raw_items), len(raw_items), added, updated, unchanged, failed, job_id),
        )

    return IngestionSummary(
        job_id=job_id,
        mode="seed",
        status="completed",
        total_urls=len(raw_items),
        added=added,
        updated=updated,
        removed=0,
        unchanged=unchanged,
        failed=failed,
    )


async def run_live_sitemap_ingestion(
    settings: Settings,
    *,
    job_id: str | None = None,
    limit: int | None = 25,
    resume: bool = True,
    vision_enabled: bool = True,
    force_reprocess: bool = False,
) -> IngestionSummary:
    """Download BD sitemap, diff against manifest, crawl politely with checkpointing, and index articles + screenshots."""
    job_id = job_id or f"job-{uuid.uuid4().hex[:8]}"
    with get_conn(settings.db_path) as conn:
        conn.execute(
            """
            INSERT INTO ingestion_jobs (job_id, mode, status, started_at)
            VALUES (?, 'live_sitemap', 'running', ?)
            """,
            (job_id, utc_now()),
        )

    headers = {"User-Agent": "AITechConsultant-KnowledgeBrain/0.1 (+capstone-research)"}
    anthropic_client = (
        AsyncAnthropic(api_key=settings.anthropic_api_key)
        if (vision_enabled and settings.anthropic_api_key)
        else None
    )

    try:
        async with httpx.AsyncClient(headers=headers) as client:
            xml_text, err = await _fetch_with_backoff(client, settings.bd_sitemap_url, settings.crawl_max_retries)
            if not xml_text:
                raise RuntimeError(f"Failed to download sitemap: {err}")

            all_entries = parse_sitemap_xml(xml_text, articles_only=True)
            entries = all_entries[:limit] if limit else all_entries
            manifest = _load_existing_manifest(settings.db_path)
            diff = diff_manifest(entries, manifest, force_reprocess=force_reprocess)

            # Deactivate removed pages only during full-sitemap crawls
            removed_count = 0
            if limit is None:
                for removed_url in diff.removed:
                    if deactivate_article_by_url(settings.db_path, removed_url):
                        removed_count += 1

            work_queue: list[SitemapEntry] = diff.new + diff.changed
            if not resume:
                work_queue = entries

            unchanged_count = len(diff.unchanged) if resume else 0
            added_count = 0
            updated_count = 0
            failed_count = 0

            with get_conn(settings.db_path) as conn:
                conn.execute(
                    "UPDATE ingestion_jobs SET total_urls = ?, unchanged = ?, removed = ? WHERE job_id = ?",
                    (len(entries), unchanged_count, removed_count, job_id),
                )

            sem = asyncio.Semaphore(max(1, settings.crawl_max_concurrency))

            async def process_entry(entry: SitemapEntry) -> None:
                nonlocal added_count, updated_count, failed_count
                async with sem:
                    await asyncio.sleep(settings.crawl_delay_seconds)
                    prev_row = manifest.get(entry.url) or {}
                    attempts = int(prev_row.get("attempts") or 0) + 1

                    html, fetch_err = await _fetch_with_backoff(client, entry.url, settings.crawl_max_retries)
                    if not html:
                        failed_count += 1
                        _update_manifest_row(
                            settings.db_path,
                            url=entry.url,
                            article_id=entry.article_id,
                            lastmod=entry.lastmod,
                            content_hash=None,
                            status="failed",
                            attempts=attempts,
                            last_error=fetch_err,
                            title=prev_row.get("title"),
                        )
                        return

                    try:
                        parsed = parse_article_html(html, entry.url, entry.article_id)
                        if (
                            not force_reprocess
                            and prev_row.get("content_hash") == parsed.content_hash
                            and prev_row.get("status") == "indexed"
                        ):
                            unchanged_count += 1
                            _update_manifest_row(
                                settings.db_path,
                                url=entry.url,
                                article_id=parsed.article_id,
                                lastmod=entry.lastmod,
                                content_hash=parsed.content_hash,
                                status="indexed",
                                attempts=attempts,
                                last_error=None,
                                title=parsed.title,
                            )
                            return

                        vision_results: dict[str, VisionResult] = {}
                        for img in parsed.images[:8]:
                            vr = await process_article_image(
                                image_id=img.image_id,
                                image_url=img.url,
                                alt_text=img.alt_text,
                                nearby_text=img.nearby_text,
                                settings=settings,
                                http_client=client,
                                anthropic_client=anthropic_client,
                            )
                            vision_results[img.image_id] = vr

                        img_desc_map = {
                            k: (v.description, v.uncertainty_note) for k, v in vision_results.items()
                        }
                        chunks = chunk_article(
                            parsed,
                            image_descriptions=img_desc_map,
                            max_chars=settings.chunk_max_chars,
                            overlap_chars=settings.chunk_overlap_chars,
                        )
                        action, _ = upsert_article_and_chunks(
                            settings.db_path,
                            article=parsed,
                            lastmod=entry.lastmod,
                            vision_results=vision_results,
                            chunks=chunks,
                        )
                        if action == "added":
                            added_count += 1
                        else:
                            updated_count += 1

                        _update_manifest_row(
                            settings.db_path,
                            url=entry.url,
                            article_id=parsed.article_id,
                            lastmod=entry.lastmod,
                            content_hash=parsed.content_hash,
                            status="indexed",
                            attempts=attempts,
                            last_error=None,
                            title=parsed.title,
                        )
                    except Exception as exc:
                        failed_count += 1
                        _update_manifest_row(
                            settings.db_path,
                            url=entry.url,
                            article_id=entry.article_id,
                            lastmod=entry.lastmod,
                            content_hash=None,
                            status="failed",
                            attempts=attempts,
                            last_error=f"{type(exc).__name__}: {exc}",
                            title=prev_row.get("title"),
                        )

            await asyncio.gather(*(process_entry(e) for e in work_queue))

        with get_conn(settings.db_path) as conn:
            conn.execute(
                """
                UPDATE ingestion_jobs
                SET status = 'completed', finished_at = ?, processed = ?,
                    added = ?, updated = ?, removed = ?, unchanged = ?, failed = ?
                WHERE job_id = ?
                """,
                (
                    utc_now(),
                    len(work_queue),
                    added_count,
                    updated_count,
                    removed_count,
                    unchanged_count,
                    failed_count,
                    job_id,
                ),
            )

        return IngestionSummary(
            job_id=job_id,
            mode="live_sitemap",
            status="completed",
            total_urls=len(entries),
            added=added_count,
            updated=updated_count,
            removed=removed_count,
            unchanged=unchanged_count,
            failed=failed_count,
        )
    except Exception as exc:
        with get_conn(settings.db_path) as conn:
            conn.execute(
                "UPDATE ingestion_jobs SET status = 'failed', finished_at = ?, notes = ? WHERE job_id = ?",
                (utc_now(), str(exc), job_id),
            )
        raise
