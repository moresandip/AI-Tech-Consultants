from __future__ import annotations

from app.config import Settings
from app.models import (
    EstimationSummary,
    FeasibilityAssessment,
    ScopeOfWork,
    TaskEstimate,
    TranscriptRequirement,
)


def estimate_deliverables(
    requirements: list[TranscriptRequirement],
    feasibility: list[FeasibilityAssessment],
    sow: ScopeOfWork,
    settings: Settings,
    *,
    hourly_rate: float | None = None,
    currency: str | None = None,
    tax_rate: float | None = None,
) -> EstimationSummary:
    """Break each deliverable into granular engineering tasks with Low/Likely/High bounds."""
    rate = hourly_rate if hourly_rate is not None else settings.default_hourly_rate
    curr = currency or settings.default_currency
    tax = tax_rate if tax_rate is not None else settings.default_tax_rate

    feas_map = {f.req_id: f for f in feasibility}
    tasks: list[TaskEstimate] = []
    task_idx = 1

    for req in requirements:
        f = feas_map.get(req.req_id)
        cls_label = f.classification if f else "needs_clarification"
        title_lower = req.title.lower()

        if cls_label == "existing_config":
            tasks.append(
                TaskEstimate(
                    task_id=f"TSK-{task_idx:03d}",
                    req_id=req.req_id,
                    deliverable_title=req.title,
                    phase="Admin Configuration & QA",
                    low_hours=1.5,
                    likely_hours=2.5,
                    high_hours=4.0,
                    reasoning="Verified native Brilliant Directories configuration; requires setup, cache clear, and staging verification.",
                    assumptions="Client already has required API keys (e.g., Google Maps) active.",
                    dependencies=req.dependencies,
                    uncertainty_note="Low uncertainty once admin access is provided.",
                )
            )
            task_idx += 1
            continue

        if cls_label == "existing_with_limitation":
            tasks.extend(
                [
                    TaskEstimate(
                        task_id=f"TSK-{task_idx:03d}",
                        req_id=req.req_id,
                        deliverable_title=req.title,
                        phase="Requirements & Widget Investigation",
                        low_hours=2.0,
                        likely_hours=3.0,
                        high_hours=4.5,
                        reasoning="Confirm native module hooks vs custom sidebar/header widget override.",
                        assumptions="Custom Form Manager fields already exist in DB.",
                        dependencies=req.dependencies,
                        uncertainty_note="Moderate uncertainty depending on theme customization level.",
                    ),
                    TaskEstimate(
                        task_id=f"TSK-{task_idx + 1:03d}",
                        req_id=req.req_id,
                        deliverable_title=req.title,
                        phase="Widget / Frontend Implementation & Testing",
                        low_hours=5.0,
                        likely_hours=8.0,
                        high_hours=13.0,
                        reasoning="Build custom filter/drawer/webhook bridge on top of existing BD capability + cross-browser QA.",
                        assumptions="No core PHP kernel patches needed.",
                        dependencies=req.dependencies,
                        uncertainty_note="High bound covers responsive edge cases and filter combinations.",
                    ),
                ]
            )
            task_idx += 2
            continue

        # custom_dev or needs_clarification / knowledge_unavailable
        complexity_mult = 1.5 if any(k in title_lower for k in ("multi-vendor", "stripe connect", "ai ")) else 1.0
        tasks.extend(
            [
                TaskEstimate(
                    task_id=f"TSK-{task_idx:03d}",
                    req_id=req.req_id,
                    deliverable_title=req.title,
                    phase="Discovery, Architecture & Technical Design",
                    low_hours=round(2.5 * complexity_mult, 1),
                    likely_hours=round(4.0 * complexity_mult, 1),
                    high_hours=round(7.0 * complexity_mult, 1),
                    reasoning="Custom feature outside native BD settings requires schema, API contract, and error-handling design.",
                    assumptions="External API credentials/accounts supplied before sprint.",
                    dependencies=req.dependencies,
                    uncertainty_note="High variance until external service sandbox is verified.",
                ),
                TaskEstimate(
                    task_id=f"TSK-{task_idx + 1:03d}",
                    req_id=req.req_id,
                    deliverable_title=req.title,
                    phase="Backend / Integration Implementation",
                    low_hours=round(6.0 * complexity_mult, 1),
                    likely_hours=round(10.0 * complexity_mult, 1),
                    high_hours=round(16.0 * complexity_mult, 1),
                    reasoning="Custom backend endpoints, external API integration, and retry/error handling.",
                    assumptions="Standard REST/webhook integration without legacy data cleanup.",
                    dependencies=req.dependencies,
                    uncertainty_note="Range widens if third-party rate limits or tax rules vary.",
                ),
                TaskEstimate(
                    task_id=f"TSK-{task_idx + 2:03d}",
                    req_id=req.req_id,
                    deliverable_title=req.title,
                    phase="Frontend UI, Automated & Acceptance Testing",
                    low_hours=round(4.0 * complexity_mult, 1),
                    likely_hours=round(6.5 * complexity_mult, 1),
                    high_hours=round(10.0 * complexity_mult, 1),
                    reasoning="UI integration, staging UAT support, and deployment documentation.",
                    assumptions="Client completes UAT within 3 business days.",
                    dependencies=req.dependencies,
                    uncertainty_note="Contingency included for client feedback cycles.",
                ),
            ]
        )
        task_idx += 3

    low_sum = round(sum(t.low_hours for t in tasks), 1)
    likely_sum = round(sum(t.likely_hours for t in tasks), 1)
    high_sum = round(sum(t.high_hours for t in tasks), 1)

    mult = 1.0 + tax
    return EstimationSummary(
        tasks=tasks,
        total_low_hours=low_sum,
        total_likely_hours=likely_sum,
        total_high_hours=high_sum,
        hourly_rate=rate,
        currency=curr,
        tax_rate=tax,
        estimated_cost_low=round(low_sum * rate * mult, 2),
        estimated_cost_likely=round(likely_sum * rate * mult, 2),
        estimated_cost_high=round(high_sum * rate * mult, 2),
        pricing_disclaimer=(
            f"Non-binding planning estimate at {curr} {rate:.2f}/hr (tax={tax*100:.1f}%). "
            "Requires human consultant approval before issuing a commercial quote."
        ),
    )
