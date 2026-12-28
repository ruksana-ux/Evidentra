import json
from typing import Any

from fpdf import FPDF


def _pdf_safe(text: str) -> str:
    """Sanitize Unicode punctuation for core PDF Latin-1 fonts."""
    return (
        text.replace("—", "-")
        .replace("–", "-")
        .replace("·", "|")
        .replace("“", '"')
        .replace("”", '"')
        .replace("’", "'")
        .encode("latin-1", "replace")
        .decode("latin-1")
    )


def render_markdown_report(job: dict[str, Any]) -> str:
    if job.get("report"):
        return str(job["report"])
    lines = [
        "# Evidentra Executive Due-Diligence Report",
        f"**Job ID:** `{job.get('id', '')}`",
        f"**Verification Hash (SHA-256):** `{job.get('verification_hash', 'N/A')}`",
        f"**Question:** {job.get('question', '')}",
        f"**Scope:** {job.get('scope', 'Not specified')}",
    ]
    return "\n\n".join(lines)


def render_json_audit_trail(job: dict[str, Any]) -> str:
    payload = {
        "job_id": job.get("id"),
        "status": job.get("status"),
        "question": job.get("question"),
        "scope": job.get("scope"),
        "verified_at": job.get("verified_at"),
        "verification_hash": job.get("verification_hash"),
        "claims": job.get("claims", []),
        "sources": job.get("sources", []),
        "report": job.get("report"),
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def render_pdf_report(job: dict[str, Any]) -> bytes:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    width = pdf.epw

    def write_block(height: float, text: str) -> None:
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(width, height, _pdf_safe(text), wrapmode="CHAR")

    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(width, 10, "Evidentra Executive Due-Diligence Report", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(70, 70, 90)
    write_block(
        5,
        f"Job ID: {job.get('id', '')} | Verified At: {job.get('verified_at', 'N/A')}\n"
        f"SHA-256 Provenance Hash: {job.get('verification_hash', 'N/A')}",
    )
    pdf.ln(4)

    pdf.set_text_color(20, 20, 30)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(width, 7, "Research Question", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    write_block(5, str(job.get("question", "")))
    pdf.ln(3)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(width, 7, "Claim Verification Matrix", new_x="LMARGIN", new_y="NEXT")

    badge_colors = {
        "SUPPORTED": (16, 130, 80),
        "CONFLICTING": (190, 40, 60),
        "UNVERIFIED": (180, 120, 20),
    }

    for idx, claim in enumerate(job.get("claims", []), start=1):
        status = str(claim.get("status", "UNVERIFIED"))
        r, g, b = badge_colors.get(status, (90, 90, 90))
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(r, g, b)
        conf = float(claim.get("confidence", 0.0))
        pdf.set_x(pdf.l_margin)
        pdf.cell(width, 6, _pdf_safe(f"Claim {idx} [{status}] (confidence: {conf:.2f})"), new_x="LMARGIN", new_y="NEXT")

        pdf.set_text_color(20, 20, 30)
        pdf.set_font("Helvetica", "", 10)
        write_block(5, str(claim.get("text", "")))
        rationale = claim.get("rationale") or claim.get("explanation") or ""
        if rationale:
            pdf.set_font("Helvetica", "I", 9)
            write_block(5, f"Rationale: {rationale}")
        citations = claim.get("citations") or claim.get("evidence_ids") or []
        if citations:
            pdf.set_font("Helvetica", "", 9)
            write_block(5, f"Citations: {', '.join(str(c) for c in citations)}")
        pdf.ln(2)

    sources = job.get("sources", [])
    if sources:
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_x(pdf.l_margin)
        pdf.cell(width, 7, "Sources", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9)
        for src in sources:
            cit = src.get("citation") or src.get("url") or src.get("title") or src.get("source_id")
            write_block(5, f"- {src.get('source_id')}: {cit}")

    return bytes(pdf.output())
