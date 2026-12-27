import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type { TaxReportQuery, TaxReportResponse } from "@/types/taxReport";
import type { TaxReconcile } from "@/types/uploads";

const BASE = "";
const REQUEST_TIMEOUT_MS = 25_000;

type RequestOpts = RequestInit & { skipAuth?: boolean; timeoutMs?: number };

async function request<T>(path: string, init?: RequestOpts): Promise<T> {
  const { skipAuth, timeoutMs, ...raw } = init ?? {};
  const cap = timeoutMs ?? REQUEST_TIMEOUT_MS;
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), cap);
  try {
    const res = await fetch(`${BASE}${path}`, {
      ...raw,
      signal: controller.signal,
      headers: {
        Accept: "application/json",
        ...(skipAuth ? {} : authHeaders()),
        ...(raw.body && !(raw.body instanceof FormData)
          ? { "Content-Type": "application/json" }
          : {}),
        ...(raw.headers ?? {}),
      },
    });
    if (res.status === 401) {
      clearToken();
      try {
        window.dispatchEvent(new CustomEvent("pa:auth:logout"));
      } catch {
        /* ignore */
      }
    }
    if (!res.ok) {
      const text = await res.text().catch(() => "");
      throw new Error(formatApiErrorBody(text, res.status));
    }
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  } catch (e: unknown) {
    const aborted =
      (e instanceof DOMException && e.name === "AbortError") ||
      (e instanceof Error && e.name === "AbortError");
    if (aborted) {
      throw new Error(
        `Request timed out after ${cap / 1000}s (${path.split("?")[0] || path}).`
      );
    }
    throw e;
  } finally {
    clearTimeout(timeoutId);
  }
}

function qs(params: TaxReportQuery & { format?: string }): string {
  const sp = new URLSearchParams();
  if (params.accounts) sp.set("accounts", params.accounts);
  if (params.fy) sp.set("fy", params.fy);
  if (params.stcg_rate != null) sp.set("stcg_rate", String(params.stcg_rate));
  if (params.ltcg_rate != null) sp.set("ltcg_rate", String(params.ltcg_rate));
  if (params.exemption != null) sp.set("exemption", String(params.exemption));
  if (params.format) sp.set("format", params.format);
  const s = sp.toString();
  return s ? `?${s}` : "";
}

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1_000);
}

export const taxReportApi = {
  summary: (q: TaxReportQuery = {}) =>
    request<TaxReportResponse>(`/api/tax-report${qs(q)}`),

  trades: (q: TaxReportQuery = {}) =>
    request<TaxReportResponse>(`/api/tax-report/trades${qs({ ...q, format: "json" })}`),

  /** Download Schedule 112A-style CSV with auth header. */
  downloadCsv: async (q: TaxReportQuery = {}) => {
    const path = `/api/tax-report/trades${qs({ ...q, format: "csv" })}`;
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
    try {
      const res = await fetch(`${BASE}${path}`, {
        signal: controller.signal,
        headers: {
          Accept: "text/csv",
          ...authHeaders(),
        },
      });
      if (res.status === 401) {
        clearToken();
        try {
          window.dispatchEvent(new CustomEvent("pa:auth:logout"));
        } catch {
          /* ignore */
        }
      }
      if (!res.ok) {
        const text = await res.text().catch(() => "");
        throw new Error(formatApiErrorBody(text, res.status));
      }
      const blob = await res.blob();
      const fname = `tax-report-${q.fy || "all-fys"}.csv`;
      saveBlob(blob, fname);
    } finally {
      clearTimeout(timeoutId);
    }
  },
  /** Console Tax P&L statement (XLSX/CSV) → stored per FY → reconciliation. */
  uploadStatement: (file: File, q: TaxReportQuery = {}) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<TaxReconcile>(`/api/tax-report/statement${qs(q)}`, { method: "POST", body: fd });
  },
  reconcile: (q: TaxReportQuery & { fy: string }) =>
    request<TaxReconcile>(`/api/tax-report/reconcile${qs(q)}`),
};
