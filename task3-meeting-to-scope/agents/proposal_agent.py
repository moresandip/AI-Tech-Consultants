from __future__ import annotations

from app.models import (
    EstimationSummary,
    FeasibilityAssessment,
    ProposalDocument,
    ScopeDiffReport,
    ScopeOfWork,
    TranscriptAnalysis,
)


def build_proposal(
    *,
    project_code: str,
    client_name: str,
    analysis: TranscriptAnalysis,
    feasibility: list[FeasibilityAssessment],
    sow: ScopeOfWork,
    estimate: EstimationSummary,
    diff_report: ScopeDiffReport | None = None,
) -> ProposalDocument:
    """Synthesize a consistent client-ready proposal without promising unverified features."""
    unverified = [
        f.req_id
        for f in feasibility
        if f.classification in ("needs_clarification", "knowledge_unavailable")
    ]
    unverified_note = (
        f" Note: Requirements {', '.join(unverified)} require technical verification before final commitment."
        if unverified
        else ""
    )

    exec_summary = (
        f"Prepared for {client_name} ({project_code}). {sow.project_objective} "
        f"Estimated total effort ranges from {estimate.total_low_hours}h to {estimate.total_high_hours}h "
        f"(likely {estimate.total_likely_hours}h).{unverified_note}"
    )

    deliverables_md = "\n".join(
        f"- **{d.deliverable_id} ({d.req_id}) — {d.title}** [{d.feasibility}]: {d.approach} _Acceptance:_ {d.acceptance_criteria}"
        for d in sow.deliverables
    )

    diff_md = ""
    if diff_report:
        diff_lines = "\n".join(
            f"- **[{c.change_type.upper()}] {c.title}** (Δ {c.delta_likely_hours:+.1f}h"
            + (", Separate Quote Flag" if c.requires_separate_quote else "")
            + f"): {c.details}"
            for c in diff_report.changes
        )
        diff_md = f"\n\n## Change Comparison vs Approved Baseline (v{diff_report.baseline_version})\n{diff_report.summary}\n{diff_lines}"

    timeline = (
        f"Target client deadline: {analysis.target_deadline or 'To be confirmed upon kickoff'}. "
        f"Work is organized into Discovery/Config, Implementation, and Staging UAT milestones."
    )
    effort_pricing = (
        f"- Low: {estimate.total_low_hours}h ({estimate.currency} {estimate.estimated_cost_low:,.2f})\n"
        f"- Likely: {estimate.total_likely_hours}h ({estimate.currency} {estimate.estimated_cost_likely:,.2f})\n"
        f"- High: {estimate.total_high_hours}h ({estimate.currency} {estimate.estimated_cost_high:,.2f})\n"
        f"- {estimate.pricing_disclaimer}"
    )
    exclusions_deps = (
        "**Exclusions:** " + "; ".join(sow.explicit_exclusions) + "\n\n"
        "**Assumptions & Dependencies:** " + "; ".join(sow.assumptions_and_dependencies)
    )
    risks = "; ".join(sow.open_questions_and_risks) or "No blocking open risks identified."
    client_resp = "; ".join(sow.client_responsibilities)
    next_steps = "1. Internal human consultant review and approval.\n2. Client sign-off on Scope, Exclusions, and Estimate Range.\n3. Kickoff & staging access setup."

    full_md = (
        f"# Project Proposal — {client_name} ({project_code})\n\n"
        f"## 1. Executive Summary\n{exec_summary}\n\n"
        f"## 2. Client Problem & Proposed Solution\n{sow.current_problem}\n\n{sow.proposed_solution}\n\n"
        f"## 3. Scope & Deliverables\n{deliverables_md}{diff_md}\n\n"
        f"## 4. Timeline & Milestones\n{timeline}\n\n"
        f"## 5. Estimated Effort & Pricing Assumptions\n{effort_pricing}\n\n"
        f"## 6. Client Responsibilities\n{client_resp}\n\n"
        f"## 7. Exclusions & Dependencies\n{exclusions_deps}\n\n"
        f"## 8. Risks & Open Questions\n{risks}\n\n"
        f"## 9. Approval & Next Steps\n{next_steps}\n"
    )

    return ProposalDocument(
        executive_summary=exec_summary,
        client_problem_and_solution=f"{sow.current_problem}\n\n{sow.proposed_solution}",
        scope_and_deliverables=deliverables_md,
        timeline_and_milestones=timeline,
        effort_and_pricing=effort_pricing,
        client_responsibilities=client_resp,
        exclusions_and_dependencies=exclusions_deps,
        risks_and_open_questions=risks,
        approval_and_next_steps=next_steps,
        full_markdown=full_md,
    )
