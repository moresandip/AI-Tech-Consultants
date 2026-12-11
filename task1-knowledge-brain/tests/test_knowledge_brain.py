from __future__ import annotations

import asyncio
from pathlib import Path
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import get_conn, init_db
from app.main import app
from ingestion.crawler import run_seed_ingestion
from ingestion.parser import parse_article_html
from ingestion.sitemap import SitemapEntry, diff_manifest, parse_sitemap_xml
from retrieval.chunker import chunk_article
from retrieval.store import deactivate_article_by_url, rollback_article_version, search_chunks, upsert_article_and_chunks


SAMPLE_SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://support.brilliantdirectories.com/support/home</loc><lastmod>2026-12-01</lastmod></url>
  <url><loc>https://support.brilliantdirectories.com/support/solutions/articles/1001-one</loc><lastmod>2026-12-01</lastmod></url>
  <url><loc>https://support.brilliantdirectories.com/support/solutions/articles/1001-one</loc><lastmod>2026-12-01</lastmod></url>
  <url><loc>https://support.brilliantdirectories.com/support/solutions/articles/1002-two</loc><lastmod>2026-12-02</lastmod></url>
</urlset>
"""

SAMPLE_HTML = """
<html><body>
<article id="article-body">
  <h1 class="post-title">Custom Widget Setup</h1>
  <p>Intro paragraph about widgets.</p>
  <h2>Step 1: Open Widget Manager</h2>
  <p>Go to Toolbox -> Widget Manager and click Edit.</p>
  <p><img src="https://cdn.example.com/widget-ui.png" alt="Widget Manager Edit Button"></p>
  <table>
    <tr><th>Setting</th><th>Default</th></tr>
    <tr><td>Cache</td><td>Enabled</td></tr>
    <tr><td>Timeout</td><td>30s</td></tr>
  </table>
  <a href="https://marketplace.brilliantdirectories.com"><img src="https://www.brilliantdirectories.com/wp-content/uploads/2016/11/marketplacebannertest6.jpg"></a>
</article>
</body></html>
"""


def test_sitemap_parse_and_diff():
    entries = parse_sitemap_xml(SAMPLE_SITEMAP, articles_only=True)
    assert len(entries) == 2
    assert entries[0].article_id == "bd-1001"

    manifest = {
        "https://support.brilliantdirectories.com/support/solutions/articles/1001-one": {
            "lastmod": "2026-12-01",
            "status": "indexed",
            "is_active": 1,
        },
        "https://support.brilliantdirectories.com/support/solutions/articles/9999-deleted": {
            "lastmod": "2026-11-01",
            "status": "indexed",
            "is_active": 1,
        },
    }
    diff = diff_manifest(entries, manifest)
    assert len(diff.unchanged) == 1
    assert len(diff.new) == 1
    assert diff.new[0].article_id == "bd-1002"
    assert diff.removed == ["https://support.brilliantdirectories.com/support/solutions/articles/9999-deleted"]


def test_parser_and_chunker_preserve_tables_and_images():
    parsed = parse_article_html(
        SAMPLE_HTML,
        "https://support.brilliantdirectories.com/support/solutions/articles/1001-one",
        "bd-1001",
    )
    assert parsed.title == "Custom Widget Setup"
    # Promo marketplace image must be excluded
    assert len(parsed.images) == 1
    assert parsed.images[0].alt_text == "Widget Manager Edit Button"

    chunks = chunk_article(
        parsed,
        image_descriptions={
            parsed.images[0].image_id: ("Shows green 'Save Widget' button and 'Custom CSS' tab.", None)
        },
        max_chars=400,
        overlap_chars=50,
    )
    assert any("Save Widget" in c.content for c in chunks)
    assert any("| Setting | Default |" in c.content for c in chunks)


def test_seed_retrieval_deactivation_and_rollback(tmp_path: Path):
    db_path = tmp_path / "test_kb.db"
    init_db(db_path)
    settings = Settings(
        db_path=db_path,
        images_dir=tmp_path / "images",
        seed_file=Path(__file__).resolve().parents[1] / "data" / "seed_articles.json",
    )
    summary = asyncio.run(run_seed_ingestion(settings))
    assert summary.added >= 10
    assert summary.failed == 0

    # Screenshot-only detail lookup ("Logo Max Height (px)" only appears in screenshot vision description!)
    hits = search_chunks(db_path, "What is the default Logo Max Height in px?", top_k=4, mode="hybrid")
    assert len(hits) > 0
    assert any("1200000101" in h.article_id for h in hits)

    # Deactivation removes chunks from search
    target_url = "https://support.brilliantdirectories.com/support/solutions/articles/1200000101-how-to-upload-and-change-website-logo"
    assert deactivate_article_by_url(db_path, target_url) is True
    hits_after_delete = search_chunks(db_path, "Logo Max Height", top_k=4, mode="hybrid")
    assert all("1200000101" not in h.article_id for h in hits_after_delete)

    # Update + rollback test
    parsed_v1 = parse_article_html(SAMPLE_HTML, "https://example.com/a/777", "bd-777")
    upsert_article_and_chunks(db_path, article=parsed_v1, lastmod=None, vision_results={}, chunks=chunk_article(parsed_v1))
    parsed_v2 = parse_article_html("<html><body><article id='article-body'><h1>Corrupted</h1><p>Bad edit</p></article></body></html>", "https://example.com/a/777", "bd-777")
    upsert_article_and_chunks(db_path, article=parsed_v2, lastmod=None, vision_results={}, chunks=chunk_article(parsed_v2))

    assert rollback_article_version(db_path, "bd-777") is True
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT title FROM articles WHERE article_id = 'bd-777'").fetchone()
        assert row["title"] == "Custom Widget Setup"


def test_api_query_and_escalation_flow(tmp_path: Path):
    from app.config import get_settings
    test_settings = Settings(
        anthropic_api_key="",
        db_path=tmp_path / "api_test.db",
        images_dir=tmp_path / "images",
        seed_file=Path(__file__).resolve().parents[1] / "data" / "seed_articles.json",
    )
    app.dependency_overrides[get_settings] = lambda: test_settings
    import app.main as main_mod
    orig_get_settings = main_mod.get_settings
    main_mod.get_settings = lambda: test_settings
    try:
        with TestClient(app) as client:
            r_health = client.get("/health")
            assert r_health.status_code == 200
            assert r_health.json()["active_articles"] >= 10

            # Answerable query
            r_q = client.post(
                "/query",
                json={"question": "How do I upload a new website logo?", "retrieval_mode": "hybrid"},
            )
            assert r_q.status_code == 200
            data = r_q.json()
            assert data["status"] == "answered"
            assert len(data["sources"]) > 0

            # Unanswerable query triggers escalation
            r_unk = client.post(
                "/query",
                json={"question": "Does Brilliant Directories support quantum ledger sync for Mars colonies?"},
            )
            assert r_unk.status_code == 200
            unk_data = r_unk.json()
            assert unk_data["status"] == "insufficient_evidence"
            assert unk_data["needs_human"] is True
            assert unk_data["escalation_id"] is not None

            # Resolve escalation and promote to expert knowledge
            esc_id = unk_data["escalation_id"]
            r_res = client.post(
                f"/escalations/{esc_id}/resolve",
                json={
                    "expert_name": "Sarah (Senior Support)",
                    "expert_answer": "No, Mars colony quantum ledger sync is not a supported integration.",
                    "promote_to_knowledge": True,
                },
            )
            assert r_res.status_code == 200
            assert r_res.json()["status"] == "resolved"
    finally:
        app.dependency_overrides.clear()
        main_mod.get_settings = orig_get_settings
