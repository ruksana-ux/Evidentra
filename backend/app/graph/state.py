from typing import Annotated, Any, NotRequired, TypedDict
import operator

class ResearchState(TypedDict):
    research_id: str
    question: str
    scope: str
    document_ids: NotRequired[list[str]]
    plan: NotRequired[list[str]]
    constraints: NotRequired[list[str]]
    approved: NotRequired[bool]
    web_evidence: NotRequired[list[dict[str, Any]]]
    pdf_evidence: NotRequired[list[dict[str, Any]]]
    claims: NotRequired[list[dict[str, Any]]]
    critique: NotRequired[str]
    report: NotRequired[str]
    events: NotRequired[Annotated[list[dict[str, Any]], operator.add]]
