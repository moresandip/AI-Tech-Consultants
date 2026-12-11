from __future__ import annotations

from dataclasses import dataclass
from ingestion.parser import ParsedArticle


@dataclass
class TextChunk:
    chunk_id: str
    article_id: str
    url: str
    title: str
    section_heading: str
    chunk_index: int
    content: str
    image_ids: list[str]
    token_estimate: int


def _split_large_table(table_block: str, max_chars: int) -> list[str]:
    lines = [ln for ln in table_block.splitlines() if ln.strip()]
    if len(lines) <= 3 or len(table_block) <= max_chars:
        return [table_block]
    header = lines[:2]
    rows = lines[2:]
    pieces: list[str] = []
    buf = list(header)
    for row in rows:
        candidate = "\n".join(buf + [row])
        if len(candidate) > max_chars and len(buf) > 2:
            pieces.append("\n".join(buf))
            buf = list(header) + [row]
        else:
            buf.append(row)
    if len(buf) > 2:
        pieces.append("\n".join(buf))
    return pieces


def _split_paragraphs(
    text: str,
    max_chars: int,
    overlap_chars: int,
) -> list[str]:
    """Split section text on paragraph boundaries while keeping table headers and limited overlap."""
    if len(text) <= max_chars:
        return [text]

    raw_blocks = [b.strip() for b in text.split("\n\n") if b.strip()]
    blocks: list[str] = []
    for b in raw_blocks:
        if b.startswith("|") and "\n|" in b:
            blocks.extend(_split_large_table(b, max_chars))
        else:
            blocks.append(b)

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for block in blocks:
        block_len = len(block)
        if current and current_len + block_len + 2 > max_chars:
            joined = "\n\n".join(current)
            chunks.append(joined)
            overlap_tail = joined[-overlap_chars:] if overlap_chars > 0 else ""
            # Snap overlap to a clean word boundary
            if overlap_tail and " " in overlap_tail:
                overlap_tail = overlap_tail[overlap_tail.find(" ") + 1 :]
            current = [overlap_tail, block] if overlap_tail else [block]
            current_len = sum(len(x) for x in current) + 2
        else:
            current.append(block)
            current_len += block_len + 2

    if current:
        chunks.append("\n\n".join(current))
    return chunks


def chunk_article(
    article: ParsedArticle,
    *,
    image_descriptions: dict[str, tuple[str, str | None]] | None = None,
    max_chars: int = 1200,
    overlap_chars: int = 150,
) -> list[TextChunk]:
    """Split a parsed article at heading boundaries, injecting screenshot descriptions into chunk text."""
    image_descriptions = image_descriptions or {}
    chunks: list[TextChunk] = []
    chunk_counter = 0

    for section in article.sections:
        section_text = section.text.strip()

        # Append structured screenshot details so visual UI labels are searchable
        vision_notes: list[str] = []
        for img_id in section.image_urls:
            desc_pair = image_descriptions.get(img_id)
            if desc_pair:
                desc, uncertainty = desc_pair
                note = f"[Screenshot {img_id}: {desc}"
                if uncertainty:
                    note += f" (Note: {uncertainty})"
                note += "]"
                vision_notes.append(note)

        full_section = section_text
        if vision_notes:
            full_section = f"{section_text}\n\n" + "\n".join(vision_notes) if section_text else "\n".join(vision_notes)

        if not full_section.strip():
            continue

        pieces = _split_paragraphs(full_section, max_chars=max_chars, overlap_chars=overlap_chars)
        for piece in pieces:
            body = f"Article: {article.title}\nSection: {section.heading}\n\n{piece}".strip()
            chunks.append(
                TextChunk(
                    chunk_id=f"{article.article_id}-c{chunk_counter:03d}",
                    article_id=article.article_id,
                    url=article.url,
                    title=article.title,
                    section_heading=section.heading,
                    chunk_index=chunk_counter,
                    content=body,
                    image_ids=list(section.image_urls),
                    token_estimate=max(1, len(body) // 4),
                )
            )
            chunk_counter += 1

    return chunks
