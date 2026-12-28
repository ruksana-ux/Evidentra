from pathlib import Path
import re
from typing import Any

import fitz

from app.core.config import settings

EMBEDDING_DIM = 384
_EMBEDDER = None


def _get_embedder():
    global _EMBEDDER
    if _EMBEDDER is None:
        from sentence_transformers import SentenceTransformer

        _EMBEDDER = SentenceTransformer("all-MiniLM-L6-v2")
    return _EMBEDDER


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Compute 384-dimensional embeddings using all-MiniLM-L6-v2."""
    if not texts:
        return []
    model = _get_embedder()
    vectors = model.encode(texts, normalize_embeddings=True)
    return [vec.tolist() for vec in vectors]


def extract_pdf(
    path: str,
    chunk_size: int = 800,
    overlap: int = 100,
    filename: str | None = None,
) -> list[dict[str, Any]]:
    """Extract PDF chunks with 1-indexed page_number, paragraph_index, and char offsets."""
    doc = fitz.open(path)
    display_name = filename or Path(path).name
    stem = Path(display_name).stem
    chunks: list[dict[str, Any]] = []
    chunk_index = 0

    try:
        for page_number, page in enumerate(doc, start=1):
            raw_text = page.get_text("text")
            if not raw_text or not raw_text.strip():
                continue

            # Split into non-empty paragraphs while preserving exact page character offsets.
            for para_idx, match in enumerate(re.finditer(r"(?:[^\n]+\n?)+", raw_text)):
                para_text = match.group(0).strip()
                if not para_text:
                    continue
                para_start = match.start()
                step = max(1, chunk_size - overlap)
                local_pos = 0
                while local_pos < len(para_text):
                    piece = para_text[local_pos : local_pos + chunk_size].strip()
                    if piece:
                        abs_start = para_start + local_pos
                        abs_end = abs_start + len(piece)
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
                                "citation": f"[{display_name} · Page {page_number}]",
                                "excerpt": piece[:12000],
                                "source_type": "pdf",
                            }
                        )
                        chunk_index += 1
                    if local_pos + chunk_size >= len(para_text):
                        break
                    local_pos += step
    finally:
        doc.close()

    return chunks


def _use_pgvector() -> bool:
    return bool((settings.database_url or "").strip()) and (settings.llm_provider or "demo").lower() != "demo"


def index_pdf_chunks(job_id: str, document_id: str, chunks: list[dict[str, Any]]) -> int:
    """Persist PDF chunks and 384-dim embeddings into pgvector when configured."""
    if not chunks:
        return 0
    if not _use_pgvector():
        return len(chunks)

    import psycopg
    from pgvector.psycopg import register_vector

    embeddings = embed_texts([c["excerpt"] for c in chunks])
    with psycopg.connect(settings.database_url) as conn:
        register_vector(conn)
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            cur.execute(
                f"""
                CREATE TABLE IF NOT EXISTS document_chunks (
                    id bigserial PRIMARY KEY,
                    job_id text NOT NULL,
                    document_id text NOT NULL,
                    source_id text NOT NULL,
                    filename text NOT NULL,
                    page_number integer NOT NULL,
                    paragraph_index integer NOT NULL,
                    chunk_index integer NOT NULL,
                    char_start integer NOT NULL,
                    char_end integer NOT NULL,
                    content text NOT NULL,
                    embedding vector({EMBEDDING_DIM}) NOT NULL
                );
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_document_chunks_job_id ON document_chunks (job_id);"
            )
            for chunk, vec in zip(chunks, embeddings):
                cur.execute(
                    """
                    INSERT INTO document_chunks (
                        job_id, document_id, source_id, filename, page_number,
                        paragraph_index, chunk_index, char_start, char_end, content, embedding
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        job_id,
                        document_id,
                        chunk["source_id"],
                        chunk["title"],
                        chunk["page_number"],
                        chunk["paragraph_index"],
                        chunk["chunk_index"],
                        chunk["char_start"],
                        chunk["char_end"],
                        chunk["excerpt"],
                        vec,
                    ),
                )
        conn.commit()
    return len(chunks)


def search_pdf_chunks(
    job_id: str | None,
    document_ids: list[str],
    query: str,
    chunks_by_doc: dict[str, list[dict[str, Any]]] | None = None,
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """Run hybrid pgvector cosine + lexical retrieval with offline in-memory fallback."""
    if _use_pgvector() and job_id:
        import psycopg
        from pgvector.psycopg import register_vector

        query_vec = embed_texts([query])[0]
        terms = [t for t in re.findall(r"\w+", query.lower()) if len(t) > 2]
        like_pattern = f"%{terms[0]}%" if terms else "%"

        with psycopg.connect(settings.database_url) as conn:
            register_vector(conn)
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT source_id, filename, page_number, paragraph_index,
                           chunk_index, char_start, char_end, content,
                           (1 - (embedding <=> %s::vector)) +
                           CASE WHEN content ILIKE %s THEN 0.15 ELSE 0.0 END AS score
                    FROM document_chunks
                    WHERE job_id = %s
                    ORDER BY score DESC
                    LIMIT %s
                    """,
                    (query_vec, like_pattern, job_id, top_k),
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
                "score": float(row[8]),
                "source_type": "pdf",
            }
            for row in rows
        ]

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
