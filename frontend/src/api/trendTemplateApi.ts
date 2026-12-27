/**
 * Trend Template API client — own request helper (does not edit client.ts).
 */

import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  TrendTemplateScanQuery,
  TrendTemplateScanResponse,
} from "@/types/trendTemplate";

const BASE = "";
const REQUEST_TIMEOUT_MS = 60_000;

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

export function fetchTrendTemplateScan(
  q: TrendTemplateScanQuery = {}
): Promise<TrendTemplateScanResponse> {
  const params = new URLSearchParams();
  if (q.mode != null) params.set("mode", q.mode);
  if (q.min_criteria != null) params.set("min_criteria", String(q.min_criteria));
  if (q.limit != null) params.set("limit", String(q.limit));
  if (q.scope != null) params.set("scope", q.scope);
  const qs = params.toString();
  return request<TrendTemplateScanResponse>(
    `/api/trend-template/scan${qs ? `?${qs}` : ""}`,
    { timeoutMs: 90_000 }
  );
}

export const trendTemplateApi = {
  scan: fetchTrendTemplateScan,
};
