from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
import httpx
from anthropic import AsyncAnthropic

from app.config import Settings


MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


@dataclass
class VisionResult:
    local_path: str | None
    image_hash: str | None
    description: str
    uncertainty_note: str | None
    model_used: str | None


VISION_PROMPT = """You are analyzing a screenshot from a SaaS product help center (Brilliant Directories).
Surrounding article text:
{nearby_text}

Image alt text: {alt_text}

Extract concrete, factual UI details visible in the screenshot:
- Exact menu paths, tabs, field labels, toggles, and button names.
- Any visible default values, limits, warnings, or error messages.
- Do NOT invent or guess labels that are blurry, cut off, or illegible. Record them in uncertainty_note instead.

Respond strictly as JSON with keys:
- "description": concise factual summary (2-4 sentences) of what the screenshot shows and exact UI labels.
- "uncertainty_note": null if everything relevant is clear, otherwise a brief note about illegible or cropped elements.
"""


def _guess_extension(url: str, content_type: str | None) -> str:
    if content_type:
        ct = content_type.split(";")[0].strip().lower()
        for ext, mime in MEDIA_TYPES.items():
            if mime == ct:
                return ext
    path_part = url.split("?")[0].lower()
    for ext in MEDIA_TYPES:
        if path_part.endswith(ext):
            return ext
    return ".png"


async def process_article_image(
    *,
    image_id: str,
    image_url: str,
    alt_text: str,
    nearby_text: str,
    settings: Settings,
    http_client: httpx.AsyncClient,
    anthropic_client: AsyncAnthropic | None,
) -> VisionResult:
    """Download an article screenshot and extract visible UI labels via Claude Vision."""
    local_path: str | None = None
    image_bytes: bytes | None = None
    media_type = "image/png"

    try:
        resp = await http_client.get(image_url, timeout=15.0, follow_redirects=True)
        if resp.status_code == 200 and resp.content:
            content_type = resp.headers.get("content-type", "")
            if content_type.startswith("image/") or any(
                image_url.lower().split("?")[0].endswith(ext) for ext in MEDIA_TYPES
            ):
                ext = _guess_extension(image_url, content_type)
                media_type = MEDIA_TYPES.get(ext, "image/png")
                target = settings.images_dir / f"{image_id}{ext}"
                target.write_bytes(resp.content)
                local_path = str(target)
                image_bytes = resp.content
    except Exception:
        # Image download is best-effort; alt_text + nearby_text remain indexed
        pass

    if image_bytes is None:
        fallback_desc = f"Image reference unavailable offline. Alt text: {alt_text or 'none'}."
        return VisionResult(
            local_path=None,
            image_hash=None,
            description=fallback_desc,
            uncertainty_note="Screenshot could not be downloaded; relying on alt text and surrounding prose.",
            model_used=None,
        )

    image_hash = hashlib.sha256(image_bytes).hexdigest()

    if not settings.enable_vision_ingestion or anthropic_client is None or not settings.anthropic_api_key:
        fallback_desc = alt_text or "Screenshot cached locally; vision extraction skipped (no API key or disabled)."
        return VisionResult(
            local_path=local_path,
            image_hash=image_hash,
            description=fallback_desc,
            uncertainty_note="Vision model not invoked; description reflects alt text only.",
            model_used=None,
        )

    # Skip oversized images (>4MB) safely
    if len(image_bytes) > 4 * 1024 * 1024:
        return VisionResult(
            local_path=local_path,
            image_hash=image_hash,
            description=alt_text or "Screenshot exceeds 4MB vision limit.",
            uncertainty_note="Image exceeds 4MB size limit for vision extraction.",
            model_used=None,
        )

    model_id = settings.claude_fast_model
    b64_data = base64.standard_b64encode(image_bytes).decode("ascii")
    prompt = VISION_PROMPT.format(
        nearby_text=(nearby_text or "N/A")[:500],
        alt_text=alt_text or "N/A",
    )

    try:
        message = await anthropic_client.messages.create(
            model=model_id,
            max_tokens=350,
            temperature=0.0,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": b64_data,
                            },
                        },
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
        )
        raw_text = "".join(
            block.text for block in message.content if getattr(block, "type", "") == "text"
        ).strip()
        # Strip markdown fences if model returns ```json ... ```
        cleaned = raw_text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(cleaned)
        return VisionResult(
            local_path=local_path,
            image_hash=image_hash,
            description=str(parsed.get("description") or alt_text or "Screenshot analyzed."),
            uncertainty_note=parsed.get("uncertainty_note"),
            model_used=model_id,
        )
    except Exception as exc:
        return VisionResult(
            local_path=local_path,
            image_hash=image_hash,
            description=alt_text or "Screenshot cached locally.",
            uncertainty_note=f"Vision extraction failed: {type(exc).__name__}",
            model_used=model_id,
        )
