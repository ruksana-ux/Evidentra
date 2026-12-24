from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import interrupt, Command
from app.graph.state import ResearchState
from app.agents.nodes import (
    planner_node, web_researcher_node, pdf_researcher_node,
    verifier_node, critic_node, synthesizer_node
)

def approval_gate(state: ResearchState):
    decision = interrupt({
        "kind": "plan_approval",
        "research_id": state["research_id"],
        "question": state["question"],
        "plan": state.get("plan", [])
    })
    if not decision or not decision.get("approved"):
        return {"approved": False, "events":[{"type":"status","status":"cancelled","message":"Research plan was not approved"}]}
    return {
        "approved": True,
        "plan": decision.get("sub_questions") or state.get("plan", []),
        "constraints": decision.get("constraints", []),
        "events":[{"type":"status","status":"running","message":"Plan approved; research started"}]
    }

def route_after_approval(state):
    return "web_researcher" if state.get("approved") else END

def build_graph():
    builder = StateGraph(ResearchState)
    builder.add_node("planner", planner_node)
    builder.add_node("approval_gate", approval_gate)
    builder.add_node("web_researcher", web_researcher_node)
    builder.add_node("pdf_researcher", pdf_researcher_node)
    builder.add_node("verifier", verifier_node)
    builder.add_node("critic", critic_node)
    builder.add_node("synthesizer", synthesizer_node)
    builder.add_edge(START, "planner")
    builder.add_edge("planner", "approval_gate")
    builder.add_conditional_edges("approval_gate", route_after_approval, {"web_researcher":"web_researcher", END:END})
    builder.add_edge("web_researcher", "pdf_researcher")
    builder.add_edge("pdf_researcher", "verifier")
    builder.add_edge("verifier", "critic")
    builder.add_edge("critic", "synthesizer")
    builder.add_edge("synthesizer", END)
    return builder.compile(checkpointer=InMemorySaver())

graph = build_graph()
