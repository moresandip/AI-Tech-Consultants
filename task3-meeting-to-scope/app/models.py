from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class TranscriptRequirement(BaseModel):
    req_id: str
    title: str
    description: str
    source_quote: str
    speaker: str
    timestamp: str | None = None
    status: Literal["confirmed", "unclear", "disputed"] = "confirmed"
    priority: Literal["must_have", "should_have", "optional"] = "must_have"
    origin: Literal["explicit_client_request", "agent_inferred"] = "explicit_client_request"
    dependencies: list[str] = Field(default_factory=list)
    acceptance_criteria: str = ""


class TranscriptAnalysis(BaseModel):
    project_summary: str
    target_deadline: str | None = None
    budget_constraint: str | None = None
    explicit_exclusions: list[str] = Field(default_factory=list)
    client_commitments: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    requirements: list[TranscriptRequirement]
    chunks_processed: int = 1


class FeasibilityAssessment(BaseModel):
    req_id: str
    classification: Literal[
        "existing_config",
        "existing_with_limitation",
        "custom_dev",
        "needs_clarification",
        "knowledge_unavailable",
    ]
    rationale: str
    cited_urls: list[str] = Field(default_factory=list)
    cited_titles: list[str] = Field(default_factory=list)
    kb_status: str = "answered"


class DeliverableItem(BaseModel):
    deliverable_id: str
    req_id: str
    title: str
    approach: str
    acceptance_criteria: str
    feasibility: str


class ScopeOfWork(BaseModel):
    project_objective: str
    current_problem: str
    agreed_requirements: list[dict]
    proposed_solution: str
    deliverables: list[DeliverableItem]
    explicit_exclusions: list[str]
    assumptions_and_dependencies: list[str]
    acceptance_criteria_summary: list[str]
    client_responsibilities: list[str]
    open_questions_and_risks: list[str]


class TaskEstimate(BaseModel):
    task_id: str
    req_id: str
    deliverable_title: str
    phase: str
    low_hours: float = Field(..., ge=0.0)
    likely_hours: float = Field(..., ge=0.0)
    high_hours: float = Field(..., ge=0.0)
    reasoning: str
    assumptions: str
    dependencies: list[str] = Field(default_factory=list)
    uncertainty_note: str


class EstimationSummary(BaseModel):
    tasks: list[TaskEstimate]
    total_low_hours: float
    total_likely_hours: float
    total_high_hours: float
    hourly_rate: float
    currency: str
    tax_rate: float
    estimated_cost_low: float
    estimated_cost_likely: float
    estimated_cost_high: float
    pricing_disclaimer: str


class ScopeDiffItem(BaseModel):
    change_type: Literal["added", "modified", "removed", "out_of_scope", "timeline_change"]
    req_id: str | None = None
    title: str
    details: str
    baseline_text: str | None = None
    revised_text: str | None = None
    delta_likely_hours: float = 0.0
    requires_separate_quote: bool = False


class ScopeDiffReport(BaseModel):
    baseline_version: int
    revised_version: int
    summary: str
    changes: list[ScopeDiffItem]
    net_delta_low_hours: float
    net_delta_likely_hours: float
    net_delta_high_hours: float


class ProposalDocument(BaseModel):
    executive_summary: str
    client_problem_and_solution: str
    scope_and_deliverables: str
    timeline_and_milestones: str
    effort_and_pricing: str
    client_responsibilities: str
    exclusions_and_dependencies: str
    risks_and_open_questions: str
    approval_and_next_steps: str
    full_markdown: str
