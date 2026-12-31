const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export type PageProofHighlight = {
  source_id?: string;
  excerpt?: string;
  bbox: [number, number, number, number];
  normalized_bbox?: [number, number, number, number] | null;
  is_primary?: boolean;
};

export type PageProofChunk = {
  source_id?: string;
  excerpt: string;
  paragraph_index?: number;
  chunk_index?: number;
  char_start?: number;
  char_end?: number;
  bbox?: [number, number, number, number] | null;
  normalized_bbox?: [number, number, number, number] | null;
  page_width?: number;
  page_height?: number;
  is_primary?: boolean;
};

export type PageProof = {
  job_id: string;
  document_id: string;
  filename: string;
  page_number: number;
  page_width: number;
  page_height: number;
  image: string;
  mime_type: string;
  source_id?: string | null;
  chunks: PageProofChunk[];
  highlights: PageProofHighlight[];
};

export async function createResearch(
  question: string,
  scope: string,
  documentIds: string[] = [],
  targetLanguage: string = "en"
) {
  const res = await fetch(`${API}/api/research`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      question,
      scope,
      document_ids: documentIds,
      target_language: targetLanguage,
    }),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function shareResearch(id: string) {
  const res = await fetch(`${API}/api/jobs/${encodeURIComponent(id)}/share`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function deleteJob(id: string) {
  const res = await fetch(`${API}/api/jobs/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function translateJob(id: string, targetLanguage: string) {
  const res = await fetch(`${API}/api/jobs/${encodeURIComponent(id)}/translate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ target_language: targetLanguage }),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function approveResearch(id: string, sub_questions: string[]) {
  const res = await fetch(`${API}/api/research/${id}/approve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approved: true, sub_questions, constraints: [] }),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function getResearch(id: string) {
  const res = await fetch(`${API}/api/research/${id}`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function cancelResearch(id: string) {
  const res = await fetch(`${API}/api/research/${id}/cancel`, { method: "POST" });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function uploadDocument(file: File) {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${API}/api/documents`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function getPageProof(
  jobId: string,
  filename: string,
  pageNumber: number,
  sourceId?: string
): Promise<PageProof> {
  const query = sourceId ? `?source_id=${encodeURIComponent(sourceId)}` : "";
  const res = await fetch(
    `${API}/api/jobs/${encodeURIComponent(jobId)}/documents/${encodeURIComponent(filename)}/page/${pageNumber}${query}`
  );
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export function getExportUrl(id: string, format: "md" | "pdf" | "json") {
  return `${API}/api/jobs/${id}/export?format=${format}`;
}

export type OrgSettings = {
  org_id: string;
  plan_tier: string;
  monthly_audit_limit: number;
  audits_used_this_cycle: number;
  discrepancy_threshold_inr: number;
  min_sources_per_claim: number;
  require_admin_plan_approval: boolean;
  brand_name: string | null;
  brand_color: string | null;
  logo_url: string | null;
  zero_retention_default: boolean;
  updated_at?: string;
};

export type OrgSettingsUpdate = Partial<
  Omit<OrgSettings, "org_id" | "updated_at">
>;

export type AuditLogEntry = {
  id: string;
  org_id: string;
  actor_user_id?: string | null;
  actor_role?: string | null;
  action: string;
  resource_id?: string | null;
  metadata?: Record<string, unknown>;
  created_at: string;
};

export type AuthMe = {
  user_id: string;
  org_id: string;
  org_role: string;
  is_admin: boolean;
  is_analyst: boolean;
  is_viewer: boolean;
};

async function failWithDetail(res: Response): Promise<never> {
  const raw = await res.text();
  let message = raw;
  try {
    const parsed = JSON.parse(raw);
    if (parsed && typeof parsed.detail === "string") message = parsed.detail;
  } catch {
    // Keep the raw response text when it is not JSON.
  }
  throw new Error(message || `Request failed (${res.status})`);
}

export async function getOrgSettings(): Promise<OrgSettings> {
  const res = await fetch(`${API}/api/org/settings`);
  if (!res.ok) await failWithDetail(res);
  return res.json();
}

export async function updateOrgSettings(
  updates: OrgSettingsUpdate
): Promise<OrgSettings> {
  const res = await fetch(`${API}/api/org/settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(updates),
  });
  if (!res.ok) await failWithDetail(res);
  return res.json();
}

export async function getAuditLogs(
  limit: number = 50,
  action?: string
): Promise<{ org_id: string; count: number; logs: AuditLogEntry[] }> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (action) params.set("action", action);
  const res = await fetch(`${API}/api/org/audit-logs?${params.toString()}`);
  if (!res.ok) await failWithDetail(res);
  return res.json();
}

export async function getAuthMe(): Promise<AuthMe> {
  const res = await fetch(`${API}/api/auth/me`);
  if (!res.ok) await failWithDetail(res);
  return res.json();
}

export { API };
