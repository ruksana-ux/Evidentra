import hashlib
import json
from typing import Any


def compute_verification_hash(
    job_id: str,
    thread_id: str,
    claims: list[dict[str, Any]],
    citations: list[str],
) -> str:
    """Compute a deterministic SHA-256 provenance hash over job, thread, claims, verdicts, and citations."""
    canonical_claims = sorted(
        [
            {
                "text": str(c.get("text", "")),
                "status": str(c.get("status", "UNVERIFIED")),
                "confidence": round(float(c.get("confidence", 0.0)), 4),
                "evidence_ids": sorted(str(eid) for eid in c.get("evidence_ids", [])),
                "citations": sorted(str(cit) for cit in c.get("citations", [])),
                "rationale": str(c.get("rationale") or c.get("explanation") or ""),
            }
            for c in claims
        ],
        key=lambda item: (item["text"], item["status"]),
    )
    payload = {
        "job_id": str(job_id),
        "thread_id": str(thread_id),
        "claims": canonical_claims,
        "citations": sorted(set(str(c) for c in citations)),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
