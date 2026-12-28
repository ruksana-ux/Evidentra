import re
from typing import Any

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "have", "has", "had", "not", "but", "into", "onto", "must", "shall", "will",
    "can", "may", "any", "all", "per", "under", "over", "than", "then", "also",
}

_NEGATION_TOKENS = {"not", "no", "never", "exempt", "waived", "prohibited", "without", "none"}


def format_citation(item: dict[str, Any]) -> str:
    """Return a standardized [filename · Page X] or [URL] citation string."""
    if item.get("citation"):
        return str(item["citation"])
    if item.get("source_type") == "pdf" or item.get("page_number") or item.get("page"):
        page = item.get("page_number") or item.get("page") or 1
        title = item.get("title") or "document.pdf"
        return f"[{title} · Page {page}]"
    if item.get("url"):
        return f"[{item['url']}]"
    return f"[{item.get('title') or item.get('source_id', 'source')}]"


def _keywords(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", text.lower())
        if len(tok) > 2 and tok not in _STOPWORDS
    }


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\b\d[\d,]*(?:\.\d+)?\b", text))


def decompose_findings(evidence: list[dict[str, Any]]) -> list[str]:
    """Stage 1: Decompose retrieved non-demo evidence into atomic claim statements."""
    claims: list[str] = []
    seen: set[str] = set()
    for item in evidence:
        excerpt = " ".join(str(item.get("excerpt", "")).split())
        if not excerpt or "Demo mode:" in excerpt:
            continue
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", excerpt) if len(s.strip()) >= 15]
        if not sentences:
            sentences = [excerpt[:300]]
        for sentence in sentences[:3]:
            normalized = sentence[:320]
            key = normalized.lower()
            if key not in seen:
                seen.add(key)
                claims.append(normalized)
            if len(claims) >= 12:
                return claims
    return claims


def score_claim_entailment(claim_text: str, evidence: list[dict[str, Any]]) -> dict[str, Any]:
    """Stage 2: Match an atomic claim against retrieved evidence and score entailment/contradiction."""
    real_evidence = [e for e in evidence if "Demo mode:" not in str(e.get("excerpt", ""))]
    if not real_evidence:
        return {
            "text": claim_text,
            "status": "UNVERIFIED",
            "evidence_ids": [],
            "citations": [],
            "confidence": 0.0,
            "rationale": "No non-demo evidence available to verify this claim.",
            "explanation": "No non-demo evidence available to verify this claim.",
        }

    claim_kw = _keywords(claim_text)
    claim_nums = _numbers(claim_text)
    claim_neg = bool(set(re.findall(r"[a-z]+", claim_text.lower())) & _NEGATION_TOKENS)

    matched: list[tuple[float, dict[str, Any]]] = []
    for item in real_evidence:
        excerpt = str(item.get("excerpt", ""))
        ev_kw = _keywords(excerpt)
        if not claim_kw:
            overlap = 0.0
        else:
            overlap = len(claim_kw & ev_kw) / len(claim_kw)
        if overlap >= 0.35 or (claim_text.lower() in excerpt.lower()):
            matched.append((overlap, item))

    matched.sort(key=lambda pair: pair[0], reverse=True)
    top_items = [item for _, item in matched[:4]]

    if not top_items:
        return {
            "text": claim_text,
            "status": "UNVERIFIED",
            "evidence_ids": [],
            "citations": [],
            "confidence": 0.2,
            "rationale": "Retrieved sources do not sufficiently overlap with the claim's key terms.",
            "explanation": "Retrieved sources do not sufficiently overlap with the claim's key terms.",
        }

    # Check for material contradictions across matched evidence (conflicting numbers or polarity)
    num_sets = [_numbers(str(it.get("excerpt", ""))) for it in top_items if _numbers(str(it.get("excerpt", "")))]
    neg_flags = [
        bool(set(re.findall(r"[a-z]+", str(it.get("excerpt", "")).lower())) & _NEGATION_TOKENS)
        for it in top_items
    ]
    has_numeric_conflict = len(num_sets) >= 2 and any(ns != num_sets[0] for ns in num_sets[1:])
    has_polarity_conflict = len(set(neg_flags)) > 1 or (claim_neg and False in neg_flags)

    evidence_ids = [str(it["source_id"]) for it in top_items]
    citations = [format_citation(it) for it in top_items]

    if has_numeric_conflict or has_polarity_conflict:
        rationale = (
            "Conflicting figures or polarity detected across matched sources: "
            + ", ".join(citations)
        )
        return {
            "text": claim_text,
            "status": "CONFLICTING",
            "evidence_ids": evidence_ids,
            "citations": citations,
            "confidence": 0.85,
            "rationale": rationale,
            "explanation": rationale,
        }

    best_score = matched[0][0]
    nums_match = not claim_nums or any(claim_nums <= _numbers(str(it.get("excerpt", ""))) for it in top_items)
    if best_score >= 0.5 and nums_match:
        confidence = round(min(0.98, 0.65 + 0.3 * best_score), 2)
        rationale = f"Directly entailed by retrieved evidence ({', '.join(citations)})."
        return {
            "text": claim_text,
            "status": "SUPPORTED",
            "evidence_ids": evidence_ids,
            "citations": citations,
            "confidence": confidence,
            "rationale": rationale,
            "explanation": rationale,
        }

    rationale = "Partial lexical match found, but full entailment is not established."
    return {
        "text": claim_text,
        "status": "UNVERIFIED",
        "evidence_ids": evidence_ids,
        "citations": citations,
        "confidence": round(min(0.55, 0.25 + 0.3 * best_score), 2),
        "rationale": rationale,
        "explanation": rationale,
    }


def verify_evidence(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Run two-stage decomposition + entailment verification over retrieved evidence."""
    atomic_claims = decompose_findings(evidence)
    if not atomic_claims:
        msg = "No independently verifiable evidence has been retrieved for this research request."
        return [
            {
                "text": msg,
                "status": "UNVERIFIED",
                "evidence_ids": [],
                "citations": [],
                "confidence": 0.0,
                "rationale": "The system is in demo mode or the available sources did not provide supporting evidence.",
                "explanation": "The system is in demo mode or the available sources did not provide supporting evidence.",
            }
        ]
    return [score_claim_entailment(claim, evidence) for claim in atomic_claims]
