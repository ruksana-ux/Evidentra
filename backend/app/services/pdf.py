from pathlib import Path
import fitz

def extract_pdf(path: str) -> list[dict]:
    doc = fitz.open(path)
    pages = []
    for page_no, page in enumerate(doc, start=1):
        text = page.get_text("text").strip()
        if text:
            pages.append({
                "source_id": f"pdf-{Path(path).stem}-p{page_no}",
                "title": Path(path).name, "url": None, "page": page_no,
                "excerpt": text[:12000], "source_type": "pdf"
            })
    return pages
