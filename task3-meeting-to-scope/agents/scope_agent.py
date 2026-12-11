from __future__ import annotations

from app.models import (
    DeliverableItem,
    FeasibilityAssessment,
    ScopeOfWork,
    TranscriptAnalysis,
)


def build_scope_of_work(
    analysis: TranscriptAnalysis,
    feasibility: list[FeasibilityAssessment],
) -> ScopeOfWork:
    """Convert analyzed transcript requirements + Task 1 feasibility checks into a formal Scope of Work."""
    feas_map = {f.req_id: f for f in feasibility}

    deliverables: list[DeliverableItem] = []
    agreed_reqs: list[dict] = []
    assumptions: list[str] = []
    ac_summary: list[str] = []
    open_risks = list(analysis.open_questions) + list(analysis.contradictions)

    for idx, req in enumerate(analysis.requirements, start=1):
        f = feas_map.get(req.req_id)
        cls_label = f.classification if f else "needs_clarification"

        if cls_label == "existing_config":
            approach = "Configure using built-in Brilliant Directories admin settings (no custom core code)."
        elif cls_label == "existing_with_limitation":
            approach = "Leverage native Brilliant Directories module where available and extend with targeted custom widget/JS/CSS."
        elif cls_label == "custom_dev":
            approach = "Custom application/API development required beyond native BD settings."
        else:
            approach = "Pending technical verification / specialist clarification before committing implementation design."
            open_risks.append(f"{req.req_id} ({req.title}) needs technical feasibility sign-off.")

        ac = req.acceptance_criteria or f"Verified end-to-end in staging for {req.title}."
        deliverables.append(
            DeliverableItem(
                deliverable_id=f"DEL-{idx:03d}",
                req_id=req.req_id,
                title=req.title,
                approach=approach,
                acceptance_criteria=ac,
                feasibility=cls_label,
            )
        )
        agreed_reqs.append(
            {
                "req_id": req.req_id,
                "title": req.title,
                "status": req.status,
                "priority": req.priority,
                "origin": req.origin,
                "feasibility": cls_label,
                "source_quote": req.source_quote,
                "speaker": req.speaker,
                "timestamp": req.timestamp,
            }
        )
        ac_summary.append(f"{req.req_id}: {ac}")
        for dep in req.dependencies:
            assumptions.append(f"{req.req_id} depends on: {dep}")

    if analysis.target_deadline:
        assumptions.append(f"Target delivery window noted by client: {analysis.target_deadline} (subject to timely client assets and sign-off).")
    if analysis.budget_constraint:
        assumptions.append(f"Budget constraint noted: {analysis.budget_constraint}.")

    return ScopeOfWork(
        project_objective=f"Deliver agreed platform enhancements for {analysis.project_summary[:180]}",
        current_problem="Client reported manual friction, missing search/checkout workflows, and UX limitations in current directory setup.",
        agreed_requirements=agreed_reqs,
        proposed_solution=(
            "Prioritize native Brilliant Directories configurations wherever verified via the Knowledge Brain, "
            "and isolate custom widgets/integrations into clearly bounded deliverables with testable acceptance criteria."
        ),
        deliverables=deliverables,
        explicit_exclusions=analysis.explicit_exclusions or ["Unrequested billing, core database migrations, and third-party license fees."],
        assumptions_and_dependencies=list(dict.fromkeys(assumptions)) or ["Staging environment access provided prior to kickoff."],
        acceptance_criteria_summary=ac_summary,
        client_responsibilities=analysis.client_commitments or ["Provide admin access, brand assets, and timely staging UAT sign-off."],
        open_questions_and_risks=list(dict.fromkeys(open_risks)),
    )
