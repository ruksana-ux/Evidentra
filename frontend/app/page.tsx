"use client";
import { useEffect, useState } from "react";
import {
  API,
  approveResearch,
  createResearch,
  getExportUrl,
  getPageProof,
  getResearch,
  uploadDocument,
  type PageProof,
} from "@/lib/api";

type Ev = { type?: string; node?: string; status?: string; message?: string; report?: string };
type MathDiscrepancy = {
  type?: string;
  code?: string;
  metric?: string;
  detail?: string;
  breakdown?: string;
};
type ClaimItem = {
  text: string;
  status: "SUPPORTED" | "CONFLICTING" | "UNVERIFIED";
  confidence?: number;
  rationale?: string;
  explanation?: string;
  citations?: string[];
  evidence_ids?: string[];
  detail?: string | null;
  math_verification?: {
    checked?: boolean;
    status?: string;
    breakdown?: string[];
    discrepancies?: MathDiscrepancy[];
  } | null;
  math_breakdown?: string[];
  math_discrepancies?: MathDiscrepancy[];
};
type SourceItem = {
  source_id: string;
  title?: string;
  url?: string | null;
  page?: number | null;
  page_number?: number | null;
  citation?: string;
  excerpt?: string;
  source_type?: string;
  bbox?: number[];
  normalized_bbox?: number[];
  page_width?: number;
  page_height?: number;
};
type ProofTarget = {
  claim: ClaimItem;
  filename: string;
  pageNumber: number;
  sourceId?: string;
  citation: string;
};
type UploadedDoc = { id: string; filename: string; chunks: number };

function verdictClass(status: string) {
  if (status === "SUPPORTED") return "pill verdict-supported";
  if (status === "CONFLICTING") return "pill verdict-conflicting";
  return "pill verdict-unverified";
}

function parsePdfCitation(citation: string): { filename: string; pageNumber: number } | null {
  const match = citation.trim().match(/^\[(.+?)\s*·\s*Page\s+(\d+)\]$/i);
  if (!match) return null;
  const pageNumber = Number(match[2]);
  if (!match[1] || !Number.isFinite(pageNumber) || pageNumber < 1) return null;
  return { filename: match[1].trim(), pageNumber };
}

function mathStatusLabel(claim: ClaimItem) {
  const status = claim.math_verification?.status || claim.detail || "";
  if (status === "MATH_DISCREPANCY") return "MATH DISCREPANCY";
  if (status === "OK" || status === "MATH_VERIFIED") return "MATH RECONCILED";
  if (status === "NO_NUMERIC_CLAIMS") return "";
  return status ? status.replace(/_/g, " ") : "";
}

export default function Home() {
  const [question, setQuestion] = useState(
    "Analyse the eligibility, financial requirements, deadlines and risks in this tender. Identify what needs independent verification."
  );
  const [scope, setScope] = useState("India");
  const [jobId, setJobId] = useState("");
  const [status, setStatus] = useState("idle");
  const [events, setEvents] = useState<Ev[]>([]);
  const [plan, setPlan] = useState<string[]>([]);
  const [report, setReport] = useState("");
  const [claims, setClaims] = useState<ClaimItem[]>([]);
  const [sources, setSources] = useState<SourceItem[]>([]);
  const [verificationHash, setVerificationHash] = useState("");
  const [copiedHash, setCopiedHash] = useState(false);
  const [expandedSources, setExpandedSources] = useState<Record<string, boolean>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [documents, setDocuments] = useState<UploadedDoc[]>([]);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const [proofTarget, setProofTarget] = useState<ProofTarget | null>(null);
  const [proof, setProof] = useState<PageProof | null>(null);
  const [proofLoading, setProofLoading] = useState(false);
  const [proofError, setProofError] = useState("");

  async function start() {
    setBusy(true);
    setError("");
    setEvents([]);
    setReport("");
    setPlan([]);
    setClaims([]);
    setSources([]);
    setVerificationHash("");
    setProofTarget(null);
    setProof(null);
    try {
      const data = await createResearch(
        question,
        scope,
        documents.map((doc) => doc.id)
      );
      setJobId(data.research_id);
      setStatus(data.status);
    } catch (e) {
      setError(String(e));
      setBusy(false);
    }
  }

  async function handleUpload(file?: File) {
    if (!file) return;
    setUploading(true);
    setUploadError("");
    try {
      const data = await uploadDocument(file);
      setDocuments((old) => [
        ...old,
        {
          id: data.document_id,
          filename: data.filename,
          chunks: data.chunks_extracted ?? data.pages_extracted ?? 0,
        },
      ]);
    } catch (e) {
      setUploadError(String(e));
    } finally {
      setUploading(false);
    }
  }

  function openProof(claim: ClaimItem, citation: string) {
    const parsed = parsePdfCitation(citation);
    if (!parsed) return;
    const pageSources = sources.filter(
      (src) =>
        (src.source_type === "pdf" || src.citation === citation) &&
        (src.title === parsed.filename || src.citation === citation) &&
        (src.page_number || src.page) === parsed.pageNumber
    );
    const claimTokens = new Set(
      (claim.text.toLowerCase().match(/[a-z0-9]+/g) || []).filter((token) => token.length > 2)
    );
    const evidenceIds = new Set(claim.evidence_ids || []);
    let matchingSource: SourceItem | undefined;
    let bestScore = -1;
    for (const src of pageSources) {
      const excerptTokens = new Set(
        (src.excerpt || "").toLowerCase().match(/[a-z0-9]+/g) || []
      );
      let overlap = 0;
      claimTokens.forEach((token) => {
        if (excerptTokens.has(token)) overlap += 1;
      });
      const score = overlap * 2 + (evidenceIds.has(src.source_id) ? 100 : 0);
      if (score > bestScore) {
        bestScore = score;
        matchingSource = src;
      }
    }
    setProofTarget({
      claim,
      filename: parsed.filename,
      pageNumber: parsed.pageNumber,
      sourceId: matchingSource?.source_id,
      citation,
    });
  }

  function closeProof() {
    setProofTarget(null);
    setProof(null);
    setProofError("");
    setProofLoading(false);
  }

  useEffect(() => {
    if (!proofTarget || !jobId) return;
    let alive = true;
    setProof(null);
    setProofError("");
    setProofLoading(true);
    getPageProof(jobId, proofTarget.filename, proofTarget.pageNumber, proofTarget.sourceId)
      .then((data) => {
        if (alive) setProof(data);
      })
      .catch((e) => {
        if (alive) setProofError(String(e));
      })
      .finally(() => {
        if (alive) setProofLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [proofTarget, jobId]);

  useEffect(() => {
    if (!proofTarget) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") closeProof();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [proofTarget]);

  useEffect(() => {
    if (!jobId) return;
    let alive = true;
    const source = new EventSource(`${API}/api/research/${jobId}/events`);
    source.onmessage = (msg) => {
      if (!alive) return;
      try {
        const ev = JSON.parse(msg.data) as Ev;
        setEvents((old) => [...old, ev]);
        if (ev.status) setStatus(ev.status);
        if (ev.report) setReport(ev.report);
        if (ev.status === "awaiting_approval") {
          getResearch(jobId).then((d) => {
            if (alive) setPlan(d.plan || []);
          });
        }
        if (ev.status === "completed" || ev.status === "failed" || ev.status === "cancelled") {
          getResearch(jobId).then((d) => {
            if (alive) {
              setReport(d.report || "");
              setClaims(d.claims || []);
              setSources(d.sources || []);
              setVerificationHash(d.verification_hash || "");
              setStatus(d.status);
              setBusy(false);
            }
          });
          source.close();
        }
      } catch {}
    };
    source.onerror = () => {
      if (alive) {
        getResearch(jobId)
          .then((d) => {
            if (alive) {
              setStatus(d.status);
              setReport(d.report || "");
              setClaims(d.claims || []);
              setSources(d.sources || []);
              setVerificationHash(d.verification_hash || "");
              if (["completed", "failed", "cancelled"].includes(d.status)) {
                source.close();
                setBusy(false);
              }
            }
          })
          .catch(() => {});
      }
    };
    return () => {
      alive = false;
      source.close();
    };
  }, [jobId]);

  async function approve() {
    try {
      setBusy(true);
      await approveResearch(jobId, plan);
      setStatus("running");
    } catch (e) {
      setError(String(e));
      setBusy(false);
    }
  }

  async function copyHash() {
    if (!verificationHash) return;
    await navigator.clipboard.writeText(verificationHash);
    setCopiedHash(true);
    setTimeout(() => setCopiedHash(false), 2000);
  }

  return (
    <main className="shell">
      <div className="row">
        <span className="pill">AUTONOMOUS RESEARCH</span>
        <span className="pill">EVIDENCE-FIRST AI</span>
      </div>
      <h1 style={{ fontSize: 42, marginBottom: 4 }}>Evidentra</h1>
      <p className="muted">Investigate complex questions. Inspect evidence. Keep humans in control.</p>

      <div className="grid">
        <section className="panel">
          <h2>Start a research investigation</h2>
          <label>Research question</label>
          <textarea className="input" rows={6} value={question} onChange={(e) => setQuestion(e.target.value)} />
          <label>Geographic / policy scope</label>
          <input className="input" value={scope} onChange={(e) => setScope(e.target.value)} />
          <label>Supporting PDFs (optional)</label>
          <input
            className="input file-input"
            type="file"
            accept="application/pdf"
            disabled={uploading || busy}
            onChange={(e) => handleUpload(e.target.files?.[0])}
          />
          {uploading && <p className="muted">Extracting text and bounding boxes…</p>}
          {uploadError && <p style={{ color: "#ff9d9d" }}>{uploadError}</p>}
          {documents.length > 0 && (
            <div className="row" style={{ marginBottom: 10 }}>
              {documents.map((doc) => (
                <span className="pill" key={doc.id}>
                  PDF: {doc.filename} · {doc.chunks} chunk{doc.chunks === 1 ? "" : "s"}
                </span>
              ))}
            </div>
          )}
          <button className="btn" disabled={busy || question.trim().length < 12} onClick={start}>
            {busy ? "Research running…" : "Start autonomous research"}
          </button>
          {error && <p style={{ color: "#ff9d9d" }}>{error}</p>}
          {jobId && <p className="muted">Job: {jobId}</p>}
        </section>

        <section className="panel">
          <h2>Agent execution</h2>
          <div className="row">
            <span className="pill">Status: {status}</span>
          </div>
          {events.length === 0 ? (
            <p className="muted">Agent events will appear here.</p>
          ) : (
            events.map((e, i) => (
              <div className="event" key={i}>
                <b>{e.node || e.type || "event"}</b>
                <div className="muted">{e.message || e.status}</div>
              </div>
            ))
          )}
        </section>
      </div>

      {status === "awaiting_approval" && (
        <section className="panel">
          <h2>Human approval required</h2>
          <p className="muted">Review or edit the agent&apos;s research questions before allowing it to continue.</p>
          {plan.map((p, i) => (
            <textarea
              className="input"
              rows={2}
              key={i}
              value={p}
              onChange={(e) => setPlan((old) => old.map((v, j) => (j === i ? e.target.value : v)))}
            />
          ))}
          <div className="row">
            <button
              className="btn-secondary"
              onClick={() =>
                setPlan((old) => [...old, "Check the latest official primary-source publication and its effective date."])
              }
            >
              Add research question
            </button>
            <button className="btn" onClick={approve}>
              Approve and continue
            </button>
          </div>
        </section>
      )}

      {status === "completed" && jobId && (
        <section className="panel">
          <div className="between">
            <h2>Evidence verification matrix</h2>
            <div className="row">
              <a className="btn-secondary" href={getExportUrl(jobId, "md")} download>
                Export Markdown
              </a>
              <a className="btn-secondary" href={getExportUrl(jobId, "pdf")} download>
                Export PDF
              </a>
              <a className="btn-secondary" href={getExportUrl(jobId, "json")} download>
                Export JSON
              </a>
            </div>
          </div>

          {verificationHash && (
            <div className="row" style={{ marginTop: 10, marginBottom: 14 }}>
              <span className="pill">SHA-256 Provenance</span>
              <span className="hash-box">{verificationHash}</span>
              <button className="btn-secondary" onClick={copyHash}>
                {copiedHash ? "Copied" : "Copy Hash"}
              </button>
            </div>
          )}

          {claims.map((claim, idx) => (
            <div className="claim-card" key={idx}>
              <div className="between">
                <span className={verdictClass(claim.status)}>{claim.status}</span>
                {typeof claim.confidence === "number" && (
                  <span className="pill">Confidence: {(claim.confidence * 100).toFixed(0)}%</span>
                )}
              </div>
              <p style={{ marginBottom: 6 }}>{claim.text}</p>
              <div className="muted" style={{ fontSize: 13 }}>
                {claim.rationale || claim.explanation}
              </div>
              {(() => {
                const label = mathStatusLabel(claim);
                if (!label) return null;
                const discrepancy = (claim.math_discrepancies?.length ?? 0) > 0 || label === "MATH DISCREPANCY";
                return (
                  <div className={`claim-math-summary ${discrepancy ? "claim-math-alert" : "claim-math-ok"}`}>
                    <b>{label}</b>
                    {claim.math_breakdown && claim.math_breakdown.length > 0 && <span>{claim.math_breakdown[0]}</span>}
                  </div>
                );
              })()}
              {claim.citations && claim.citations.length > 0 && (
                <div className="row" style={{ marginTop: 8 }}>
                  {claim.citations.map((cit, cIdx) => {
                    const isPdfCitation = !!parsePdfCitation(cit);
                    return isPdfCitation ? (
                      <button
                        type="button"
                        className="pill citation-badge citation-badge-pdf"
                        key={cIdx}
                        onClick={() => openProof(claim, cit)}
                        title="Open Visual Document Proof"
                      >
                        {cit}
                        <span className="citation-proof-hint">Visual proof</span>
                      </button>
                    ) : (
                      <span className="pill" key={cIdx}>
                        {cit}
                      </span>
                    );
                  })}
                </div>
              )}
            </div>
          ))}

          {sources.length > 0 && (
            <div style={{ marginTop: 16 }}>
              <h3>Retrieved sources</h3>
              {sources.map((src) => {
                const open = !!expandedSources[src.source_id];
                const badge =
                  src.citation ||
                  (src.page_number || src.page
                    ? `[${src.title || "PDF"} · Page ${src.page_number || src.page}]`
                    : src.url || src.title || src.source_id);
                return (
                  <div className="source-card" key={src.source_id}>
                    <div className="between">
                      <div className="row">
                        <b>{src.source_id}</b>
                        <span className="pill">{badge}</span>
                      </div>
                      <button
                        className="btn-secondary"
                        onClick={() =>
                          setExpandedSources((prev) => ({ ...prev, [src.source_id]: !prev[src.source_id] }))
                        }
                      >
                        {open ? "Hide snippet" : "Inspect snippet"}
                      </button>
                    </div>
                    {open && (
                      <p className="muted" style={{ marginTop: 8, marginBottom: 0 }}>
                        {src.excerpt || "No excerpt available."}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </section>
      )}

      {report && (
        <section className="panel">
          <h2>Research report</h2>
          <article className="report">{report}</article>
        </section>
      )}

      <p className="muted" style={{ fontSize: 12 }}>
        Research output is a decision-support draft. Verify primary sources and obtain qualified professional review for
        legal, financial or procurement decisions.
      </p>

      {proofTarget && (
        <div className="proof-backdrop" onClick={closeProof}>
          <aside
            className="proof-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="Visual Document Proof"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="proof-header">
              <div>
                <span className="pill proof-kicker">VISUAL DOCUMENT PROOF</span>
                <h2>{proofTarget.filename}</h2>
                <p className="muted" style={{ margin: "4px 0 0" }}>
                  Page {proofTarget.pageNumber}
                  {proof ? ` · ${proof.page_width} × ${proof.page_height} pt` : ""}
                </p>
              </div>
              <button type="button" className="btn-secondary" onClick={closeProof}>
                Close
              </button>
            </div>

            {(() => {
              const label = mathStatusLabel(proofTarget.claim);
              return (
                <div className="row proof-status-row">
                  <span className={verdictClass(proofTarget.claim.status)}>{proofTarget.claim.status}</span>
                  {label && (
                    <span className={`pill math-pill ${label === "MATH DISCREPANCY" ? "math-pill-alert" : "math-pill-ok"}`}>
                      {label}
                    </span>
                  )}
                </div>
              );
            })()}

            <p className="proof-claim-text">{proofTarget.claim.text}</p>

            {proofLoading && <p className="muted">Rendering exact PDF page and bounding boxes…</p>}
            {proofError && <p className="error-text">Unable to render page: {proofError}</p>}

            {proof && (() => {
              const primaryChunk =
                proof.chunks.find((chunk) => chunk.source_id === proof.source_id) || proof.chunks[0];
              const breakdown = Array.from(
                new Set([
                  ...(proofTarget.claim.math_breakdown || []),
                  ...(proofTarget.claim.math_verification?.breakdown || []),
                ])
              );
              const discrepancies =
                proofTarget.claim.math_discrepancies ||
                proofTarget.claim.math_verification?.discrepancies ||
                [];
              return (
                <>
                  <div
                    className="proof-page"
                    style={{ aspectRatio: `${proof.page_width} / ${proof.page_height}` }}
                  >
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      className="proof-page-image"
                      src={proof.image}
                      alt={`${proof.filename} page ${proof.page_number}`}
                    />
                    {proof.highlights.map((highlight, idx) => {
                      const nb = highlight.normalized_bbox;
                      const box = nb
                        ? {
                            left: `${nb[0] * 100}%`,
                            top: `${nb[1] * 100}%`,
                            width: `${(nb[2] - nb[0]) * 100}%`,
                            height: `${(nb[3] - nb[1]) * 100}%`,
                          }
                        : {
                            left: `${(highlight.bbox[0] / proof.page_width) * 100}%`,
                            top: `${(highlight.bbox[1] / proof.page_height) * 100}%`,
                            width: `${((highlight.bbox[2] - highlight.bbox[0]) / proof.page_width) * 100}%`,
                            height: `${((highlight.bbox[3] - highlight.bbox[1]) / proof.page_height) * 100}%`,
                          };
                      return (
                        <div
                          key={highlight.source_id || idx}
                          className={`proof-highlight ${highlight.is_primary ? "proof-highlight-primary" : ""}`}
                          style={box}
                          title={highlight.excerpt || "Matched source paragraph"}
                        />
                      );
                    })}
                  </div>

                  {primaryChunk && (
                    <div className="proof-excerpt">
                      <b>Matched paragraph</b>
                      <span className="pill proof-bbox-pill">
                        bbox [{primaryChunk.bbox?.map((v) => v.toFixed(1)).join(", ") || "n/a"}]
                      </span>
                      <p>{primaryChunk.excerpt}</p>
                    </div>
                  )}

                  <div className="proof-math">
                    <div className="between">
                      <h3>Deterministic math reconciliation</h3>
                      <span className="pill">AST-safe · Decimal</span>
                    </div>
                    {breakdown.length === 0 ? (
                      <p className="muted" style={{ margin: "8px 0 0" }}>
                        No numerical figures required arithmetic reconciliation for this claim.
                      </p>
                    ) : (
                      <ul className="proof-math-list">
                        {breakdown.map((line, idx) => (
                          <li key={idx}>{line}</li>
                        ))}
                      </ul>
                    )}
                    {discrepancies.length > 0 && (
                      <div className="proof-discrepancies">
                        {discrepancies.map((item, idx) => (
                          <div className="proof-discrepancy" key={idx}>
                            <b>{item.code || item.type || "MATH_DISCREPANCY"}</b>
                            <span>{item.detail || item.breakdown || item.metric}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </>
              );
            })()}
          </aside>
        </div>
      )}
    </main>
  );
}
