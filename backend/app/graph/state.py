from typing import Annotated, Any, NotRequired, TypedDict
import operator


class ResearchState(TypedDict):
    research_id: str
    question: str
    scope: str
    org_id: NotRequired[str]
    target_language: NotRequired[str]
    document_ids: NotRequired[list[str]]
    # Per-organization verification policies (Phase 6).
    min_sources_per_claim: NotRequired[int]
    discrepancy_threshold_inr: NotRequired[float]
    # Monotonic deadline (seconds) shared by post-approval nodes so a stalled
    # provider cannot push the whole run past the 20s completion budget.
    post_approval_deadline: NotRequired[float]
    plan: NotRequired[list[str]]
    constraints: NotRequired[list[str]]
    approved: NotRequired[bool]
    web_evidence: NotRequired[list[dict[str, Any]]]
    pdf_evidence: NotRequired[list[dict[str, Any]]]
    claims: NotRequired[list[dict[str, Any]]]
    target_claim: NotRequired[str]
    use_llm: NotRequired[bool]
    critique: NotRequired[str]
    critic_loops: NotRequired[int]
    needs_follow_up: NotRequired[bool]
    follow_up_query: NotRequired[str]
    report: NotRequired[str]
    executive_summary: NotRequired[str]
    verification_hash: NotRequired[str]
    verified_at: NotRequired[str]
    events: NotRequired[Annotated[list[dict[str, Any]], operator.add]]
