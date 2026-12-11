from __future__ import annotations

from app.knowledge_client import KnowledgeBrainClient
from app.models import FeasibilityAssessment, TranscriptRequirement


def _classify_from_kb(req: TranscriptRequirement, answer: str, kb_status: str) -> str:
    lower_ans = answer.lower()
    lower_req = f"{req.title} {req.description}".lower()

    if kb_status == "knowledge_unavailable":
        return "knowledge_unavailable"
    if kb_status == "insufficient_evidence":
        return "needs_clarification"

    # Check explicit limitations / negative capabilities documented in KB
    if any(
        phrase in lower_ans
        for phrase in (
            "does not provide",
            "not native",
            "do not automatically appear",
            "requires custom",
            "external",
            "not built-in",
        )
    ):
        if any(k in lower_req for k in ("multi-vendor", "ups", "stripe connect", "ai ", "export", "csv/pdf")):
            return "custom_dev"
        return "existing_with_limitation"

    if any(
        phrase in lower_ans
        for phrase in (
            "built-in",
            "sidebar manager",
            "design settings",
            "email templates",
            "google maps",
            "webhooks",
            "natively supports",
        )
    ):
        # If requirement also asks for custom drawer or extra field filter beyond native toggle
        if any(k in lower_req for k in ("slide-up drawer", "price tier", "live result count", "twilio")):
            return "existing_with_limitation"
        return "existing_config"

    return "needs_clarification"


async def check_feasibility(
    requirements: list[TranscriptRequirement],
    kb_client: KnowledgeBrainClient,
    request_id: str | None = None,
) -> list[FeasibilityAssessment]:
    """Query Task 1 Knowledge Brain API for each requirement before proposing custom code."""
    assessments: list[FeasibilityAssessment] = []

    for req in requirements:
        query_text = f"Does Brilliant Directories natively support: {req.title}. Details: {req.description}"
        res = await kb_client.query(query_text, request_id=request_id)

        if not res.ok:
            assessments.append(
                FeasibilityAssessment(
                    req_id=req.req_id,
                    classification="knowledge_unavailable",
                    rationale=f"Task 1 Knowledge Brain unavailable ({res.error}); cannot verify native product capability.",
                    kb_status="knowledge_unavailable",
                )
            )
            continue

        classification = _classify_from_kb(req, res.answer, res.status)
        urls = [s["url"] for s in res.sources[:3] if s.get("url")]
        titles = [s["title"] for s in res.sources[:3] if s.get("title")]

        if classification == "needs_clarification":
            rationale = (
                "Knowledge Brain did not find decisive product documentation for this feature; "
                "flagging for technical spike / human specialist review rather than guessing."
            )
        else:
            rationale = res.answer[:420]

        assessments.append(
            FeasibilityAssessment(
                req_id=req.req_id,
                classification=classification,
                rationale=rationale,
                cited_urls=urls,
                cited_titles=titles,
                kb_status=res.status,
            )
        )

    return assessments
