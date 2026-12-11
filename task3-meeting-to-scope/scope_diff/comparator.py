from __future__ import annotations

import re
from app.models import (
    EstimationSummary,
    ScopeDiffItem,
    ScopeDiffReport,
    TranscriptAnalysis,
    TranscriptRequirement,
)


def _token_set(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) >= 3}


def _match_requirement(
    cand: TranscriptRequirement,
    baseline_reqs: list[TranscriptRequirement],
) -> TranscriptRequirement | None:
    """Match requirements across meeting revisions by normalized title overlap."""
    cand_tokens = _token_set(cand.title)
    best_match = None
    best_score = 0.0
    for base in baseline_reqs:
        base_tokens = _token_set(base.title)
        if not cand_tokens or not base_tokens:
            continue
        inter = len(cand_tokens & base_tokens)
        overlap_coef = inter / min(len(cand_tokens), len(base_tokens))
        jaccard = inter / len(cand_tokens | base_tokens)
        score = 0.6 * overlap_coef + 0.4 * jaccard
        if score > best_score and (jaccard >= 0.30 or (inter >= 2 and overlap_coef >= 0.40)):
            best_score = score
            best_match = base
    return best_match


def _req_hours_map(estimate: EstimationSummary) -> dict[str, tuple[float, float, float]]:
    totals: dict[str, list[float]] = {}
    for t in estimate.tasks:
        acc = totals.setdefault(t.req_id, [0.0, 0.0, 0.0])
        acc[0] += t.low_hours
        acc[1] += t.likely_hours
        acc[2] += t.high_hours
    return {k: (v[0], v[1], v[2]) for k, v in totals.items()}


def compare_against_baseline(
    *,
    baseline_version: int,
    revised_version: int,
    baseline_analysis: TranscriptAnalysis,
    baseline_estimate: EstimationSummary,
    revised_analysis: TranscriptAnalysis,
    revised_estimate: EstimationSummary,
) -> ScopeDiffReport:
    """Compare a follow-up meeting strictly against the approved baseline (never unapproved drafts)."""
    base_reqs = baseline_analysis.requirements
    rev_reqs = revised_analysis.requirements
    base_hrs = _req_hours_map(baseline_estimate)
    rev_hrs = _req_hours_map(revised_estimate)

    changes: list[ScopeDiffItem] = []
    matched_base_ids: set[str] = set()

    for r_req in rev_reqs:
        b_match = _match_requirement(r_req, base_reqs)
        r_low, r_lik, r_hi = rev_hrs.get(r_req.req_id, (0.0, 0.0, 0.0))

        if b_match is None:
            changes.append(
                ScopeDiffItem(
                    change_type="out_of_scope",
                    req_id=r_req.req_id,
                    title=r_req.title,
                    details="New requirement introduced in follow-up not present in approved baseline; flagged for separate quotation.",
                    baseline_text=None,
                    revised_text=r_req.description,
                    delta_likely_hours=round(r_lik, 1),
                    requires_separate_quote=True,
                )
            )
        else:
            matched_base_ids.add(b_match.req_id)
            b_low, b_lik, b_hi = base_hrs.get(b_match.req_id, (0.0, 0.0, 0.0))
            if r_req.description.strip() != b_match.description.strip() or abs(r_lik - b_lik) > 0.25:
                changes.append(
                    ScopeDiffItem(
                        change_type="modified",
                        req_id=r_req.req_id,
                        title=r_req.title,
                        details=f"Updated from baseline {b_match.req_id}; effort changed from {b_lik:.1f}h to {r_lik:.1f}h.",
                        baseline_text=b_match.description,
                        revised_text=r_req.description,
                        delta_likely_hours=round(r_lik - b_lik, 1),
                        requires_separate_quote=r_lik > b_lik + 2.0,
                    )
                )

    for b_req in base_reqs:
        if b_req.req_id not in matched_base_ids:
            b_low, b_lik, b_hi = base_hrs.get(b_req.req_id, (0.0, 0.0, 0.0))
            changes.append(
                ScopeDiffItem(
                    change_type="removed",
                    req_id=b_req.req_id,
                    title=b_req.title,
                    details=f"Previously approved baseline item ({b_req.req_id}) removed in follow-up.",
                    baseline_text=b_req.description,
                    revised_text=None,
                    delta_likely_hours=round(-b_lik, 1),
                    requires_separate_quote=False,
                )
            )

    if (
        revised_analysis.target_deadline
        and baseline_analysis.target_deadline
        and revised_analysis.target_deadline.lower() != baseline_analysis.target_deadline.lower()
    ):
        changes.append(
            ScopeDiffItem(
                change_type="timeline_change",
                req_id=None,
                title="Target Delivery Date Changed",
                details=f"Target launch moved from '{baseline_analysis.target_deadline}' to '{revised_analysis.target_deadline}'.",
                baseline_text=baseline_analysis.target_deadline,
                revised_text=revised_analysis.target_deadline,
                delta_likely_hours=0.0,
                requires_separate_quote=False,
            )
        )

    net_low = round(revised_estimate.total_low_hours - baseline_estimate.total_low_hours, 1)
    net_lik = round(revised_estimate.total_likely_hours - baseline_estimate.total_likely_hours, 1)
    net_hi = round(revised_estimate.total_high_hours - baseline_estimate.total_high_hours, 1)

    return ScopeDiffReport(
        baseline_version=baseline_version,
        revised_version=revised_version,
        summary=(
            f"Compared follow-up v{revised_version} against approved baseline v{baseline_version}: "
            f"{len(changes)} change(s) detected; net likely effort delta {net_lik:+.1f}h."
        ),
        changes=changes,
        net_delta_low_hours=net_low,
        net_delta_likely_hours=net_lik,
        net_delta_high_hours=net_hi,
    )
