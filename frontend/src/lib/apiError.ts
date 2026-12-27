/** Turn FastAPI / Starlette JSON error bodies into a single line for UI. */
export function formatApiErrorBody(text: string, status: number): string {
  if (!text?.trim()) return `Request failed (${status})`;
  try {
    const j = JSON.parse(text) as { detail?: unknown };
    const d = j.detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) {
      const parts = d.map((x: { msg?: string }) => x?.msg).filter(Boolean);
      if (parts.length) return parts.join("; ");
    }
  } catch {
    /* not JSON */
  }
  return text.trim() || `Request failed (${status})`;
}
