from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000)
    context: str | None = Field(default=None, max_length=2000)
    top_k: int = Field(default=6, ge=1, le=15)
    retrieval_mode: Literal["hybrid", "vector", "keyword"] = "hybrid"
    model: str | None = None
    auto_escalate: bool = True


class SourceReference(BaseModel):
    article_id: str
    title: str
    url: str
    section_heading: str
    relevance: float = Field(..., ge=0.0, le=1.0)
    excerpt: str


class ImageReference(BaseModel):
    image_id: str
    article_id: str
    url: str
    local_path: str | None = None
    alt_text: str | None = None
    section_heading: str | None = None
    vision_description: str | None = None
    uncertainty_note: str | None = None


class QueryResponse(BaseModel):
    request_id: str
    answer: str
    status: Literal["answered", "insufficient_evidence"]
    sources: list[SourceReference] = Field(default_factory=list)
    images: list[ImageReference] = Field(default_factory=list)
    confidence: float = Field(..., ge=0.0, le=1.0)
    needs_human: bool = False
    escalation_id: str | None = None
    missing_info: str | None = None
    model: str
    retrieval_mode: str
    latency_ms: float
    cost_usd: float = 0.0


class IngestionRunRequest(BaseModel):
    source: Literal["live_sitemap", "seed"] = "live_sitemap"
    limit: int | None = Field(default=25, ge=1, le=2000)
    resume: bool = True
    vision_enabled: bool = True
    force_reprocess: bool = False


class IngestionRunResponse(BaseModel):
    job_id: str
    status: str
    mode: str
    message: str


class IngestionStatusResponse(BaseModel):
    latest_job: dict | None = None
    manifest_counts: dict[str, int] = Field(default_factory=dict)
    active_articles: int = 0
    active_chunks: int = 0
    processed_images: int = 0


class EscalationCreateRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000)
    context: str | None = None
    reason: str = Field(default="Insufficient documentation in knowledge base")
    retrieved_evidence: list[dict] = Field(default_factory=list)


class EscalationResolveRequest(BaseModel):
    expert_name: str = Field(..., min_length=2, max_length=120)
    expert_answer: str = Field(..., min_length=5, max_length=5000)
    supporting_url: str | None = None
    expires_at: str | None = None
    promote_to_knowledge: bool = True


class EscalationRecord(BaseModel):
    escalation_id: str
    question: str
    context: str | None = None
    reason: str
    status: Literal["open", "resolved", "expired"]
    created_at: str
    resolved_at: str | None = None
    expert_name: str | None = None
    expert_answer: str | None = None
    supporting_url: str | None = None
    expires_at: str | None = None
    knowledge_record_id: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: str = "task1-knowledge-brain"
    active_articles: int
    active_chunks: int
    open_escalations: int
    anthropic_configured: bool
