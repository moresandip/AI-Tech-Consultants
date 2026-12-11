from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
import numpy as np

from app.db import get_conn, utc_now
from ingestion.parser import ParsedArticle
from multimodal.vision import VisionResult
from retrieval.chunker import TextChunk
from retrieval.embeddings import from_blob, get_embedder, to_blob


FTS_CLEAN_RE = re.compile(r"[^a-zA-Z0-9]+")


@dataclass
class RetrievedChunk:
    chunk_id: str
    article_id: str
    url: str
    title: str
    section_heading: str
    content: str
    image_ids: list[str]
    score: float
    source_type: str = "article"


def upsert_article_and_chunks(
    db_path: Path,
    *,
    article: ParsedArticle,
    lastmod: str | None,
    vision_results: dict[str, VisionResult],
    chunks: list[TextChunk],
) -> tuple[str, int]:
    """Atomically store/update an article, save prior version for rollback, and replace its chunks + FTS5 entries."""
    embedder = get_embedder()
    vectors = embedder.embed_texts([c.content for c in chunks]) if chunks else []

    sections_payload = [
        {
            "heading": s.heading,
            "level": s.level,
            "text": s.text,
            "image_urls": s.image_urls,
        }
        for s in article.sections
    ]

    with get_conn(db_path) as conn:
        existing = conn.execute(
            "SELECT version, title, sections_json, raw_text, content_hash FROM articles WHERE article_id = ?",
            (article.article_id,),
        ).fetchone()

        if existing:
            next_version = int(existing["version"]) + 1
            conn.execute(
                """
                INSERT INTO article_revisions (article_id, version, title, sections_json, raw_text, content_hash, saved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    article.article_id,
                    existing["version"],
                    existing["title"],
                    existing["sections_json"],
                    existing["raw_text"],
                    existing["content_hash"],
                    utc_now(),
                ),
            )
            action = "updated"
        else:
            next_version = 1
            action = "added"

        conn.execute(
            """
            INSERT INTO articles (article_id, url, title, sections_json, raw_text, content_hash, lastmod, ingested_at, version, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(article_id) DO UPDATE SET
                url = excluded.url,
                title = excluded.title,
                sections_json = excluded.sections_json,
                raw_text = excluded.raw_text,
                content_hash = excluded.content_hash,
                lastmod = excluded.lastmod,
                ingested_at = excluded.ingested_at,
                version = excluded.version,
                is_active = 1
            """,
            (
                article.article_id,
                article.url,
                article.title,
                json.dumps(sections_payload),
                article.raw_text,
                article.content_hash,
                lastmod,
                utc_now(),
                next_version,
            ),
        )

        # Clean prior FTS + chunks + images for idempotency
        old_chunk_rows = conn.execute(
            "SELECT chunk_id FROM chunks WHERE article_id = ?", (article.article_id,)
        ).fetchall()
        for row in old_chunk_rows:
            conn.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (row["chunk_id"],))
        conn.execute("DELETE FROM chunks WHERE article_id = ?", (article.article_id,))
        conn.execute("DELETE FROM images WHERE article_id = ?", (article.article_id,))

        for img in article.images:
            vr = vision_results.get(img.image_id)
            conn.execute(
                """
                INSERT INTO images
                (image_id, article_id, url, local_path, alt_text, nearby_text, section_heading,
                 vision_description, uncertainty_note, vision_model, image_hash, processed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    img.image_id,
                    article.article_id,
                    img.url,
                    vr.local_path if vr else None,
                    img.alt_text,
                    img.nearby_text,
                    img.section_heading,
                    vr.description if vr else img.alt_text,
                    vr.uncertainty_note if vr else None,
                    vr.model_used if vr else None,
                    vr.image_hash if vr else None,
                    utc_now(),
                ),
            )

        for chunk, vec in zip(chunks, vectors):
            conn.execute(
                """
                INSERT INTO chunks
                (chunk_id, article_id, url, title, section_heading, chunk_index, content,
                 image_ids_json, token_estimate, embedding, embedding_dim, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    chunk.chunk_id,
                    chunk.article_id,
                    chunk.url,
                    chunk.title,
                    chunk.section_heading,
                    chunk.chunk_index,
                    chunk.content,
                    json.dumps(chunk.image_ids),
                    chunk.token_estimate,
                    to_blob(vec),
                    int(len(vec)),
                ),
            )
            conn.execute(
                """
                INSERT INTO chunks_fts (chunk_id, title, section_heading, content)
                VALUES (?, ?, ?, ?)
                """,
                (chunk.chunk_id, chunk.title, chunk.section_heading, chunk.content),
            )

    return action, len(chunks)


def deactivate_article_by_url(db_path: Path, url: str) -> bool:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT article_id FROM articles WHERE url = ?", (url,)).fetchone()
        conn.execute(
            "UPDATE ingestion_manifest SET status = 'removed', is_active = 0, updated_at = ? WHERE url = ?",
            (utc_now(), url),
        )
        if not row:
            return False
        article_id = row["article_id"]
        conn.execute("UPDATE articles SET is_active = 0 WHERE article_id = ?", (article_id,))
        chunk_rows = conn.execute(
            "SELECT chunk_id FROM chunks WHERE article_id = ?", (article_id,)
        ).fetchall()
        for c in chunk_rows:
            conn.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (c["chunk_id"],))
        conn.execute("UPDATE chunks SET is_active = 0 WHERE article_id = ?", (article_id,))
        return True


def rollback_article_version(db_path: Path, article_id: str) -> bool:
    """Restore the most recent archived revision of an article if ingestion corrupted content."""
    with get_conn(db_path) as conn:
        rev = conn.execute(
            """
            SELECT * FROM article_revisions
            WHERE article_id = ?
            ORDER BY revision_id DESC
            LIMIT 1
            """,
            (article_id,),
        ).fetchone()
        art = conn.execute(
            "SELECT url, lastmod FROM articles WHERE article_id = ?", (article_id,)
        ).fetchone()
        if not rev or not art:
            return False

        conn.execute(
            """
            UPDATE articles
            SET title = ?, sections_json = ?, raw_text = ?, content_hash = ?, version = ?, ingested_at = ?, is_active = 1
            WHERE article_id = ?
            """,
            (
                rev["title"],
                rev["sections_json"],
                rev["raw_text"],
                rev["content_hash"],
                rev["version"],
                utc_now(),
                article_id,
            ),
        )
        # Rebuild chunks for the rolled-back revision
        from ingestion.parser import ExtractedSection, ParsedArticle
        from retrieval.chunker import chunk_article

        sections_raw = json.loads(rev["sections_json"])
        parsed = ParsedArticle(
            article_id=article_id,
            url=art["url"],
            title=rev["title"],
            sections=[
                ExtractedSection(
                    heading=s["heading"],
                    level=s.get("level", 2),
                    text=s["text"],
                    image_urls=s.get("image_urls", []),
                )
                for s in sections_raw
            ],
            raw_text=rev["raw_text"],
            images=[],
            content_hash=rev["content_hash"],
        )

    chunks = chunk_article(parsed)
    embedder = get_embedder()
    vectors = embedder.embed_texts([c.content for c in chunks]) if chunks else []

    with get_conn(db_path) as conn:
        old_rows = conn.execute("SELECT chunk_id FROM chunks WHERE article_id = ?", (article_id,)).fetchall()
        for r in old_rows:
            conn.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (r["chunk_id"],))
        conn.execute("DELETE FROM chunks WHERE article_id = ?", (article_id,))
        for c, vec in zip(chunks, vectors):
            conn.execute(
                """
                INSERT INTO chunks
                (chunk_id, article_id, url, title, section_heading, chunk_index, content,
                 image_ids_json, token_estimate, embedding, embedding_dim, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    c.chunk_id,
                    c.article_id,
                    c.url,
                    c.title,
                    c.section_heading,
                    c.chunk_index,
                    c.content,
                    json.dumps(c.image_ids),
                    c.token_estimate,
                    to_blob(vec),
                    int(len(vec)),
                ),
            )
            conn.execute(
                "INSERT INTO chunks_fts (chunk_id, title, section_heading, content) VALUES (?, ?, ?, ?)",
                (c.chunk_id, c.title, c.section_heading, c.content),
            )
    return True


FTS_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "how", "what", "when", "where", "which", "who", "why", "does", "can", "you",
    "your", "our", "have", "has", "into", "about", "support", "brilliant", "directories",
}


def _meaningful_tokens(query: str) -> list[str]:
    return [
        t for t in FTS_CLEAN_RE.split(query.lower())
        if len(t) >= 3 and t not in FTS_STOPWORDS
    ]


def _build_fts_query(query: str) -> str:
    tokens = _meaningful_tokens(query)
    if not tokens:
        tokens = [t for t in FTS_CLEAN_RE.split(query.lower()) if len(t) >= 2]
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"' for t in tokens[:14])


def search_chunks(
    db_path: Path,
    query: str,
    *,
    top_k: int = 6,
    mode: str = "hybrid",
) -> list[RetrievedChunk]:
    """Retrieve relevant chunks using vector, FTS5 keyword, or Reciprocal Rank Fusion hybrid search."""
    embedder = get_embedder()
    query_vec = embedder.embed_query(query)
    fts_expr = _build_fts_query(query)

    vector_ranked: list[tuple[str, float]] = []
    keyword_ranked: list[tuple[str, float]] = []
    chunk_rows_by_id: dict[str, dict] = {}

    with get_conn(db_path) as conn:
        active_rows = conn.execute(
            """
            SELECT chunk_id, article_id, url, title, section_heading, content,
                   image_ids_json, embedding, embedding_dim
            FROM chunks
            WHERE is_active = 1
            """
        ).fetchall()

        for row in active_rows:
            row_dict = dict(row)
            chunk_rows_by_id[row["chunk_id"]] = row_dict
            if mode in ("vector", "hybrid") and row["embedding"] and row["embedding_dim"]:
                vec = from_blob(row["embedding"], int(row["embedding_dim"]))
                if len(vec) == len(query_vec):
                    sim = float(np.dot(query_vec, vec))
                    # Clamp cosine similarity to [0, 1]
                    sim_clamped = max(0.0, min(1.0, (sim + 1.0) / 2.0 if sim < 0 else sim))
                    vector_ranked.append((row["chunk_id"], sim_clamped))

        if mode in ("keyword", "hybrid") and fts_expr:
            try:
                fts_rows = conn.execute(
                    """
                    SELECT chunk_id, bm25(chunks_fts) AS rank_score
                    FROM chunks_fts
                    WHERE chunks_fts MATCH ?
                    ORDER BY rank_score ASC
                    LIMIT ?
                    """,
                    (fts_expr, top_k * 4),
                ).fetchall()
                for idx, r in enumerate(fts_rows):
                    if r["chunk_id"] in chunk_rows_by_id:
                        # SQLite bm25 returns negative numbers where more negative = better
                        bm25_abs = abs(float(r["rank_score"]))
                        norm_kw = min(1.0, bm25_abs / (bm25_abs + 4.0))
                        keyword_ranked.append((r["chunk_id"], max(0.15, norm_kw)))
            except Exception:
                pass

        # Also query verified human expert knowledge records
        expert_rows = conn.execute(
            """
            SELECT record_id, question, answer, supporting_url, expires_at
            FROM expert_knowledge
            WHERE is_active = 1
            """
        ).fetchall()

    vector_ranked.sort(key=lambda x: x[1], reverse=True)
    keyword_ranked.sort(key=lambda x: x[1], reverse=True)

    scores: dict[str, float] = {}
    if mode == "vector":
        for cid, s in vector_ranked[:top_k]:
            scores[cid] = s
    elif mode == "keyword":
        for cid, s in keyword_ranked[:top_k]:
            scores[cid] = s
    else:
        # Hybrid: Reciprocal Rank Fusion scaled by actual signal strength + query token coverage
        rrf_k = 40.0
        max_possible_rrf = 2.0 / (rrf_k + 1.0)
        vec_map = dict(vector_ranked)
        kw_map = dict(keyword_ranked)
        q_tokens = set(_meaningful_tokens(query))
        rrf_scores: dict[str, float] = {}
        for rank, (cid, _) in enumerate(vector_ranked[: top_k * 3], start=1):
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)
        for rank, (cid, _) in enumerate(keyword_ranked[: top_k * 3], start=1):
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)

        for cid, rrf_val in rrf_scores.items():
            v_score = vec_map.get(cid, 0.0)
            k_score = kw_map.get(cid, 0.0)
            raw_best = max(v_score, k_score)
            chunk_text_lower = chunk_rows_by_id[cid]["content"].lower()
            coverage = (
                sum(1 for t in q_tokens if t in chunk_text_lower) / len(q_tokens)
                if q_tokens
                else 0.0
            )
            blended = 0.35 * (rrf_val / max_possible_rrf) + 0.40 * raw_best + 0.25 * coverage
            # Dampen score when neither keyword nor meaningful token overlap is present
            if k_score == 0.0 and coverage < 0.25:
                blended *= 0.45
            scores[cid] = min(1.0, round(blended, 4))

    ordered_ids = sorted(scores.keys(), key=lambda c: scores[c], reverse=True)[:top_k]
    results: list[RetrievedChunk] = []
    for cid in ordered_ids:
        r = chunk_rows_by_id[cid]
        results.append(
            RetrievedChunk(
                chunk_id=cid,
                article_id=r["article_id"],
                url=r["url"],
                title=r["title"],
                section_heading=r["section_heading"],
                content=r["content"],
                image_ids=json.loads(r["image_ids_json"] or "[]"),
                score=round(scores[cid], 4),
                source_type="article",
            )
        )

    # Check active non-expired expert records via cosine similarity
    now_iso = utc_now()
    for er in expert_rows:
        if er["expires_at"] and er["expires_at"] < now_iso:
            continue
        rec_text = f"Expert FAQ: {er['question']}\nAnswer: {er['answer']}"
        rec_vec = embedder.embed_query(rec_text)
        sim = float(np.dot(query_vec, rec_vec)) if len(rec_vec) == len(query_vec) else 0.0
        if sim >= 0.42:
            results.append(
                RetrievedChunk(
                    chunk_id=er["record_id"],
                    article_id=er["record_id"],
                    url=er["supporting_url"] or "internal://expert-knowledge",
                    title=f"Expert Knowledge: {er['question'][:80]}",
                    section_heading="Approved Human Expert Answer",
                    content=rec_text,
                    image_ids=[],
                    score=round(min(1.0, sim), 4),
                    source_type="expert",
                )
            )

    results.sort(key=lambda x: x.score, reverse=True)
    return results[:top_k]


def fetch_images_for_chunks(db_path: Path, chunks: list[RetrievedChunk]) -> list[dict]:
    image_ids: list[str] = []
    seen: set[str] = set()
    for ch in chunks:
        for img_id in ch.image_ids:
            if img_id not in seen:
                seen.add(img_id)
                image_ids.append(img_id)
    if not image_ids:
        return []

    placeholders = ",".join("?" for _ in image_ids)
    with get_conn(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT image_id, article_id, url, local_path, alt_text, section_heading,
                   vision_description, uncertainty_note
            FROM images
            WHERE image_id IN ({placeholders})
            """,
            image_ids,
        ).fetchall()
    return [dict(r) for r in rows]
