from app.services.pdf import index_pdf_chunks, search_pdf_chunks
from app.services.search import search_web


def planner_node(state):
    question = state["question"]
    plan = [
        f"Identify authoritative primary sources relevant to: {question}",
        "Extract material requirements, dates, definitions and numerical conditions",
        "Compare independent sources and identify contradictions",
        "List evidence gaps, assumptions and items requiring expert review",
    ]
    return {
        "plan": plan,
        "events": [
            {
                "type": "node",
                "node": "planner",
                "status": "completed",
                "message": "Research plan prepared",
            }
        ],
    }


def web_researcher_node(state):
    evidence = []
    for subq in state.get("plan", [])[:5]:
        evidence.extend(search_web(subq, max_results=3))
    return {
        "web_evidence": evidence,
        "events": [
            {
                "type": "node",
                "node": "web_researcher",
                "status": "completed",
                "message": f"Collected {len(evidence)} web result(s)",
            }
        ],
    }


def pdf_researcher_node(state):
    from app.main import DOCUMENT_STORE

    doc_ids = state.get("document_ids", [])
    job_id = state.get("research_id")
    for doc_id in doc_ids:
        chunks = DOCUMENT_STORE.get(doc_id, [])
        if chunks and job_id:
            index_pdf_chunks(job_id, doc_id, chunks)

    evidence = search_pdf_chunks(
        job_id=job_id,
        document_ids=doc_ids,
        query=state.get("question", ""),
        chunks_by_doc=DOCUMENT_STORE,
        top_k=8,
    )
    return {
        "pdf_evidence": evidence,
        "events": [
            {
                "type": "node",
                "node": "pdf_researcher",
                "status": "completed",
                "message": f"Retrieved {len(evidence)} PDF chunk(s)",
            }
        ],
    }


def verifier_node(state):
    evidence = state.get("web_evidence", []) + state.get("pdf_evidence", [])
    if not evidence or all("Demo mode:" in e.get("excerpt", "") for e in evidence):
        claims = [
            {
                "text": "No independently verifiable evidence has been retrieved for this research request.",
                "status": "UNVERIFIED",
                "evidence_ids": [],
                "explanation": "The system is in demo mode or the available sources did not provide supporting evidence.",
            }
        ]
    else:
        claims = []
        for item in evidence[:12]:
            excerpt = " ".join(item.get("excerpt", "").split())[:450]
            citation = item.get("citation") or item.get("title", "")
            claims.append(
                {
                    "text": f"Evidence excerpt ({citation}): {excerpt}" if citation else f"Evidence excerpt: {excerpt}",
                    "status": "UNVERIFIED",
                    "evidence_ids": [item["source_id"]],
                    "explanation": "Retrieved excerpt is available, but semantic entailment and independent corroboration require review.",
                }
            )
    return {
        "claims": claims,
        "events": [
            {
                "type": "node",
                "node": "verifier",
                "status": "completed",
                "message": f"Prepared {len(claims)} evidence item(s) for verification",
            }
        ],
    }


def critic_node(state):
    unverified = sum(1 for c in state.get("claims", []) if c["status"] != "SUPPORTED")
    critique = (
        f"{unverified} item(s) are not marked SUPPORTED. Check source authority, date, "
        "context, and whether each excerpt directly entails its associated claim."
    )
    return {
        "critique": critique,
        "events": [
            {
                "type": "node",
                "node": "critic",
                "status": "completed",
                "message": "Quality review completed",
            }
        ],
    }


def synthesizer_node(state):
    claims = state.get("claims", [])
    evidence = state.get("web_evidence", []) + state.get("pdf_evidence", [])
    lines = [
        "# Research report",
        f"## Research question\n{state['question']}",
        f"## Scope\n{state.get('scope', 'Not specified')}",
        "## Executive summary",
        "This report is an evidence-review draft. It distinguishes retrieved material from verified conclusions. Do not rely on it as legal, financial, procurement or compliance advice without qualified review.",
        "## Findings and evidence status",
    ]
    for i, claim in enumerate(claims, 1):
        lines.append(
            f"### Finding {i} — {claim['status']}\n{claim['text']}\n\n"
            f"**Assessment:** {claim['explanation']}\n"
            f"**Evidence IDs:** {', '.join(claim.get('evidence_ids', [])) or 'None'}"
        )
    lines += ["## Sources"]
    for item in evidence:
        citation = item.get("citation")
        if citation:
            lines.append(f"- **{item['source_id']}**: {citation} {item.get('url') or ''}".rstrip())
        else:
            loc = f" — page {item['page']}" if item.get("page") else ""
            lines.append(f"- **{item['source_id']}**: {item['title']}{loc}. {item.get('url') or ''}".rstrip())
    lines += [
        f"## Critic review\n{state.get('critique', '')}",
        "## Limitations\nSource coverage, recency, authenticity and legal interpretation must be checked by a human reviewer.",
    ]
    return {
        "report": "\n\n".join(lines),
        "events": [
            {
                "type": "node",
                "node": "synthesizer",
                "status": "completed",
                "message": "Report assembled",
            }
        ],
    }
