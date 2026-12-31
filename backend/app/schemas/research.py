from typing import Any, Literal
from pydantic import BaseModel, Field


class ResearchCreate(BaseModel):
    question: str = Field(min_length=12, max_length=5000)
    scope: str = Field(default="India", max_length=200)
    document_ids: list[str] = []
    target_language: str = Field(default="en", max_length=32)


class TranslationRequest(BaseModel):
    target_language: str = Field(min_length=2, max_length=32)


class PlanApproval(BaseModel):
    approved: bool
    sub_questions: list[str] = Field(default_factory=list, max_length=12)
    constraints: list[str] = Field(default_factory=list, max_length=20)


class OrgSettingsUpdate(BaseModel):
    """Partial update payload for PUT /api/org/settings (admin only)."""

    plan_tier: str | None = Field(default=None, min_length=1, max_length=32)
    monthly_audit_limit: int | None = Field(default=None, ge=1, le=100000)
    audits_used_this_cycle: int | None = Field(default=None, ge=0)
    discrepancy_threshold_inr: float | None = Field(default=None, ge=0)
    min_sources_per_claim: int | None = Field(default=None, ge=1, le=20)
    require_admin_plan_approval: bool | None = None
    brand_name: str | None = Field(default=None, max_length=120)
    brand_color: str | None = Field(default=None, max_length=32)
    logo_url: str | None = Field(default=None, max_length=2048)
    zero_retention_default: bool | None = None


class Evidence(BaseModel):
    source_id: str
    title: str
    url: str | None = None
    page: int | None = None
    citation: str | None = None
    excerpt: str
    source_type: Literal["web", "pdf"]


class Claim(BaseModel):
    text: str
    status: Literal["SUPPORTED", "CONFLICTING", "UNVERIFIED"]
    evidence_ids: list[str] = []
    citations: list[str] = []
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    rationale: str = ""
    explanation: str = ""
    detail: str | None = None
    math_verification: dict[str, Any] | None = None
    math_breakdown: list[str] = []
    math_discrepancies: list[dict[str, Any]] = []
    source_count: int | None = None
    min_sources_required: int | None = None
    severity: str | None = None
    math_severity: str | None = None
    high_severity: bool | None = None
