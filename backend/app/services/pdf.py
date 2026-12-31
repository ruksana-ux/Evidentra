from pathlib import Path
import json
import re
import threading
from typing import Any

import fitz

from app.core.config import settings

EMBEDDING_DIM = 384
_EMBEDDER = None
_EMBEDDER_LOCK = threading.Lock()


def _get_embedder():
    global _EMBEDDER
    if _EMBEDDER is None:
        with _EMBEDDER_LOCK:
            if _EMBEDDER is None:
                from sentence_transformers import SentenceTransformer

                _EMBEDDER = SentenceTransformer("all-MiniLM-L6-v2")
    return _EMBEDDER


def prewarm_embedder() -> None:
    """Load the local embedding model in the background after server startup.

    The first SentenceTransformer load can take ~17s; prewarming prevents that
    cold-start cost from delaying the first PDF-aware research run.
    """
    try:
        _get_embedder()
    except Exception:
        pass


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Compute 384-dimensional embeddings using all-MiniLM-L6-v2."""
    if not texts:
        return []
    model = _get_embedder()
    vectors = model.encode(texts, normalize_embeddings=True)
    return [vec.tolist() for vec in vectors]


def _clamp_bbox(
    bbox: list[float] | tuple[float, ...] | fitz.Rect,
    page_width: float,
    page_height: float,
) -> list[float]:
    """Clamp a raw PDF rectangle to the page and return [x0, y0, x1, y1]."""
    if isinstance(bbox, fitz.Rect):
        x0, y0, x1, y1 = bbox.x0, bbox.y0, bbox.x1, bbox.y1
    else:
        x0, y0, x1, y1 = (float(v) for v in bbox)
    x0 = max(0.0, min(x0, page_width))
    x1 = max(0.0, min(x1, page_width))
    y0 = max(0.0, min(y0, page_height))
    y1 = max(0.0, min(y1, page_height))
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    return [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]


def _normalize_bbox(
    bbox: list[float], page_width: float, page_height: float
) -> list[float]:
    if page_width <= 0 or page_height <= 0:
        return [0.0, 0.0, 0.0, 0.0]
    x0, y0, x1, y1 = bbox
    return [
        round(max(0.0, min(1.0, x0 / page_width)), 6),
        round(max(0.0, min(1.0, y0 / page_height)), 6),
        round(max(0.0, min(1.0, x1 / page_width)), 6),
        round(max(0.0, min(1.0, y1 / page_height)), 6),
    ]


def _page_paragraph_blocks(page: fitz.Page) -> list[dict[str, Any]]:
    """Return ordered text blocks with line-level text and bounding boxes."""
    page_dict = page.get_text("dict", sort=True)
    paragraphs: list[dict[str, Any]] = []
    for block in page_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        lines: list[dict[str, Any]] = []
        for line in block.get("lines", []):
            line_text = "".join(
                str(span.get("text", "")) for span in line.get("spans", [])
            ).strip()
            if not line_text:
                continue
            line_bbox = fitz.Rect(line.get("bbox", block.get("bbox")))
            lines.append({"text": line_text, "bbox": line_bbox})
        if not lines:
            continue
        paragraphs.append(
            {
                "text": "\n".join(line["text"] for line in lines),
                "lines": lines,
                "bbox": fitz.Rect(block.get("bbox", lines[0]["bbox"])),
            }
        )
    return paragraphs


def extract_pdf(
    path: str,
    chunk_size: int = 800,
    overlap: int = 100,
    filename: str | None = None,
) -> list[dict[str, Any]]:
    """Extract PDF chunks with page, paragraph, char-offset and bbox metadata.

    Every chunk includes ``bbox`` ([x0, y0, x1, y1] in PDF points),
    ``normalized_bbox`` (0..1 relative to page dimensions), ``page_width`` and
    ``page_height`` so the frontend can overlay an exact highlight on the page.
    """
    doc = fitz.open(path)
    display_name = filename or Path(path).name
    stem = Path(display_name).stem
    chunks: list[dict[str, Any]] = []
    chunk_index = 0

    try:
        for page_number, page in enumerate(doc, start=1):
            page_width = float(page.rect.width)
            page_height = float(page.rect.height)
            blocks = _page_paragraph_blocks(page)
            if not blocks:
                continue

            page_char_offset = 0
            for para_idx, block in enumerate(blocks):
                para_text = block["text"]
                if not para_text.strip():
                    continue

                # Map each line to its character span inside the paragraph so
                # long paragraphs split into chunks get a tight bounding box.
                line_spans: list[tuple[int, int, fitz.Rect]] = []
                cursor = 0
                for line in block["lines"]:
                    line_start = cursor
                    line_end = line_start + len(line["text"])
                    line_spans.append((line_start, line_end, line["bbox"]))
                    cursor = line_end + 1  # newline separator

                step = max(1, chunk_size - overlap)
                local_pos = 0
                while local_pos < len(para_text):
                    raw_slice = para_text[local_pos : local_pos + chunk_size]
                    piece = raw_slice.strip()
                    if piece:
                        leading = len(raw_slice) - len(raw_slice.lstrip())
                        piece_start = local_pos + leading
                        piece_end = piece_start + len(piece)
                        abs_start = page_char_offset + piece_start
                        abs_end = abs_start + len(piece)

                        overlapping = [
                            rect
                            for line_start, line_end, rect in line_spans
                            if line_start < piece_end and line_end > piece_start
                        ]
                        if overlapping:
                            union_rect = fitz.Rect(overlapping[0])
                            for rect in overlapping[1:]:
                                union_rect |= rect
                        else:
                            union_rect = fitz.Rect(block["bbox"])
                        bbox = _clamp_bbox(union_rect, page_width, page_height)
                        normalized_bbox = _normalize_bbox(
                            bbox, page_width, page_height
                        )
                        chunks.append(
                            {
                                "source_id": f"pdf-{stem}-p{page_number}-c{chunk_index}",
                                "title": display_name,
                                "url": None,
                                "page": page_number,
                                "page_number": page_number,
                                "paragraph_index": para_idx,
                                "chunk_index": chunk_index,
                                "char_start": abs_start,
                                "char_end": abs_end,
                                "bbox": bbox,
                                "normalized_bbox": normalized_bbox,
                                "page_width": round(page_width, 2),
                                "page_height": round(page_height, 2),
                                "citation": f"[{display_name} · Page {page_number}]",
                                "excerpt": piece[:12000],
                                "source_type": "pdf",
                            }
                        )
                        chunk_index += 1
                    if local_pos + chunk_size >= len(para_text):
                        break
                    local_pos += step

                page_char_offset += len(para_text) + 1
    finally:
        doc.close()

    return chunks


def _use_pgvector() -> bool:
    return bool((settings.database_url or "").strip()) and (settings.llm_provider or "demo").lower() != "demo"


def index_pdf_chunks(
    job_id: str,
    document_id: str,
    chunks: list[dict[str, Any]],
    org_id: str | None = None,
) -> int:
    """Persist PDF chunks, bbox metadata and 384-dim embeddings into pgvector.

    Every statement runs inside a tenant transaction with the PostgreSQL RLS
    GUC ``app.current_org_id`` bound, and each row is tagged with ``org_id`` so
    FORCE ROW LEVEL SECURITY never leaks or rejects cross-tenant vectors.
    """
    if not chunks:
        return 0
    if not _use_pgvector():
        return len(chunks)

    from pgvector.psycopg import register_vector

    from app.db.session import ensure_org_schema, tenant_session
    from app.db.store import normalize_org_id

    org = normalize_org_id(org_id)
    embeddings = embed_texts([c["excerpt"] for c in chunks])

    # Step 1: ensure the chunks table + columns exist (autocommitted before
    # RLS policies are applied to a freshly created table).
    with tenant_session(org) as conn:
        if conn is None:
            return len(chunks)
        register_vector(conn)
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            cur.execute(
                f"""
                CREATE TABLE IF NOT EXISTS document_chunks (
                    id bigserial PRIMARY KEY,
                    org_id TEXT NOT NULL DEFAULT 'org_dev_default',
                    job_id text NOT NULL,
                    document_id text NOT NULL,
                    source_id text NOT NULL,
                    filename text NOT NULL,
                    page_number integer NOT NULL,
                    paragraph_index integer NOT NULL,
                    chunk_index integer NOT NULL,
                    char_start integer NOT NULL,
                    char_end integer NOT NULL,
                    bbox jsonb,
                    normalized_bbox jsonb,
                    page_width double precision,
                    page_height double precision,
                    content text NOT NULL,
                    embedding vector({EMBEDDING_DIM}) NOT NULL
                );
                """
            )
            # Upgrade existing deployments that predate bbox/org metadata.
            cur.execute(
                "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS org_id TEXT NOT NULL DEFAULT 'org_dev_default';"
            )
            cur.execute(
                "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS bbox jsonb;"
            )
            cur.execute(
                "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS normalized_bbox jsonb;"
            )
            cur.execute(
                "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS page_width double precision;"
            )
            cur.execute(
                "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS page_height double precision;"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_document_chunks_job_id ON document_chunks (job_id);"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_document_chunks_org_id ON document_chunks (org_id);"
            )

    # Step 2: idempotently apply tenant RLS policies now that the table exists.
    try:
        ensure_org_schema(force=True)
    except Exception:
        pass

    # Step 3: insert rows inside an RLS-scoped transaction tagged with org_id.
    with tenant_session(org) as conn:
        if conn is None:
            return len(chunks)
        register_vector(conn)
        with conn.cursor() as cur:
            for chunk, vec in zip(chunks, embeddings):
                cur.execute(
                    """
                    INSERT INTO document_chunks (
                        org_id, job_id, document_id, source_id, filename, page_number,
                        paragraph_index, chunk_index, char_start, char_end,
                        bbox, normalized_bbox, page_width, page_height,
                        content, embedding
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s::jsonb, %s::jsonb, %s, %s, %s, %s
                    )
                    """,
                    (
                        org,
                        job_id,
                        document_id,
                        chunk["source_id"],
                        chunk["title"],
                        chunk["page_number"],
                        chunk["paragraph_index"],
                        chunk["chunk_index"],
                        chunk["char_start"],
                        chunk["char_end"],
                        json.dumps(chunk.get("bbox")) if chunk.get("bbox") else None,
                        json.dumps(chunk.get("normalized_bbox"))
                        if chunk.get("normalized_bbox")
                        else None,
                        chunk.get("page_width"),
                        chunk.get("page_height"),
                        chunk["excerpt"],
                        vec,
                    ),
                )
    return len(chunks)


def search_pdf_chunks(
    job_id: str | None,
    document_ids: list[str],
    query: str,
    chunks_by_doc: dict[str, list[dict[str, Any]]] | None = None,
    top_k: int = 5,
    org_id: str | None = None,
) -> list[dict[str, Any]]:
    """Run hybrid pgvector cosine + lexical retrieval with offline in-memory fallback."""
    # A job has no indexed PDF chunks unless it has attached documents. Skip
    # the pgvector connection and embedding-model load entirely in that case.
    if not document_ids:
        return []
    if _use_pgvector() and job_id:
        try:
            from pgvector.psycopg import register_vector

            from app.db.session import tenant_session
            from app.db.store import normalize_org_id

            org = normalize_org_id(org_id)
            query_vec = embed_texts([query])[0]
            terms = [t for t in re.findall(r"\w+", query.lower()) if len(t) > 2]
            like_pattern = f"%{terms[0]}%" if terms else "%"

            with tenant_session(org) as conn:
                if conn is None:
                    raise RuntimeError("Database session unavailable")
                register_vector(conn)
                with conn.cursor() as cur:
                    # Ensure bbox/org metadata columns exist on databases created
                    # before Phase 6 (search can run before any new chunk is indexed).
                    cur.execute(
                        "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS org_id TEXT NOT NULL DEFAULT 'org_dev_default';"
                    )
                    cur.execute(
                        "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS bbox jsonb;"
                    )
                    cur.execute(
                        "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS normalized_bbox jsonb;"
                    )
                    cur.execute(
                        "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS page_width double precision;"
                    )
                    cur.execute(
                        "ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS page_height double precision;"
                    )
                    cur.execute(
                        """
                        SELECT source_id, filename, page_number, paragraph_index,
                               chunk_index, char_start, char_end, content,
                               bbox, normalized_bbox, page_width, page_height,
                               (1 - (embedding <=> %s::vector)) +
                               CASE WHEN content ILIKE %s THEN 0.15 ELSE 0.0 END AS score
                        FROM document_chunks
                        WHERE job_id = %s AND org_id = %s
                        ORDER BY score DESC
                        LIMIT %s
                        """,
                        (query_vec, like_pattern, job_id, org, top_k),
                    )
                    rows = cur.fetchall()
            return [
                {
                    "source_id": row[0],
                    "title": row[1],
                    "url": None,
                    "page": row[2],
                    "page_number": row[2],
                    "paragraph_index": row[3],
                    "chunk_index": row[4],
                    "char_start": row[5],
                    "char_end": row[6],
                    "citation": f"[{row[1]} · Page {row[2]}]",
                    "excerpt": row[7],
                    "bbox": row[8],
                    "normalized_bbox": row[9],
                    "page_width": row[10],
                    "page_height": row[11],
                    "score": float(row[12]),
                    "source_type": "pdf",
                }
                for row in rows
            ]
        except Exception:
            # Degrade to the deterministic in-memory lexical fallback when the
            # tenant-scoped pgvector query cannot run.
            pass

    # Offline deterministic hybrid lexical + term-overlap fallback
    pool: list[dict[str, Any]] = []
    if chunks_by_doc is not None:
        for doc_id in document_ids:
            pool.extend(chunks_by_doc.get(doc_id, []))
    if not pool:
        return []

    query_tokens = set(re.findall(r"\w+", query.lower()))
    scored: list[tuple[float, int, dict[str, Any]]] = []
    for idx, chunk in enumerate(pool):
        text_lower = chunk.get("excerpt", "").lower()
        chunk_tokens = set(re.findall(r"\w+", text_lower))
        overlap_score = (
            len(query_tokens & chunk_tokens) / max(1, len(query_tokens))
            if query_tokens
            else 0.0
        )
        exact_bonus = 0.25 if query.strip() and query.lower() in text_lower else 0.0
        scored.append((overlap_score + exact_bonus, -idx, chunk))

    scored.sort(reverse=True)
    return [item[2] for item in scored[:top_k]]
