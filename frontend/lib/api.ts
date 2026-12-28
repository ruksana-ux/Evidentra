const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export async function createResearch(question: string, scope: string) {
  const res = await fetch(`${API}/api/research`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, scope }),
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

export function getExportUrl(id: string, format: "md" | "pdf" | "json") {
  return `${API}/api/jobs/${id}/export?format=${format}`;
}

export { API };
