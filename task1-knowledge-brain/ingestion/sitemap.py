from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse
import xml.etree.ElementTree as ET


ARTICLE_URL_RE = re.compile(r"/support/solutions/articles/(\d+)")


@dataclass(frozen=True)
class SitemapEntry:
    url: str
    article_id: str
    lastmod: str | None


@dataclass
class SitemapDiff:
    new: list[SitemapEntry]
    changed: list[SitemapEntry]
    unchanged: list[SitemapEntry]
    removed: list[str]


def extract_article_id(url: str) -> str | None:
    match = ARTICLE_URL_RE.search(url)
    if match:
        return f"bd-{match.group(1)}"
    return None


def normalize_url(url: str) -> str:
    cleaned = re.sub(r"\s+", "", url.strip())
    parsed = urlparse(cleaned)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")


def parse_sitemap_xml(xml_text: str, articles_only: bool = True) -> list[SitemapEntry]:
    """Parse sitemap XML, validate URLs, deduplicate, and optionally filter to article URLs."""
    root = ET.fromstring(xml_text)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}

    entries: list[SitemapEntry] = []
    seen_urls: set[str] = set()

    url_nodes = root.findall("sm:url", ns)
    if not url_nodes:
        url_nodes = root.findall("url")

    for node in url_nodes:
        loc_el = node.find("sm:loc", ns)
        if loc_el is None:
            loc_el = node.find("loc")
        if loc_el is None or not loc_el.text:
            continue

        norm_url = normalize_url(loc_el.text)
        if not norm_url.startswith("http") or norm_url in seen_urls:
            continue

        article_id = extract_article_id(norm_url)
        if articles_only and not article_id:
            continue

        seen_urls.add(norm_url)
        lastmod_el = node.find("sm:lastmod", ns)
        if lastmod_el is None:
            lastmod_el = node.find("lastmod")
        lastmod = lastmod_el.text.strip() if (lastmod_el is not None and lastmod_el.text) else None

        entries.append(
            SitemapEntry(
                url=norm_url,
                article_id=article_id or f"page-{abs(hash(norm_url))}",
                lastmod=lastmod,
            )
        )

    return entries


def diff_manifest(
    entries: list[SitemapEntry],
    existing_manifest: dict[str, dict],
    force_reprocess: bool = False,
) -> SitemapDiff:
    """Compare sitemap entries against saved manifest rows to detect new, changed, unchanged, and removed URLs."""
    new: list[SitemapEntry] = []
    changed: list[SitemapEntry] = []
    unchanged: list[SitemapEntry] = []

    current_urls = {entry.url for entry in entries}

    for entry in entries:
        prev = existing_manifest.get(entry.url)
        if prev is None:
            new.append(entry)
            continue

        if force_reprocess:
            changed.append(entry)
            continue

        # Resume incomplete or previously failed pages automatically
        if prev.get("status") not in ("indexed",) or not prev.get("is_active", 1):
            changed.append(entry)
            continue

        prev_lastmod = prev.get("lastmod")
        if entry.lastmod and prev_lastmod and entry.lastmod != prev_lastmod:
            changed.append(entry)
        else:
            unchanged.append(entry)

    removed = [
        url
        for url, row in existing_manifest.items()
        if url not in current_urls and row.get("is_active", 1) == 1
    ]

    return SitemapDiff(new=new, changed=changed, unchanged=unchanged, removed=removed)
