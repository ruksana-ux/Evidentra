from pydantic import BaseModel, Field
from typing import Literal

class ResearchCreate(BaseModel):
    question: str = Field(min_length=12, max_length=5000)
    scope: str = Field(default="India", max_length=200)
    document_ids: list[str] = []

class PlanApproval(BaseModel):
    approved: bool
    sub_questions: list[str] = Field(default_factory=list, max_length=12)
    constraints: list[str] = Field(default_factory=list, max_length=20)

class Evidence(BaseModel):
    source_id: str
    title: str
    url: str | None = None
    page: int | None = None
    excerpt: str
    source_type: Literal["web", "pdf"]

class Claim(BaseModel):
    text: str
    status: Literal["SUPPORTED", "CONFLICTING", "UNVERIFIED"]
    evidence_ids: list[str] = []
    explanation: str = ""
