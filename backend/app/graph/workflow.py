import asyncio
import time

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.agents.nodes import (
    build_deterministic_synthesis,
    critic_node,
    follow_up_research_node,
    pdf_researcher_node,
    planner_node,
    synthesizer_node,
    verifier_node,
    web_researcher_node,
)
from app.core.config import settings
from app.graph.state import ResearchState


# Total wall-clock budget for post-approval research + verification + synthesis
# LLM calls. Keeps every resumed run comfortably under 20 seconds even when a
# provider stalls; deterministic fallbacks take over as the budget runs out.
POST_APPROVAL_BUDGET_SECONDS = 16.0
VERIFIER_HARD_TIMEOUT_SECONDS = 17.0
SYNTHESIZER_HARD_TIMEOUT_SECONDS = 16.5


def approval_gate(state: ResearchState):
    decision = interrupt(
        {
            "kind": "plan_approval",
            "research_id": state["research_id"],
            "question": state["question"],
            "plan": state.get("plan", []),
        }
    )
    if not decision or not decision.get("approved"):
        return {
            "approved": False,
            "events": [
                {
                    "type": "status",
                    "status": "cancelled",
                    "message": "Research plan was not approved",
                }
            ],
        }
    return {
        "approved": True,
        "plan": decision.get("sub_questions") or state.get("plan", []),
        "constraints": decision.get("constraints", []),
        "post_approval_deadline": time.monotonic() + POST_APPROVAL_BUDGET_SECONDS,
        "events": [
            {
                "type": "status",
                "status": "running",
                "message": "Plan approved; research started",
            }
        ],
    }


def route_after_approval(state):
    return "web_researcher" if state.get("approved") else END


def route_after_critic(state):
    return "follow_up_research" if state.get("needs_follow_up") else "synthesizer"


def should_use_postgres_checkpointer() -> bool:
    return bool((settings.database_url or "").strip()) and (settings.llm_provider or "demo").lower() != "demo"


async def _verifier_node_async(state):
    # Offload sync verification/LLM adjudication so SSE and /cancel stay
    # responsive while a provider call is in flight (strict 15s per call and
    # shared post-approval budget). If the hard deadline still trips, fall
    # back to deterministic verification immediately.
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(verifier_node, state),
            timeout=VERIFIER_HARD_TIMEOUT_SECONDS,
        )
    except Exception:
        return verifier_node({**state, "use_llm": False})


async def _synthesizer_node_async(state):
    # Offload sync synthesis/LLM summary so a stalled provider cannot block
    # the event loop; synthesizer_node enforces the strict 15s timeout and
    # falls back to deterministic report generation. The hard wait_for is a
    # belt-and-suspenders guarantee that this node always returns promptly.
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(synthesizer_node, state),
            timeout=SYNTHESIZER_HARD_TIMEOUT_SECONDS,
        )
    except Exception:
        return build_deterministic_synthesis(state)


def build_graph(checkpointer=None):
    builder = StateGraph(ResearchState)
    builder.add_node("planner", planner_node)
    builder.add_node("approval_gate", approval_gate)
    builder.add_node("web_researcher", web_researcher_node)
    builder.add_node("pdf_researcher", pdf_researcher_node)
    builder.add_node("verifier", _verifier_node_async)
    builder.add_node("critic", critic_node)
    builder.add_node("follow_up_research", follow_up_research_node)
    builder.add_node("synthesizer", _synthesizer_node_async)
    builder.add_edge(START, "planner")
    builder.add_edge("planner", "approval_gate")
    builder.add_conditional_edges(
        "approval_gate",
        route_after_approval,
        {"web_researcher": "web_researcher", END: END},
    )
    builder.add_edge("web_researcher", "pdf_researcher")
    builder.add_edge("pdf_researcher", "verifier")
    builder.add_edge("verifier", "critic")
    builder.add_conditional_edges(
        "critic",
        route_after_critic,
        {"follow_up_research": "follow_up_research", "synthesizer": "synthesizer"},
    )
    builder.add_edge("follow_up_research", "verifier")
    builder.add_edge("synthesizer", END)
    return builder.compile(checkpointer=checkpointer or InMemorySaver())


graph = build_graph()
