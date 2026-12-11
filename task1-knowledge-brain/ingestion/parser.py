from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin
from bs4 import BeautifulSoup, Tag


PROMO_DOMAINS = (
    "marketplace.brilliantdirectories.com",
    "brilliantdirectories-logo",
    "marketplacebannertest",
)


@dataclass
class ExtractedImage:
    image_id: str
    url: str
    alt_text: str
    section_heading: str
    nearby_text: str


@dataclass
class ExtractedSection:
    heading: str
    level: int
    text: str
    image_urls: list[str] = field(default_factory=list)


@dataclass
class ParsedArticle:
    article_id: str
    url: str
    title: str
    sections: list[ExtractedSection]
    raw_text: str
    images: list[ExtractedImage]
    content_hash: str


def _clean_text(text: str) -> str:
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", text)).strip()


def _is_promo_image(img_tag: Tag, img_url: str) -> bool:
    lower_url = img_url.lower()
    if any(marker in lower_url for marker in PROMO_DOMAINS):
        return True
    if lower_url.startswith("data:image/svg"):
        return True
    parent_a = img_tag.find_parent("a")
    if parent_a and parent_a.get("href"):
        href = str(parent_a.get("href")).lower()
        if "marketplace.brilliantdirectories.com" in href:
            return True
    return False


def _table_to_markdown(table: Tag) -> str:
    rows_md: list[str] = []
    rows = table.find_all("tr")
    for idx, tr in enumerate(rows):
        cells = [_clean_text(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
        if not any(cells):
            continue
        rows_md.append("| " + " | ".join(cells) + " |")
        if idx == 0:
            rows_md.append("| " + " | ".join(["---"] * len(cells)) + " |")
    return "\n".join(rows_md)


def _list_to_text(list_tag: Tag) -> str:
    ordered = list_tag.name == "ol"
    lines: list[str] = []
    for idx, li in enumerate(list_tag.find_all("li", recursive=False), start=1):
        txt = _clean_text(li.get_text(" ", strip=True))
        if txt:
            prefix = f"{idx}." if ordered else "-"
            lines.append(f"{prefix} {txt}")
    return "\n".join(lines)


def parse_article_html(html: str, url: str, article_id: str) -> ParsedArticle:
    """Extract clean article structure, tables, lists, and contextualized images."""
    soup = BeautifulSoup(html, "lxml")

    title_el = (
        soup.select_one("h1.post-title")
        or soup.select_one("#article-body h1")
        or soup.select_one("h1")
        or soup.select_one("title")
    )
    title = _clean_text(title_el.get_text(" ", strip=True)) if title_el else article_id

    body = (
        soup.select_one("article#article-body")
        or soup.select_one(".article-body")
        or soup.select_one("main")
        or soup.body
        or soup
    )

    # Remove script/style/nav clutter inside body if fallback hit main/body
    for noisy in body.select("script, style, nav, footer, .copy-link-to-section"):
        noisy.decompose()

    sections: list[ExtractedSection] = []
    current_heading = "Overview"
    current_level = 2
    current_parts: list[str] = []
    current_images: list[str] = []

    extracted_images: list[ExtractedImage] = []
    seen_img_urls: set[str] = set()

    def flush_section() -> None:
        text_joined = _clean_text("\n\n".join(p for p in current_parts if p.strip()))
        if text_joined or current_images:
            sections.append(
                ExtractedSection(
                    heading=current_heading,
                    level=current_level,
                    text=text_joined,
                    image_urls=list(current_images),
                )
            )

    block_tags = ("h1", "h2", "h3", "h4", "p", "ul", "ol", "table", "pre", "blockquote")

    for el in body.find_all(block_tags, recursive=True):
        # Skip nested blocks already handled inside lists/tables
        if el.find_parent(["ul", "ol", "table"]):
            continue

        if el.name == "h1":
            continue

        if el.name in ("h2", "h3", "h4"):
            flush_section()
            current_heading = _clean_text(el.get_text(" ", strip=True)) or "Section"
            current_level = int(el.name[1])
            current_parts = []
            current_images = []
            continue

        # Capture images inside this block before extracting text
        for img in el.find_all("img"):
            src = img.get("src") or img.get("data-src")
            if not src:
                continue
            img_url = urljoin(url, str(src).strip())
            if _is_promo_image(img, img_url) or img_url in seen_img_urls:
                continue
            seen_img_urls.add(img_url)
            alt = _clean_text(str(img.get("alt") or ""))
            nearby = _clean_text("\n".join(current_parts[-2:]))
            if not nearby:
                nearby = _clean_text(el.get_text(" ", strip=True))
            img_hash = hashlib.sha1(f"{article_id}:{img_url}".encode()).hexdigest()[:12]
            image_id = f"img-{article_id}-{img_hash}"
            extracted_images.append(
                ExtractedImage(
                    image_id=image_id,
                    url=img_url,
                    alt_text=alt,
                    section_heading=current_heading,
                    nearby_text=nearby[:500],
                )
            )
            current_images.append(image_id)
            if alt:
                current_parts.append(f"[Screenshot ({image_id}): {alt}]")
            else:
                current_parts.append(f"[Screenshot ({image_id})]")

        if el.name == "table":
            md = _table_to_markdown(el)
            if md:
                current_parts.append(md)
        elif el.name in ("ul", "ol"):
            txt = _list_to_text(el)
            if txt:
                current_parts.append(txt)
        else:
            txt = _clean_text(el.get_text(" ", strip=True))
            if txt:
                current_parts.append(txt)

    flush_section()

    # Fallback if article body had plain divs instead of semantic p/h2 tags
    if not sections:
        fallback_text = _clean_text(body.get_text("\n", strip=True))
        if fallback_text:
            sections.append(
                ExtractedSection(
                    heading="Overview",
                    level=2,
                    text=fallback_text,
                    image_urls=[im.image_id for im in extracted_images],
                )
            )

    raw_text = "\n\n".join(
        f"## {s.heading}\n{s.text}".strip() for s in sections if s.text
    ).strip()
    content_hash = hashlib.sha256(f"{title}\n{raw_text}".encode("utf-8")).hexdigest()

    return ParsedArticle(
        article_id=article_id,
        url=url,
        title=title,
        sections=sections,
        raw_text=raw_text,
        images=extracted_images,
        content_hash=content_hash,
    )
