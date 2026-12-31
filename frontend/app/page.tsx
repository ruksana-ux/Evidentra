"use client";
import { useEffect, useRef, useState, type DragEvent } from "react";
import {
  API,
  approveResearch,
  cancelResearch,
  createResearch,
  deleteJob,
  getAuditLogs,
  getAuthMe,
  getExportUrl,
  getOrgSettings,
  getPageProof,
  getResearch,
  shareResearch,
  translateJob,
  updateOrgSettings,
  uploadDocument,
  type AuditLogEntry,
  type AuthMe,
  type OrgSettings,
  type PageProof,
} from "@/lib/api";
import { LANGUAGES, languageLabel, languageOptionLabel } from "@/lib/languages";

type Ev = { type?: string; node?: string; status?: string; message?: string; report?: string };
type MathDiscrepancy = {
  type?: string;
  code?: string;
  metric?: string;
  detail?: string;
  breakdown?: string;
  severity?: string;
  high_severity?: boolean;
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
  source_count?: number | null;
  min_sources_required?: number | null;
  severity?: string | null;
  math_severity?: string | null;
  high_severity?: boolean | null;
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
type StageState = "pending" | "active" | "completed" | "failed";
type WorkflowStage = {
  key: string;
  label: string;
  detail: string;
  state: StageState;
};

const WORKSPACE_ORG =
  process.env.NEXT_PUBLIC_CLERK_ORG_ID ||
  process.env.NEXT_PUBLIC_DEFAULT_ORG_ID ||
  "org_dev_default";

const MONTHLY_QUOTA_LIMIT = (() => {
  const parsed = Number(process.env.NEXT_PUBLIC_MONTHLY_REPORT_QUOTA);
  return Number.isFinite(parsed) && parsed > 0 ? Math.floor(parsed) : 25;
})();

const WORKFLOW_DEFINITION = [
  { key: "planner", label: "Planner", detail: "Decompose question" },
  { key: "approval", label: "Human Approval", detail: "Interrupt gate" },
  { key: "research", label: "Web & PDF Research", detail: "Tavily + PyMuPDF" },
  { key: "verifier", label: "Two-Stage Verifier", detail: "Entailment + math" },
  { key: "critic", label: "Critic Loop", detail: "Max 1 follow-up" },
  { key: "synthesizer", label: "SHA-256 Synthesizer", detail: "Report + provenance" },
];

// Polling safety net: alongside SSE, poll GET /api/jobs/{job_id} every 2s while
// the job is in flight so a missed terminal SSE packet can never leave the UI
// stuck on "06 SHA-256 Synthesizer".
const STATUS_POLL_INTERVAL_MS = 2000;
const IN_FLIGHT_STATUSES = ["planning", "running", "verifying", "synthesizing"];

function quotaStorageKey(date = new Date()) {
  return `evidentra:quota:${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
}

function readCountedJobs(): string[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(quotaStorageKey());
    const parsed = JSON.parse(raw || "[]");
    return Array.isArray(parsed) ? parsed.filter((value): value is string => typeof value === "string") : [];
  } catch {
    return [];
  }
}

function verdictClass(status: string) {
  if (status === "SUPPORTED") return "pill verdict-supported";
  if (status === "CONFLICTING") return "pill verdict-conflicting";
  return "pill verdict-unverified";
}

function statusTone(status: string) {
  if (status === "completed") return "status-tone status-tone-success";
  if (status === "running" || status === "planning" || status === "loading") return "status-tone status-tone-active";
  if (status === "awaiting_approval") return "status-tone status-tone-warn";
  if (status === "failed" || status === "cancelled") return "status-tone status-tone-danger";
  return "status-tone";
}

function statusLabel(status: string) {
  switch (status) {
    case "idle":
      return "Idle";
    case "planning":
      return "Planning";
    case "loading":
      return "Loading shared audit";
    case "awaiting_approval":
      return "Awaiting approval";
    case "running":
      return "Agents running";
    case "verifying":
      return "Verifying claims";
    case "synthesizing":
      return "Synthesizing report";
    case "completed":
      return "Completed";
    case "failed":
      return "Failed";
    case "cancelled":
      return "Cancelled";
    default:
      return status;
  }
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

function deriveWorkflowStages(
  jobId: string,
  status: string,
  events: Ev[],
  simulatedStage: number
): WorkflowStage[] {
  const completed = new Set<number>();
  let active = -1;
  const started = Boolean(jobId) && status !== "idle" && status !== "loading";
  if (started) active = 0;

  for (const ev of events) {
    if (ev.type === "node" && ev.status === "completed") {
      switch (ev.node) {
        case "planner":
          completed.add(0);
          active = 1;
          break;
        case "web_researcher":
        case "pdf_researcher":
          completed.add(2);
          active = 3;
          break;
        case "follow_up_research":
          completed.add(2);
          completed.delete(3);
          completed.delete(4);
          active = 3;
          break;
        case "verifier":
          completed.add(3);
          active = 4;
          break;
        case "critic":
          completed.add(4);
          active = 5;
          break;
        case "synthesizer":
          completed.add(5);
          active = 6;
          break;
        default:
          break;
      }
    } else if (ev.type === "status") {
      if (ev.status === "awaiting_approval") {
        completed.add(0);
        active = 1;
      }
      if (ev.status === "running") {
        completed.add(0);
        completed.add(1);
        active = 2;
      }
      if (ev.status === "completed") {
        for (let i = 0; i < 6; i += 1) completed.add(i);
        active = 6;
      }
    }
  }

  if (status === "awaiting_approval") {
    completed.add(0);
    active = 1;
  } else if (status === "completed") {
    for (let i = 0; i < 6; i += 1) completed.add(i);
    active = 6;
  } else if (status === "failed" || status === "cancelled") {
    active = -1;
  } else if (status === "running" || status === "verifying" || status === "synthesizing") {
    completed.add(0);
    completed.add(1);
    // Backend publishes graph events when the run finishes; simulate the active
    // stage while the run is in flight so the workflow graph feels live.
    const terminalObserved =
      completed.has(5) || events.some((ev) => ev.type === "status" && ev.status === "completed");
    if (!terminalObserved) {
      active = Math.max(2, Math.min(5, simulatedStage));
      for (let i = 0; i < active; i += 1) completed.add(i);
    }
  } else if (status === "planning" && active < 0) {
    active = 0;
  }

  if (active >= 6) {
    for (let i = 0; i < 6; i += 1) completed.add(i);
    active = -1;
  }
  if (active >= 0) completed.delete(active);

  return WORKFLOW_DEFINITION.map((stage, idx) => ({
    ...stage,
    state: completed.has(idx) ? "completed" : active === idx ? "active" : "pending",
  }));
}

function CompassLogo() {
  return (
    <svg viewBox="0 0 40 40" className="brand-svg" aria-hidden="true">
      <circle cx="20" cy="20" r="17.5" fill="none" stroke="currentColor" strokeOpacity="0.28" strokeWidth="1.5" />
      <circle cx="20" cy="20" r="12.5" fill="none" stroke="currentColor" strokeOpacity="0.5" strokeWidth="1" strokeDasharray="2 4" />
      <path d="M26.8 13.2 22.5 22.5 13.2 26.8 17.5 17.5Z" fill="currentColor" />
      <path d="M26.8 13.2 20 20" stroke="#0B1120" strokeWidth="1.5" strokeLinecap="round" />
      <circle cx="20" cy="20" r="2.1" fill="#0B1120" />
    </svg>
  );
}

function UploadIcon() {
  return (
    <svg viewBox="0 0 24 24" className="icon-svg" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 16V4" />
      <path d="m7.5 8.5 4.5-4.5 4.5 4.5" />
      <path d="M4 15.5v2.2A2.3 2.3 0 0 0 6.3 20h11.4a2.3 2.3 0 0 0 2.3-2.3v-2.2" />
    </svg>
  );
}

function DocumentIcon() {
  return (
    <svg viewBox="0 0 24 24" className="icon-svg" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z" />
      <path d="M14 3v5h5" />
      <path d="M8.5 13h7M8.5 17h4.5" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg viewBox="0 0 24 24" className="icon-svg icon-check" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
      <path d="m5 12.5 4.5 4.5L19 7.5" />
    </svg>
  );
}

function DownloadIcon() {
  return (
    <svg viewBox="0 0 24 24" className="icon-svg" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 4v11" />
      <path d="m7.5 10.5 4.5 4.5 4.5-4.5" />
      <path d="M5 19.5h14" />
    </svg>
  );
}

function ShareIcon() {
  return (
    <svg viewBox="0 0 24 24" className="icon-svg" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="18" cy="5.5" r="2.5" />
      <circle cx="6" cy="12" r="2.5" />
      <circle cx="18" cy="18.5" r="2.5" />
      <path d="m8.3 10.8 7.4-4M8.3 13.2l7.4 4" />
    </svg>
  );
}

function ArrowIcon() {
  return (
    <svg viewBox="0 0 24 24" className="icon-svg" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
      <path d="M5 12h14" />
      <path d="m13 6 6 6-6 6" />
    </svg>
  );
}

function StopIcon() {
  return (
    <svg viewBox="0 0 24 24" className="icon-svg" aria-hidden="true" fill="currentColor">
      <rect x="6.5" y="6.5" width="11" height="11" rx="2" />
    </svg>
  );
}

function TrashIcon() {
  return (
    <svg viewBox="0 0 24 24" className="icon-svg" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 7h16" />
      <path d="M9.5 7V4.8A.8.8 0 0 1 10.3 4h3.4a.8.8 0 0 1 .8.8V7" />
      <path d="M6.5 7 7.4 19a1.5 1.5 0 0 0 1.5 1.4h6.2a1.5 1.5 0 0 0 1.5-1.4L17.5 7" />
      <path d="M10 11v5.5M14 11v5.5" />
    </svg>
  );
}

function TranslateIcon() {
  return (
    <svg viewBox="0 0 24 24" className="icon-svg" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 5.5h9M8.5 4v1.5" />
      <path d="M6 5.5c.7 3.6 2.6 6 5.6 7.6" />
      <path d="M10.8 5.5c-.7 3.8-2.9 6.6-6.3 8.2" />
      <path d="m13 20 3.6-9 3.5 9" />
      <path d="M14.2 17h4.8" />
    </svg>
  );
}

function ShieldIcon() {
  return (
    <svg viewBox="0 0 24 24" className="icon-svg" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 3.2 19 6v5.4c0 4.3-2.7 7.6-7 9.4-4.3-1.8-7-5.1-7-9.4V6l7-2.8Z" />
      <path d="m9.2 12.1 2 2 3.6-3.9" />
    </svg>
  );
}

function roleLabel(role?: string | null) {
  if (!role) return "Unknown role";
  if (role === "org:admin") return "Admin";
  if (role === "org:analyst") return "Analyst";
  if (role === "org:viewer") return "Viewer";
  return role;
}

function formatAuditTimestamp(iso?: string) {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function formatAuditMetadata(metadata?: Record<string, unknown>) {
  if (!metadata || Object.keys(metadata).length === 0) return "";
  const entries = Object.entries(metadata).filter(([, value]) => value !== null && value !== undefined);
  if (entries.length === 0) return "";
  return entries
    .slice(0, 4)
    .map(([key, value]) => {
      const raw = typeof value === "string" ? value : JSON.stringify(value);
      const short = raw.length > 64 ? `${raw.slice(0, 61)}…` : raw;
      return `${key}: ${short}`;
    })
    .join(" · ");
}

export default function Home() {
  const [question, setQuestion] = useState(
    "Analyse the eligibility, financial requirements, deadlines and risks in this tender. Identify what needs independent verification."
  );
  const [scope, setScope] = useState("India");
  const [targetLanguage, setTargetLanguage] = useState("en");
  const [reportLanguage, setReportLanguage] = useState("en");
  const [translateTo, setTranslateTo] = useState("en");
  const [translating, setTranslating] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [toast, setToast] = useState("");
  const [jobId, setJobId] = useState("");
  const [status, setStatus] = useState("idle");
  const [events, setEvents] = useState<Ev[]>([]);
  const [plan, setPlan] = useState<string[]>([]);
  const [report, setReport] = useState("");
  const [claims, setClaims] = useState<ClaimItem[]>([]);
  const [sources, setSources] = useState<SourceItem[]>([]);
  const [verificationHash, setVerificationHash] = useState("");
  const [copiedHash, setCopiedHash] = useState(false);
  const [shareCopied, setShareCopied] = useState(false);
  const [expandedSources, setExpandedSources] = useState<Record<string, boolean>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [documents, setDocuments] = useState<UploadedDoc[]>([]);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const [dragActive, setDragActive] = useState(false);
  const [proofTarget, setProofTarget] = useState<ProofTarget | null>(null);
  const [proof, setProof] = useState<PageProof | null>(null);
  const [proofLoading, setProofLoading] = useState(false);
  const [proofError, setProofError] = useState("");
  const [quotaUsed, setQuotaUsed] = useState(0);
  const [simulatedStage, setSimulatedStage] = useState(2);
  const [cancelling, setCancelling] = useState(false);
  // Phase 6: Workspace Governance & Policies drawer state.
  const [govOpen, setGovOpen] = useState(false);
  const [authMe, setAuthMe] = useState<AuthMe | null>(null);
  const [orgSettings, setOrgSettings] = useState<OrgSettings | null>(null);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [govLoading, setGovLoading] = useState(false);
  const [govSaving, setGovSaving] = useState(false);
  const [govError, setGovError] = useState("");
  const [govNotice, setGovNotice] = useState("");
  const [planTier, setPlanTier] = useState("free");
  const [thresholdInr, setThresholdInr] = useState("1000000");
  const [minSources, setMinSources] = useState("1");
  const [requireAdminApproval, setRequireAdminApproval] = useState(false);
  const [zeroRetention, setZeroRetention] = useState(false);
  const [brandName, setBrandName] = useState("");
  const [brandColor, setBrandColor] = useState("#6366F1");
  const [logoUrl, setLogoUrl] = useState("");
  const [auditActionFilter, setAuditActionFilter] = useState("all");
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const toastTimerRef = useRef<number | null>(null);
  const countedJobsRef = useRef<Set<string>>(new Set());
  const viewOnlyJobRef = useRef<string | null>(null);

  const workflowStages = deriveWorkflowStages(jobId, status, events, simulatedStage);
  const quotaPercent = Math.min(100, Math.round((quotaUsed / MONTHLY_QUOTA_LIMIT) * 100));

  function showToast(message: string) {
    setToast(message);
    if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(""), 2400);
  }

  useEffect(() => {
    return () => {
      if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
    };
  }, []);

  useEffect(() => {
    if (!govOpen) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setGovOpen(false);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [govOpen]);

  function markReportUsed(completedJobId: string) {
    if (!completedJobId || countedJobsRef.current.has(completedJobId)) return;
    if (viewOnlyJobRef.current === completedJobId) return;
    countedJobsRef.current.add(completedJobId);
    const counted = Array.from(countedJobsRef.current);
    try {
      window.localStorage.setItem(quotaStorageKey(), JSON.stringify(counted));
    } catch {
      // Storage may be unavailable in private mode; quota still updates in memory.
    }
    setQuotaUsed(counted.length);
  }

  useEffect(() => {
    const counted = readCountedJobs();
    countedJobsRef.current = new Set(counted);
    setQuotaUsed(counted.length);
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const sharedJob = new URLSearchParams(window.location.search).get("job");
    if (!sharedJob) return;
    // Opening someone else's audit link is a read-only view and should not
    // consume the viewer's monthly report quota.
    if (!countedJobsRef.current.has(sharedJob)) {
      viewOnlyJobRef.current = sharedJob;
    }
    let alive = true;
    setStatus("loading");
    setBusy(true);
    getResearch(sharedJob)
      .then((data) => {
        if (!alive) return;
        setJobId(sharedJob);
        setStatus(data.status || "idle");
        setPlan(data.plan || []);
        setReport(data.report || "");
        setClaims(data.claims || []);
        setSources(data.sources || []);
        setVerificationHash(data.verification_hash || "");
        const hydratedLanguage = data.target_language || "en";
        setReportLanguage(hydratedLanguage);
        setTranslateTo(hydratedLanguage);
        setTargetLanguage(data.target_language || "en");
        if (["completed", "failed", "cancelled"].includes(data.status)) {
          setBusy(false);
        }
      })
      .catch(() => {
        if (alive) {
          setStatus("idle");
          setBusy(false);
        }
      });
    return () => {
      alive = false;
    };
    // Shared audit hydration runs once on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (status !== "running") {
      setSimulatedStage(2);
      return;
    }
    setSimulatedStage(2);
    const timer = window.setInterval(() => {
      setSimulatedStage((prev) => (prev < 5 ? prev + 1 : prev));
    }, 1700);
    return () => window.clearInterval(timer);
  }, [status, jobId]);

  async function start() {
    setBusy(true);
    viewOnlyJobRef.current = null;
    setError("");
    setEvents([]);
    setReport("");
    setPlan([]);
    setClaims([]);
    setSources([]);
    setVerificationHash("");
    setProofTarget(null);
    setProof(null);
    setShareCopied(false);
    setReportLanguage(targetLanguage);
    setTranslateTo(targetLanguage);
    setTranslating(false);
    try {
      const data = await createResearch(
        question,
        scope,
        documents.map((doc) => doc.id),
        targetLanguage
      );
      setJobId(data.research_id);
      setStatus(data.status);
      try {
        const nextUrl = `${window.location.pathname}?job=${encodeURIComponent(data.research_id)}`;
        window.history.replaceState(null, "", nextUrl);
      } catch {
        // History updates are best-effort.
      }
    } catch (e) {
      setError(String(e));
      setBusy(false);
    }
  }

  async function handleFiles(input: FileList | File[]) {
    const files = Array.from(input);
    if (!files.length) return;
    const pdfFiles = files.filter(
      (file) => file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf")
    );
    if (!pdfFiles.length) {
      setUploadError("Only PDF evidence files are supported.");
      return;
    }
    setUploading(true);
    setUploadError("");
    try {
      for (const file of pdfFiles) {
        const data = await uploadDocument(file);
        setDocuments((old) => [
          ...old,
          {
            id: data.document_id,
            filename: data.filename,
            chunks: data.chunks_extracted ?? data.pages_extracted ?? 0,
          },
        ]);
      }
    } catch (e) {
      setUploadError(String(e));
    } finally {
      setUploading(false);
    }
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    if (!busy && !uploading) setDragActive(true);
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragActive(false);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragActive(false);
    if (busy || uploading) return;
    if (event.dataTransfer.files?.length) {
      void handleFiles(event.dataTransfer.files);
    }
  }

  function removeDocument(docId: string) {
    setDocuments((old) => old.filter((doc) => doc.id !== docId));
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
              if (d.status === "completed") {
                const completedLanguage = d.target_language || "en";
                setReportLanguage(completedLanguage);
                setTranslateTo(completedLanguage);
                markReportUsed(jobId);
              }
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
                if (d.status === "completed") {
                  const completedLanguage = d.target_language || "en";
                  setReportLanguage(completedLanguage);
                  setTranslateTo(completedLanguage);
                  markReportUsed(jobId);
                }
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

  // 2-second status polling safety net alongside SSE. If the backend marks the
  // job completed but the terminal SSE packet was missed, this immediately
  // unlocks the matrix, SHA-256 hash, translator controls and exports.
  useEffect(() => {
    if (!jobId || !IN_FLIGHT_STATUSES.includes(status)) return;
    let alive = true;
    let terminal = false;

    const pollStatus = async () => {
      if (!alive || terminal) return;
      try {
        const d = await getResearch(jobId);
        if (!alive || terminal) return;
        if (d.status) setStatus(d.status);
        if (Array.isArray(d.plan)) setPlan(d.plan);
        if (typeof d.report === "string" && d.report) setReport(d.report);
        if (Array.isArray(d.claims)) setClaims(d.claims);
        if (Array.isArray(d.sources)) setSources(d.sources);
        if (d.verification_hash) setVerificationHash(d.verification_hash);
        if (["completed", "failed", "cancelled"].includes(d.status)) {
          terminal = true;
          setBusy(false);
          if (d.status === "completed") {
            const completedLanguage = d.target_language || "en";
            setReportLanguage(completedLanguage);
            setTranslateTo(completedLanguage);
            markReportUsed(jobId);
          }
        }
      } catch {
        // SSE remains primary; the next 2s tick retries automatically.
      }
    };

    const timer = window.setInterval(() => {
      void pollStatus();
    }, STATUS_POLL_INTERVAL_MS);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, status]);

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

  async function cancelRun() {
    if (!jobId || cancelling) return;
    setCancelling(true);
    setError("");
    try {
      await cancelResearch(jobId);
      setStatus("cancelled");
      setBusy(false);
    } catch (e) {
      setError(String(e));
    } finally {
      setCancelling(false);
    }
  }

  async function copyHash() {
    if (!verificationHash) return;
    try {
      await navigator.clipboard.writeText(verificationHash);
    } catch {
      // Clipboard may not be available on insecure origins.
    }
    setCopiedHash(true);
    setTimeout(() => setCopiedHash(false), 2000);
  }

  async function shareAuditLink() {
    if (!jobId || sharing) return;
    setSharing(true);
    setError("");
    try {
      const data = await shareResearch(jobId);
      const link =
        data.share_url ||
        data.url ||
        `${window.location.origin}${window.location.pathname}?job=${encodeURIComponent(jobId)}`;
      try {
        await navigator.clipboard.writeText(link);
      } catch {
        window.prompt("Copy audit link", link);
      }
      setShareCopied(true);
      setTimeout(() => setShareCopied(false), 2000);
      showToast("Copied!");
    } catch (e) {
      setError(String(e));
      showToast("Unable to create share link");
    } finally {
      setSharing(false);
    }
  }

  async function deleteCurrentJob() {
    if (!jobId || deleting) return;
    const confirmed = window.confirm(
      "Delete this investigation? This permanently removes the job, its report, and its verification audit trail."
    );
    if (!confirmed) return;
    setDeleting(true);
    setError("");
    try {
      await deleteJob(jobId);
      closeProof();
      setJobId("");
      setStatus("idle");
      setEvents([]);
      setPlan([]);
      setReport("");
      setClaims([]);
      setSources([]);
      setVerificationHash("");
      setExpandedSources({});
      setShareCopied(false);
      setCopiedHash(false);
      setBusy(false);
      setTranslating(false);
      setReportLanguage(targetLanguage);
      setTranslateTo(targetLanguage);
      viewOnlyJobRef.current = null;
      try {
        window.history.replaceState(null, "", window.location.pathname);
      } catch {
        // History updates are best-effort.
      }
      showToast("Job deleted");
    } catch (e) {
      setError(String(e));
      showToast("Unable to delete job");
    } finally {
      setDeleting(false);
    }
  }

  function applySettingsToForm(settingsData: OrgSettings) {
    setPlanTier(settingsData.plan_tier || "free");
    setThresholdInr(String(settingsData.discrepancy_threshold_inr ?? 1000000));
    setMinSources(String(settingsData.min_sources_per_claim ?? 1));
    setRequireAdminApproval(Boolean(settingsData.require_admin_plan_approval));
    setZeroRetention(Boolean(settingsData.zero_retention_default));
    setBrandName(settingsData.brand_name || "");
    setBrandColor(settingsData.brand_color || "#6366F1");
    setLogoUrl(settingsData.logo_url || "");
  }

  async function loadGovernance() {
    setGovLoading(true);
    setGovError("");
    try {
      const [settingsData, logsData, me] = await Promise.all([
        getOrgSettings(),
        getAuditLogs(60),
        getAuthMe().catch(() => null),
      ]);
      setOrgSettings(settingsData);
      applySettingsToForm(settingsData);
      setAuditLogs(logsData.logs || []);
      setAuthMe(me);
    } catch (e) {
      setGovError(e instanceof Error ? e.message : String(e));
    } finally {
      setGovLoading(false);
    }
  }

  function openGovernancePanel() {
    setGovOpen(true);
    setGovNotice("");
    setGovError("");
    void loadGovernance();
  }

  async function refreshAuditLogs() {
    try {
      const logsData = await getAuditLogs(60);
      setAuditLogs(logsData.logs || []);
    } catch (e) {
      setGovError(e instanceof Error ? e.message : String(e));
    }
  }

  async function saveGovernance() {
    if (govSaving || !orgSettings) return;
    setGovSaving(true);
    setGovError("");
    setGovNotice("");
    const threshold = Number(thresholdInr);
    const sources = Number(minSources);
    if (!Number.isFinite(threshold) || threshold < 0) {
      setGovError("Discrepancy threshold must be a non-negative number (INR).");
      setGovSaving(false);
      return;
    }
    if (!Number.isInteger(sources) || sources < 1 || sources > 20) {
      setGovError("Minimum sources per claim must be a whole number between 1 and 20.");
      setGovSaving(false);
      return;
    }
    try {
      const updated = await updateOrgSettings({
        plan_tier: planTier || "free",
        discrepancy_threshold_inr: threshold,
        min_sources_per_claim: sources,
        require_admin_plan_approval: requireAdminApproval,
        zero_retention_default: zeroRetention,
        brand_name: brandName.trim() || null,
        brand_color: brandColor.trim() || "#6366F1",
        logo_url: logoUrl.trim() || null,
      });
      setOrgSettings(updated);
      applySettingsToForm(updated);
      setGovNotice("Governance policies saved. New research runs will enforce these policies.");
      showToast("Workspace policies updated");
      await refreshAuditLogs();
    } catch (e) {
      setGovError(e instanceof Error ? e.message : String(e));
    } finally {
      setGovSaving(false);
    }
  }

  async function translateCurrentReport() {
    if (!jobId || translating || status !== "completed") return;
    setTranslating(true);
    setError("");
    try {
      const data = await translateJob(jobId, translateTo);
      const nextLanguage = data.target_language || translateTo;
      setReport(data.report || "");
      setClaims(data.claims || []);
      if (data.sources) setSources(data.sources);
      if (data.verification_hash) setVerificationHash(data.verification_hash);
      setReportLanguage(nextLanguage);
      const label = data.language_label || languageLabel(nextLanguage);
      showToast(
        data.translation_mode === "llm"
          ? `Translated to ${label}`
          : `Translated to ${label} (offline mode)`
      );
    } catch (e) {
      setError(String(e));
      showToast("Translation failed");
    } finally {
      setTranslating(false);
    }
  }

  const supportedCount = claims.filter((claim) => claim.status === "SUPPORTED").length;
  const conflictingCount = claims.filter((claim) => claim.status === "CONFLICTING").length;
  const unverifiedCount = claims.filter((claim) => claim.status === "UNVERIFIED").length;
  const canEditGovernance = !authMe || authMe.is_admin;
  const activeRole = authMe?.org_role || "";
  const activeOrgId = orgSettings?.org_id || authMe?.org_id || WORKSPACE_ORG;
  const filteredAuditLogs =
    auditActionFilter === "all"
      ? auditLogs
      : auditLogs.filter((entry) => entry.action === auditActionFilter);
  const auditActionOptions = Array.from(new Set(auditLogs.map((entry) => entry.action))).sort();
  const isJobActive =
    Boolean(jobId) &&
    ["planning", "awaiting_approval", "running", "verifying", "synthesizing"].includes(status);

  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-mark">
              <CompassLogo />
            </span>
            <div className="brand-copy">
              <span className="brand-name">Evidentra</span>
              <span className="brand-tag">Evidence-Verified Due Diligence</span>
            </div>
          </div>

          <div className="topbar-meta">
            <div className="workspace-badge" title="Active Evidentra workspace">
              <span className="workspace-pulse" />
              <span className="workspace-copy">
                <span className="workspace-label">Workspace</span>
                <strong>{WORKSPACE_ORG}</strong>
              </span>
              <svg viewBox="0 0 16 16" className="chevron" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                <path d="m4 6 4 4 4-4" />
              </svg>
            </div>

            <button
              type="button"
              className="governance-trigger"
              onClick={openGovernancePanel}
              title="Workspace Governance & Policies"
              aria-haspopup="dialog"
            >
              <ShieldIcon />
              <span>Governance</span>
            </button>

            <div className="quota-pill" title={`${quotaUsed} of ${MONTHLY_QUOTA_LIMIT} monthly reports used`}>
              <span className="quota-dot" />
              <span className="quota-text">
                <strong>{quotaUsed}</strong> / {MONTHLY_QUOTA_LIMIT} reports
              </span>
              <span className="quota-track" aria-hidden="true">
                <span className="quota-fill" style={{ width: `${quotaPercent}%` }} />
              </span>
            </div>
          </div>
        </div>
      </header>

      <main className="shell">
        <section className="hero">
          <div className="hero-eyebrow-row">
            <span className="eyebrow-pill">
              <span className="eyebrow-dot" />
              EVIDENCE-FIRST AI
            </span>
            <span className="pill subtle-pill">HUMAN-IN-THE-LOOP</span>
            <span className="pill subtle-pill">DETERMINISTIC MATH</span>
            <span className="pill subtle-pill">VISUAL PDF PROOF</span>
          </div>
          <h1 className="hero-title">
            Autonomous due diligence,
            <span className="hero-title-accent"> verified to the source.</span>
          </h1>
          <p className="hero-subtitle">
            Investigate complex questions across web and PDF evidence. Inspect exact bounding-box citations,
            deterministic financial reconciliations, and a tamper-evident SHA-256 audit trail.
          </p>
        </section>

        <section className="panel intake-panel">
          <div className="section-heading">
            <div>
              <span className="eyebrow">NEW INVESTIGATION</span>
              <h2>Start a research investigation</h2>
            </div>
            <span className="pill subtle-pill">Plan approval gate enabled</span>
          </div>

          <div className="composer-grid">
            <div className="question-column">
              <label className="field-label" htmlFor="research-question">
                Research question
              </label>
              <textarea
                id="research-question"
                className="input textarea"
                rows={6}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Describe the due-diligence question, entities, clauses, or figures to verify…"
              />
              <div className="scope-row">
                <div className="scope-field">
                  <label className="field-label" htmlFor="research-scope">
                    Geographic / policy scope
                  </label>
                  <input
                    id="research-scope"
                    className="input"
                    value={scope}
                    onChange={(e) => setScope(e.target.value)}
                  />
                </div>
                <div className="scope-field">
                  <label className="field-label" htmlFor="target-language">
                    Target report language
                  </label>
                  <select
                    id="target-language"
                    className="input select-input"
                    value={targetLanguage}
                    onChange={(e) => setTargetLanguage(e.target.value)}
                  >
                    {LANGUAGES.map((language) => (
                      <option key={language.code} value={language.code}>
                        {languageOptionLabel(language)}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="scope-meta">
                  <span className="meta-label">Pipeline</span>
                  <span className="meta-value">Web + PDF + Math + Critic</span>
                </div>
              </div>
              <div className="composer-actions">
                <button
                  className="btn btn-primary"
                  disabled={busy || question.trim().length < 12}
                  onClick={start}
                >
                  {busy ? "Research running…" : "Start autonomous research"}
                  {!busy && <ArrowIcon />}
                </button>
                {isJobActive && (
                  <button
                    type="button"
                    className="btn btn-danger"
                    onClick={cancelRun}
                    disabled={cancelling}
                  >
                    <StopIcon />
                    {cancelling ? "Cancelling…" : "Stop / Cancel Run"}
                  </button>
                )}
                {jobId && (
                  <>
                    <button
                      type="button"
                      className="btn btn-share"
                      onClick={shareAuditLink}
                      disabled={sharing}
                    >
                      <ShareIcon />
                      {sharing ? "Sharing…" : "Share Link"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger"
                      onClick={deleteCurrentJob}
                      disabled={deleting}
                    >
                      <TrashIcon />
                      {deleting ? "Deleting…" : "Delete Job"}
                    </button>
                  </>
                )}
                {jobId && (
                  <span className="job-id-chip" title={jobId}>
                    Job <b>{jobId.slice(0, 8)}</b>
                  </span>
                )}
              </div>
              {error && <p className="error-text">{error}</p>}
            </div>

            <div className="upload-column">
              <label className="field-label">PDF evidence upload</label>
              <div
                className={`dropzone ${dragActive ? "dropzone-active" : ""} ${uploading ? "dropzone-busy" : ""}`}
                role="button"
                tabIndex={0}
                aria-label="Drag and drop or browse PDF evidence"
                onClick={() => {
                  if (!busy && !uploading) fileInputRef.current?.click();
                }}
                onKeyDown={(event) => {
                  if ((event.key === "Enter" || event.key === " ") && !busy && !uploading) {
                    event.preventDefault();
                    fileInputRef.current?.click();
                  }
                }}
                onDragOver={handleDragOver}
                onDragEnter={handleDragOver}
                onDragLeave={handleDragLeave}
                onDrop={handleDrop}
              >
                <input
                  ref={fileInputRef}
                  className="visually-hidden"
                  type="file"
                  accept="application/pdf,.pdf"
                  multiple
                  disabled={busy || uploading}
                  onChange={(event) => {
                    if (event.target.files?.length) void handleFiles(event.target.files);
                    event.target.value = "";
                  }}
                />
                <div className="dropzone-icon">
                  <UploadIcon />
                </div>
                <div className="dropzone-title">
                  {uploading ? "Extracting text + bounding boxes…" : "Drop PDF evidence here"}
                </div>
                <div className="dropzone-sub">
                  or <span className="dropzone-link">browse files</span> · attach multiple PDFs
                </div>
                <div className="dropzone-features">
                  <span>PyMuPDF paragraphs</span>
                  <span>BBox proof overlays</span>
                </div>
              </div>
              {uploadError && <p className="error-text">{uploadError}</p>}
              {documents.length > 0 ? (
                <div className="upload-list">
                  {documents.map((doc) => (
                    <div className="file-chip" key={doc.id}>
                      <span className="file-chip-icon">
                        <DocumentIcon />
                      </span>
                      <span className="file-chip-copy">
                        <strong>{doc.filename}</strong>
                        <span>
                          {doc.chunks} chunk{doc.chunks === 1 ? "" : "s"} · bbox indexed
                        </span>
                      </span>
                      <button
                        type="button"
                        className="file-chip-remove"
                        aria-label={`Remove ${doc.filename}`}
                        onClick={(event) => {
                          event.stopPropagation();
                          removeDocument(doc.id);
                        }}
                      >
                        ×
                      </button>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="upload-hint">
                  Attachments are indexed for visual citation proof and passed to the research job as
                  <code> document_ids</code>.
                </p>
              )}
            </div>
          </div>
        </section>

        <section className="panel workflow-panel">
          <div className="section-heading">
            <div>
              <span className="eyebrow">LIVE ORCHESTRATION</span>
              <h2>Agent execution graph</h2>
            </div>
            <div className="row">
              <span className={statusTone(status)}>
                <span className="status-dot" />
                {statusLabel(status)}
              </span>
            </div>
          </div>

          <div className="workflow-track" aria-label="Agent execution workflow">
            {workflowStages.map((stage, idx) => (
              <div className="workflow-step" key={stage.key}>
                <div className={`workflow-node ${stage.state}`}>
                  <div className="node-top">
                    <span className="node-orb">
                      {stage.state === "completed" ? <CheckIcon /> : String(idx + 1).padStart(2, "0")}
                    </span>
                    <span className="node-state-label">
                      {stage.state === "completed"
                        ? "Complete"
                        : stage.state === "active"
                          ? "Active"
                          : "Queued"}
                    </span>
                  </div>
                  <div className="node-copy">
                    <strong>{stage.label}</strong>
                    <span>{stage.detail}</span>
                  </div>
                </div>
                {idx < workflowStages.length - 1 && (
                  <span
                    className={`workflow-connector ${
                      stage.state === "completed" ? "connector-completed" : stage.state === "active" ? "connector-active" : ""
                    }`}
                    aria-hidden="true"
                  />
                )}
              </div>
            ))}
          </div>

          {events.length > 0 && (
            <details className="execution-details">
              <summary>
                Execution log <span className="pill subtle-pill">{events.length} events</span>
              </summary>
              <div className="event-stream">
                {events.map((e, i) => (
                  <div className="event-row" key={i}>
                    <span className={`event-dot ${e.status === "completed" ? "event-dot-done" : ""}`} />
                    <b>{e.node || e.type || "event"}</b>
                    <span className="muted">{e.message || e.status}</span>
                  </div>
                ))}
              </div>
            </details>
          )}
        </section>

        {status === "awaiting_approval" && (
          <section className="panel approval-panel">
            <div className="section-heading">
              <div>
                <span className="eyebrow eyebrow-amber">HUMAN APPROVAL REQUIRED</span>
                <h2>Review the research plan</h2>
              </div>
              <span className="pill status-tone status-tone-warn">
                <span className="status-dot" />
                Interrupt gate
              </span>
            </div>
            <p className="muted panel-subtitle">
              Edit the agent&apos;s research sub-questions before allowing execution to resume with the same
              checkpointed thread.
            </p>
            <div className="plan-grid">
              {plan.map((p, i) => (
                <div className="plan-item" key={i}>
                  <span className="plan-index">Q{i + 1}</span>
                  <textarea
                    className="input"
                    rows={2}
                    value={p}
                    onChange={(e) =>
                      setPlan((old) => old.map((v, j) => (j === i ? e.target.value : v)))
                    }
                  />
                </div>
              ))}
            </div>
            <div className="row approval-actions">
              <button
                className="btn-secondary"
                onClick={() =>
                  setPlan((old) => [
                    ...old,
                    "Check the latest official primary-source publication and its effective date.",
                  ])
                }
              >
                Add research question
              </button>
              <button className="btn btn-primary" onClick={approve}>
                Approve and continue
                <ArrowIcon />
              </button>
            </div>
          </section>
        )}

        {status === "completed" && jobId && (
          <section className="panel matrix-panel">
            <div className="between matrix-header">
              <div>
                <span className="eyebrow">AUDIT OUTPUT</span>
                <h2>Claim verification matrix</h2>
                <p className="muted panel-subtitle">
                  {claims.length} claims · {supportedCount} supported · {conflictingCount} conflicting ·{" "}
                  {unverifiedCount} unverified
                </p>
              </div>
              <div className="action-bar">
                <a className="btn-secondary export-btn" href={getExportUrl(jobId, "pdf")} download>
                  <DownloadIcon />
                  Export PDF
                </a>
                <a className="btn-secondary export-btn" href={getExportUrl(jobId, "md")} download>
                  <DownloadIcon />
                  Markdown
                </a>
                <a className="btn-secondary export-btn" href={getExportUrl(jobId, "json")} download>
                  <DownloadIcon />
                  JSON
                </a>
                <button type="button" className="btn btn-share" onClick={shareAuditLink}>
                  <ShareIcon />
                  {shareCopied ? "Audit link copied" : "Share audit link"}
                </button>
              </div>
            </div>

            {verificationHash && (
              <div className="provenance-bar">
                <span className="provenance-label">SHA-256 Provenance</span>
                <span className="hash-box">{verificationHash}</span>
                <button className="btn-secondary copy-hash-btn" onClick={copyHash}>
                  {copiedHash ? "Copied" : "Copy hash"}
                </button>
              </div>
            )}

            <div className="matrix-table-wrap">
              <table className="matrix-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Verdict</th>
                    <th>Claim &amp; rationale</th>
                    <th>Evidence citations</th>
                    <th>Confidence</th>
                  </tr>
                </thead>
                <tbody>
                  {claims.map((claim, idx) => {
                    const mathLabel = mathStatusLabel(claim);
                    const discrepancy =
                      (claim.math_discrepancies?.length ?? 0) > 0 || mathLabel === "MATH DISCREPANCY";
                    const confidence =
                      typeof claim.confidence === "number"
                        ? Math.max(0, Math.min(100, Math.round(claim.confidence * 100)))
                        : null;
                    return (
                      <tr className={`matrix-row row-${claim.status.toLowerCase()}`} key={idx}>
                        <td className="cell-index">{String(idx + 1).padStart(2, "0")}</td>
                        <td className="cell-verdict">
                          <span className={verdictClass(claim.status)}>
                            <span className="verdict-dot" />
                            {claim.status}
                          </span>
                          {mathLabel && (
                            <span className={`math-chip ${discrepancy ? "math-chip-alert" : "math-chip-ok"}`}>
                              {mathLabel}
                            </span>
                          )}
                        </td>
                        <td className="cell-claim">
                          <p className="claim-text">{claim.text}</p>
                          <p className="claim-rationale">{claim.rationale || claim.explanation}</p>
                          {mathLabel && (
                            <div className={`claim-math-summary ${discrepancy ? "claim-math-alert" : "claim-math-ok"}`}>
                              <b>{mathLabel}</b>
                              {claim.math_breakdown && claim.math_breakdown.length > 0 && (
                                <span>{claim.math_breakdown[0]}</span>
                              )}
                            </div>
                          )}
                        </td>
                        <td className="cell-citations">
                          {claim.citations && claim.citations.length > 0 ? (
                            <div className="citation-list">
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
                                    <span className="citation-text">{cit}</span>
                                    <span className="citation-proof-hint">Visual proof</span>
                                  </button>
                                ) : (
                                  <span className="pill citation-badge" key={cIdx}>
                                    {cit}
                                  </span>
                                );
                              })}
                            </div>
                          ) : (
                            <span className="muted small">No citations</span>
                          )}
                        </td>
                        <td className="cell-confidence">
                          {confidence !== null ? (
                            <>
                              <div className="confidence-meter" aria-hidden="true">
                                <span
                                  className={`confidence-fill confidence-${claim.status.toLowerCase()}`}
                                  style={{ width: `${confidence}%` }}
                                />
                              </div>
                              <span className="confidence-value">{confidence}%</span>
                            </>
                          ) : (
                            <span className="muted small">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {sources.length > 0 && (
              <div className="sources-section">
                <div className="between">
                  <div>
                    <span className="eyebrow">EVIDENCE VAULT</span>
                    <h3>Retrieved sources</h3>
                  </div>
                  <span className="pill subtle-pill">{sources.length} sources</span>
                </div>
                <div className="sources-list">
                  {sources.map((src) => {
                    const open = !!expandedSources[src.source_id];
                    const isPdf = src.source_type === "pdf" || !!src.page_number || !!src.page;
                    const badge =
                      src.citation ||
                      (src.page_number || src.page
                        ? `[${src.title || "PDF"} · Page ${src.page_number || src.page}]`
                        : src.url || src.title || src.source_id);
                    return (
                      <div className="source-card" key={src.source_id}>
                        <div className="between">
                          <div className="row source-row-main">
                            <span className={`source-type-tag ${isPdf ? "source-type-pdf" : "source-type-web"}`}>
                              {isPdf ? "PDF" : "WEB"}
                            </span>
                            <b className="source-id">{src.source_id}</b>
                            <span className="pill subtle-pill source-badge">{badge}</span>
                          </div>
                          <button
                            className="btn-secondary btn-compact"
                            onClick={() =>
                              setExpandedSources((prev) => ({
                                ...prev,
                                [src.source_id]: !prev[src.source_id],
                              }))
                            }
                          >
                            {open ? "Hide snippet" : "Inspect snippet"}
                          </button>
                        </div>
                        {open && (
                          <p className="source-excerpt">{src.excerpt || "No excerpt available."}</p>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </section>
        )}

        {report && (
          <section className="panel report-panel">
            <div className="section-heading report-heading">
              <div>
                <span className="eyebrow">EXECUTIVE DELIVERABLE</span>
                <h2>Research report</h2>
                <p className="muted panel-subtitle">
                  Report language: <strong className="report-language-value">{languageLabel(reportLanguage)}</strong>
                  {" · "}Citations, verdicts and SHA-256 provenance are preserved across translations.
                </p>
              </div>
              <div className="report-header-actions">
                <span className="pill subtle-pill">Markdown preview</span>
                {status === "completed" && jobId && (
                  <div className="translate-controls">
                    <label className="visually-hidden" htmlFor="translate-language">
                      Translate report to
                    </label>
                    <select
                      id="translate-language"
                      className="input select-input select-compact"
                      value={translateTo}
                      onChange={(e) => setTranslateTo(e.target.value)}
                      disabled={translating}
                    >
                      {LANGUAGES.map((language) => (
                        <option key={language.code} value={language.code}>
                          {languageOptionLabel(language)}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="btn btn-secondary translate-btn"
                      onClick={translateCurrentReport}
                      disabled={translating || !translateTo}
                    >
                      <TranslateIcon />
                      {translating ? "Translating…" : "Translate Report"}
                    </button>
                  </div>
                )}
              </div>
            </div>
            <article className="report">{report}</article>
          </section>
        )}

        <footer className="footer-note">
          Research output is a decision-support draft. Verify primary sources and obtain qualified professional review
          for legal, financial, or procurement decisions.
        </footer>
      </main>

      {toast && (
        <div className="toast" role="status" aria-live="polite">
          <span className="toast-dot" aria-hidden="true" />
          {toast}
        </div>
      )}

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
              <button type="button" className="btn-secondary btn-compact" onClick={closeProof}>
                Close
              </button>
            </div>

            {(() => {
              const label = mathStatusLabel(proofTarget.claim);
              return (
                <div className="row proof-status-row">
                  <span className={verdictClass(proofTarget.claim.status)}>
                    <span className="verdict-dot" />
                    {proofTarget.claim.status}
                  </span>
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
                      <div className="proof-excerpt-head">
                        <b>Matched paragraph</b>
                        <span className="pill proof-bbox-pill">
                          bbox [{primaryChunk.bbox?.map((v) => v.toFixed(1)).join(", ") || "n/a"}]
                        </span>
                      </div>
                      <p>{primaryChunk.excerpt}</p>
                    </div>
                  )}

                  <div className="proof-math">
                    <div className="between">
                      <h3>Deterministic math reconciliation</h3>
                      <span className="pill subtle-pill">AST-safe · Decimal</span>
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

      {govOpen && (
        <div className="proof-backdrop governance-backdrop" onClick={() => setGovOpen(false)}>
          <aside
            className="proof-drawer governance-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="Workspace Governance & Policies"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="proof-header">
              <div>
                <span className="pill proof-kicker">WORKSPACE GOVERNANCE &amp; POLICIES</span>
                <h2>Security &amp; verification controls</h2>
                <p className="muted governance-subtitle">
                  Tenant-scoped PostgreSQL RLS · Clerk 3-tier RBAC · immutable audit trail
                </p>
              </div>
              <button type="button" className="btn-secondary btn-compact" onClick={() => setGovOpen(false)}>
                Close
              </button>
            </div>

            <div className="gov-identity">
              <div className="gov-identity-item">
                <span className="meta-label">Organization</span>
                <strong>{activeOrgId}</strong>
              </div>
              <div className="gov-identity-item">
                <span className="meta-label">Your role</span>
                <span className={`gov-role ${canEditGovernance ? "gov-role-admin" : "gov-role-restricted"}`}>
                  {roleLabel(activeRole)}
                  {activeRole ? ` · ${activeRole}` : ""}
                </span>
              </div>
              <div className="gov-identity-item">
                <span className="meta-label">Plan</span>
                <strong>{orgSettings?.plan_tier || "free"}</strong>
              </div>
              <div className="gov-identity-item">
                <span className="meta-label">Audits this cycle</span>
                <strong>
                  {orgSettings?.audits_used_this_cycle ?? 0} / {orgSettings?.monthly_audit_limit ?? 25}
                </strong>
              </div>
            </div>

            {govLoading && <p className="muted gov-loading">Loading workspace policies and audit trail…</p>}
            {govError && (
              <p className="gov-error" role="alert">
                {govError}
              </p>
            )}
            {govNotice && (
              <p className="gov-notice" role="status">
                {govNotice}
              </p>
            )}
            {!canEditGovernance && !govLoading && (
              <p className="gov-readonly-note">
                You are signed in as {roleLabel(activeRole)}. Governance settings are read-only; ask an
                <code> org:admin </code> to make changes.
              </p>
            )}

            <section className="gov-section">
              <div className="between">
                <h3>Verification policies</h3>
                <span className="pill subtle-pill">Applied to new runs</span>
              </div>
              <div className="gov-grid">
                <div className="gov-field">
                  <label className="field-label" htmlFor="gov-plan-tier">
                    Plan tier
                  </label>
                  <select
                    id="gov-plan-tier"
                    className="input select-input"
                    value={planTier}
                    onChange={(e) => setPlanTier(e.target.value)}
                    disabled={!canEditGovernance}
                  >
                    <option value="free">Free</option>
                    <option value="pro">Pro</option>
                    <option value="enterprise">Enterprise</option>
                  </select>
                </div>
                <div className="gov-field">
                  <label className="field-label" htmlFor="gov-threshold">
                    High-severity discrepancy threshold (₹)
                  </label>
                  <input
                    id="gov-threshold"
                    type="number"
                    min={0}
                    step="1000"
                    className="input"
                    value={thresholdInr}
                    onChange={(e) => setThresholdInr(e.target.value)}
                    disabled={!canEditGovernance}
                  />
                  <span className="gov-hint">
                    Math conflicts above this delta are flagged high-severity CONFLICTING.
                  </span>
                </div>
                <div className="gov-field">
                  <label className="field-label" htmlFor="gov-min-sources">
                    Minimum sources per claim
                  </label>
                  <input
                    id="gov-min-sources"
                    type="number"
                    min={1}
                    max={20}
                    step={1}
                    className="input"
                    value={minSources}
                    onChange={(e) => setMinSources(e.target.value)}
                    disabled={!canEditGovernance}
                  />
                  <span className="gov-hint">
                    Claims with fewer distinct sources remain UNVERIFIED.
                  </span>
                </div>
              </div>

              <div className="gov-toggles">
                <label className={`gov-toggle ${!canEditGovernance ? "gov-toggle-disabled" : ""}`}>
                  <input
                    type="checkbox"
                    checked={requireAdminApproval}
                    onChange={(e) => setRequireAdminApproval(e.target.checked)}
                    disabled={!canEditGovernance}
                  />
                  <span>
                    <strong>Require org:admin plan approval</strong>
                    <small>Analysts can launch runs but only admins can approve research plans.</small>
                  </span>
                </label>
                <label className={`gov-toggle ${!canEditGovernance ? "gov-toggle-disabled" : ""}`}>
                  <input
                    type="checkbox"
                    checked={zeroRetention}
                    onChange={(e) => setZeroRetention(e.target.checked)}
                    disabled={!canEditGovernance}
                  />
                  <span>
                    <strong>Zero-retention by default</strong>
                    <small>Do not persist tenant content beyond the active verification cycle.</small>
                  </span>
                </label>
              </div>
            </section>

            <section className="gov-section">
              <div className="between">
                <h3>Workspace branding</h3>
                <span className="pill subtle-pill">White-label reports</span>
              </div>
              <div className="gov-grid">
                <div className="gov-field">
                  <label className="field-label" htmlFor="gov-brand-name">
                    Brand name
                  </label>
                  <input
                    id="gov-brand-name"
                    className="input"
                    value={brandName}
                    onChange={(e) => setBrandName(e.target.value)}
                    placeholder="Evidentra"
                    disabled={!canEditGovernance}
                  />
                </div>
                <div className="gov-field">
                  <label className="field-label" htmlFor="gov-brand-color">
                    Brand color
                  </label>
                  <div className="gov-color-row">
                    <input
                      type="color"
                      className="gov-color-swatch"
                      value={/^#[0-9a-fA-F]{6}$/.test(brandColor) ? brandColor : "#6366F1"}
                      onChange={(e) => setBrandColor(e.target.value)}
                      disabled={!canEditGovernance}
                      aria-label="Brand color picker"
                    />
                    <input
                      id="gov-brand-color"
                      className="input"
                      value={brandColor}
                      onChange={(e) => setBrandColor(e.target.value)}
                      placeholder="#6366F1"
                      disabled={!canEditGovernance}
                    />
                  </div>
                </div>
                <div className="gov-field gov-field-wide">
                  <label className="field-label" htmlFor="gov-logo-url">
                    Logo URL
                  </label>
                  <input
                    id="gov-logo-url"
                    className="input"
                    value={logoUrl}
                    onChange={(e) => setLogoUrl(e.target.value)}
                    placeholder="https://cdn.example.com/logo.svg"
                    disabled={!canEditGovernance}
                  />
                </div>
              </div>
              <div className="gov-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={saveGovernance}
                  disabled={govSaving || govLoading || !canEditGovernance || !orgSettings}
                >
                  {govSaving ? "Saving policies…" : "Save governance policies"}
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => void loadGovernance()}
                  disabled={govLoading}
                >
                  {govLoading ? "Refreshing…" : "Reload"}
                </button>
                {orgSettings?.updated_at && (
                  <span className="gov-updated">Updated {formatAuditTimestamp(orgSettings.updated_at)}</span>
                )}
              </div>
            </section>

            <section className="gov-section">
              <div className="between">
                <div>
                  <h3>Immutable audit trail</h3>
                  <p className="muted gov-section-sub">Append-only tenant event log · newest first</p>
                </div>
                <div className="gov-audit-controls">
                  <select
                    className="input select-input select-compact"
                    value={auditActionFilter}
                    onChange={(e) => setAuditActionFilter(e.target.value)}
                    aria-label="Filter audit log by action"
                  >
                    <option value="all">All actions</option>
                    {auditActionOptions.map((action) => (
                      <option key={action} value={action}>
                        {action}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn-secondary btn-compact"
                    onClick={() => void refreshAuditLogs()}
                  >
                    Refresh
                  </button>
                </div>
              </div>
              {filteredAuditLogs.length === 0 ? (
                <p className="muted gov-empty">No audit events recorded for this filter yet.</p>
              ) : (
                <ul className="gov-audit-list">
                  {filteredAuditLogs.map((entry) => {
                    const meta = formatAuditMetadata(entry.metadata);
                    return (
                      <li className="gov-audit-item" key={entry.id}>
                        <div className="gov-audit-head">
                          <span className="gov-audit-action">{entry.action}</span>
                          <span className="gov-audit-time">{formatAuditTimestamp(entry.created_at)}</span>
                        </div>
                        <div className="gov-audit-meta">
                          <span>{entry.actor_user_id || "system"}</span>
                          <span className="gov-audit-dot" aria-hidden="true" />
                          <span>{roleLabel(entry.actor_role)}</span>
                          {entry.resource_id && (
                            <>
                              <span className="gov-audit-dot" aria-hidden="true" />
                              <code>
                                {entry.resource_id.slice(0, 12)}
                                {entry.resource_id.length > 12 ? "…" : ""}
                              </code>
                            </>
                          )}
                        </div>
                        {meta && <div className="gov-audit-detail">{meta}</div>}
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          </aside>
        </div>
      )}
    </>
  );
}
