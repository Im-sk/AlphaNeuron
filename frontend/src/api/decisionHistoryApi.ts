/**
 * Decision History API client — own request helper (does not edit client.ts).
 */

import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  DecisionHistoryListResponse,
  ThesisLogResponse,
} from "@/types/decisionHistory";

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

export function fetchDecisionHistory(opts?: {
  accounts?: string;
  symbol?: string;
  limit?: number;
}): Promise<DecisionHistoryListResponse> {
  const params = new URLSearchParams();
  params.set("accounts", opts?.accounts ?? "all");
  if (opts?.symbol) params.set("symbol", opts.symbol.trim().toUpperCase());
  if (opts?.limit != null) params.set("limit", String(opts.limit));
  return request<DecisionHistoryListResponse>(`/api/decision-history?${params}`);
}

export function fetchThesisLog(
  symbol: string,
  opts?: { accounts?: string; limit?: number }
): Promise<ThesisLogResponse> {
  const s = encodeURIComponent(symbol.trim().toUpperCase());
  const params = new URLSearchParams();
  params.set("accounts", opts?.accounts ?? "all");
  if (opts?.limit != null) params.set("limit", String(opts.limit));
  return request<ThesisLogResponse>(`/api/decision-history/${s}/thesis-log?${params}`);
}
