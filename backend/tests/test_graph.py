import asyncio
from types import SimpleNamespace
import sys
from uuid import uuid4

import fitz
import pytest
from langgraph.types import Command
from pydantic import ValidationError

from app.agents.nodes import (
    critic_node,
    pdf_researcher_node,
    planner_node,
    synthesizer_node,
    verifier_node,
)
from app.core.config import settings
from app.graph.workflow import build_graph
from app.schemas.research import Claim
from app.services.pdf import extract_pdf
from app.services.search import search_web


def test_planner_generates_sub_questions():
    state = {
        "research_id": "res-1",
        "question": "What are the eligibility and financial requirements for this tender?",
        "scope": "India",
    }
    result = planner_node(state)
    plan = result["plan"]
    assert len(plan) == 4
    assert state["question"] in plan[0]
    assert result["events"] == [
        {
            "type": "node",
            "node": "planner",
            "status": "completed",
            "message": "Research plan prepared",
        }
    ]


def test_graph_interrupt_edit_and_resume_to_completion(monkeypatch):
    async def _run():
        monkeypatch.setattr(settings, "tavily_api_key", "")
        test_graph = build_graph()
        thread_id = f"thread-{uuid4()}"
        config = {"configurable": {"thread_id": thread_id}}

        initial = {
            "research_id": thread_id,
            "question": "Analyze compliance deadlines and eligibility rules in the tender.",
            "scope": "India",
            "document_ids": [],
        }

        paused = await test_graph.ainvoke(initial, config=config)
        snapshot = await test_graph.aget_state(config)
        assert snapshot.next == ("approval_gate",)
        assert len(paused["plan"]) == 4

        edited_plan = [
            "Verify statutory filing deadlines in the primary notification.",
            "Check minimum turnover eligibility criteria.",
        ]
        completed = await test_graph.ainvoke(
            Command(
                resume={
                    "approved": True,
                    "sub_questions": edited_plan,
                    "constraints": ["Primary sources only"],
                }
            ),
            config=config,
        )

        final_snapshot = await test_graph.aget_state(config)
        assert final_snapshot.next == ()
        assert completed["approved"] is True
        assert completed["plan"] == edited_plan
        assert completed["constraints"] == ["Primary sources only"]
        assert "# Research report" in completed["report"]
        assert completed["claims"][0]["status"] == "UNVERIFIED"

        node_names = [ev.get("node") for ev in completed["events"] if ev.get("type") == "node"]
        assert node_names == [
            "planner",
            "web_researcher",
            "pdf_researcher",
            "verifier",
            "critic",
            "synthesizer",
        ]

    asyncio.run(_run())


def test_graph_rejects_plan_and_stops():
    async def _run():
        test_graph = build_graph()
        thread_id = f"thread-{uuid4()}"
        config = {"configurable": {"thread_id": thread_id}}

        await test_graph.ainvoke(
            {
                "research_id": thread_id,
                "question": "Evaluate procurement risks and vendor qualification rules.",
                "scope": "India",
                "document_ids": [],
            },
            config=config,
        )

        cancelled = await test_graph.ainvoke(
            Command(resume={"approved": False}),
            config=config,
        )
        assert cancelled["approved"] is False
        assert cancelled.get("report") is None
        assert cancelled["events"][-1]["status"] == "cancelled"

    asyncio.run(_run())


def test_claim_statuses_and_critic_gap_check():
    for valid_status in ("SUPPORTED", "CONFLICTING", "UNVERIFIED"):
        claim = Claim(text="Sample claim", status=valid_status, evidence_ids=["web-1"])
        assert claim.status == valid_status

    with pytest.raises(ValidationError):
        Claim(text="Invalid", status="CONFIRMED")

    # Demo / empty evidence -> single UNVERIFIED claim
    empty_res = verifier_node({"web_evidence": [], "pdf_evidence": []})
    assert len(empty_res["claims"]) == 1
    assert empty_res["claims"][0]["status"] == "UNVERIFIED"

    # Real/non-demo evidence -> evidence-linked claims
    real_res = verifier_node(
        {
            "web_evidence": [
                {"source_id": "web-1", "excerpt": "Deadline is 31 March 2026."}
            ],
            "pdf_evidence": [
                {"source_id": "pdf-doc-p1", "excerpt": "Minimum turnover is INR 5 crore."}
            ],
        }
    )
    assert len(real_res["claims"]) == 2
    assert real_res["claims"][0]["evidence_ids"] == ["web-1"]
    assert real_res["claims"][1]["evidence_ids"] == ["pdf-doc-p1"]

    # Critic counts claims not marked SUPPORTED (CONFLICTING + UNVERIFIED)
    mixed_claims = [
        {"text": "A", "status": "SUPPORTED"},
        {"text": "B", "status": "CONFLICTING"},
        {"text": "C", "status": "UNVERIFIED"},
    ]
    critique_mixed = critic_node({"claims": mixed_claims})["critique"]
    assert critique_mixed.startswith("2 item(s) are not marked SUPPORTED.")

    all_supported = [{"text": "A", "status": "SUPPORTED"}]
    critique_ok = critic_node({"claims": all_supported})["critique"]
    assert critique_ok.startswith("0 item(s) are not marked SUPPORTED.")


def test_pdf_extraction_in_memory_and_pdf_researcher(tmp_path, monkeypatch):
    pdf_path = tmp_path / "tender_notice.pdf"
    doc = fitz.open()
    page1 = doc.new_page()
    page1.insert_text((72, 72), "Page 1: Eligibility requires 5 years of experience.")
    doc.new_page()  # Blank page should be skipped
    page3 = doc.new_page()
    page3.insert_text((72, 72), "Page 3: Submission deadline is 15 April 2026.")
    doc.save(pdf_path)
    doc.close()

    extracted = extract_pdf(str(pdf_path))
    assert len(extracted) == 2
    assert extracted[0]["page"] == 1
    assert extracted[0]["page_number"] == 1
    assert extracted[0]["paragraph_index"] == 0
    assert extracted[0]["char_start"] >= 0
    assert extracted[0]["char_end"] > extracted[0]["char_start"]
    assert extracted[0]["citation"] == "[tender_notice.pdf · Page 1]"
    assert extracted[0]["source_id"] == "pdf-tender_notice-p1-c0"
    assert "5 years of experience" in extracted[0]["excerpt"]
    assert extracted[1]["page"] == 3
    assert extracted[1]["page_number"] == 3
    assert extracted[1]["citation"] == "[tender_notice.pdf · Page 3]"
    assert extracted[1]["source_id"] == "pdf-tender_notice-p3-c1"
    assert extracted[1]["source_type"] == "pdf"

    import app.main as main_module

    monkeypatch.setitem(main_module.DOCUMENT_STORE, "doc-123", extracted)
    node_out = pdf_researcher_node(
        {"research_id": "job-pdf-1", "question": "submission deadline", "document_ids": ["doc-123"]}
    )
    assert len(node_out["pdf_evidence"]) == 2
    assert node_out["pdf_evidence"][0]["page_number"] == 3  # Ranked higher for 'submission deadline'


def test_durable_checkpointer_resume_across_graph_instances(monkeypatch):
    from langgraph.checkpoint.memory import InMemorySaver
    from app.graph.workflow import should_use_postgres_checkpointer

    monkeypatch.setattr(settings, "database_url", "")
    monkeypatch.setattr(settings, "llm_provider", "demo")
    assert should_use_postgres_checkpointer() is False

    monkeypatch.setattr(settings, "database_url", "postgresql://user:pass@localhost:5432/db")
    monkeypatch.setattr(settings, "llm_provider", "demo")
    assert should_use_postgres_checkpointer() is False

    monkeypatch.setattr(settings, "llm_provider", "openai")
    assert should_use_postgres_checkpointer() is True

    monkeypatch.setattr(settings, "llm_provider", "demo")
    monkeypatch.setattr(settings, "tavily_api_key", "")
    shared_saver = InMemorySaver()
    thread_id = f"restart-thread-{uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}

    async def _run():
        graph_before_restart = build_graph(checkpointer=shared_saver)
        await graph_before_restart.ainvoke(
            {
                "research_id": thread_id,
                "question": "Verify durable checkpointing across server restarts.",
                "scope": "India",
                "document_ids": [],
            },
            config=config,
        )

        # Simulate process restart with a fresh graph compiled against the same checkpointer
        graph_after_restart = build_graph(checkpointer=shared_saver)
        snapshot = await graph_after_restart.aget_state(config)
        assert snapshot.next == ("approval_gate",)

        resumed = await graph_after_restart.ainvoke(
            Command(resume={"approved": True, "sub_questions": ["Verify checkpoint"], "constraints": []}),
            config=config,
        )
        assert "# Research report" in resumed["report"]

    asyncio.run(_run())


def test_llm_provider_routing(monkeypatch):
    from app.services.llm import get_chat_model

    monkeypatch.setattr(settings, "llm_provider", "demo")
    assert get_chat_model() is None

    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "gem-test-key")
    gemini_llm = get_chat_model()
    assert gemini_llm is not None
    assert "generativelanguage.googleapis.com" in str(gemini_llm.openai_api_base)

    monkeypatch.setattr(settings, "llm_provider", "groq")
    monkeypatch.setattr(settings, "groq_api_key", "gsk-test-key")
    groq_llm = get_chat_model()
    assert groq_llm is not None
    assert "api.groq.com" in str(groq_llm.openai_api_base)


def test_search_web_demo_fallback_and_mocked_tavily(monkeypatch):
    monkeypatch.setattr(settings, "tavily_api_key", "")
    demo_results = search_web("tender eligibility")
    assert len(demo_results) == 1
    assert demo_results[0]["source_id"] == "web-demo-1"
    assert "Demo mode:" in demo_results[0]["excerpt"]

    calls = []

    class FakeTavilyClient:
        def __init__(self, api_key: str):
            calls.append(("init", api_key))

        def search(self, query: str, max_results: int = 5, search_depth: str = "advanced"):
            calls.append(("search", query, max_results, search_depth))
            return {
                "results": [
                    {
                        "title": "Official Gazette",
                        "url": "https://example.gov/notice",
                        "content": "Primary statutory requirement.",
                    }
                ]
            }

    monkeypatch.setattr(settings, "tavily_api_key", "tvly-test-key")
    monkeypatch.setitem(
        sys.modules,
        "tavily",
        SimpleNamespace(TavilyClient=FakeTavilyClient),
    )

    live_results = search_web("statutory notice", max_results=2)
    assert calls == [
        ("init", "tvly-test-key"),
        ("search", "statutory notice", 2, "advanced"),
    ]
    assert live_results == [
        {
            "source_id": "web-1",
            "title": "Official Gazette",
            "url": "https://example.gov/notice",
            "excerpt": "Primary statutory requirement.",
            "source_type": "web",
        }
    ]


def test_synthesizer_formats_sources_and_critic():
    out = synthesizer_node(
        {
            "question": "Check compliance",
            "scope": "India",
            "claims": [
                {
                    "text": "Claim 1",
                    "status": "SUPPORTED",
                    "explanation": "Backed by PDF.",
                    "evidence_ids": ["pdf-a-p1"],
                }
            ],
            "web_evidence": [],
            "pdf_evidence": [
                {
                    "source_id": "pdf-a-p1",
                    "title": "a.pdf",
                    "page": 1,
                    "url": None,
                }
            ],
            "critique": "0 item(s) are not marked SUPPORTED.",
        }
    )
    assert "# Research report" in out["report"]
    assert "pdf-a-p1" in out["report"]
    assert "page 1" in out["report"]
