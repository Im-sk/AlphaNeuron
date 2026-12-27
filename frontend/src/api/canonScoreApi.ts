import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  CanonScoreListResponse,
  CanonScoreResponse,
} from "@/types/canonScore";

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

export function fetchCanonScore(symbol: string): Promise<CanonScoreResponse> {
  const s = encodeURIComponent(symbol.trim().toUpperCase());
  return request<CanonScoreResponse>(`/api/canon-score/${s}`);
}

export function fetchCanonScoreList(opts?: {
  scope?: "watchlist" | "holdings" | "all";
  preset?: string;
  minScore?: number;
  limit?: number;
}): Promise<CanonScoreListResponse> {
  const params = new URLSearchParams();
  params.set("scope", opts?.scope ?? "watchlist");
  if (opts?.preset) params.set("preset", opts.preset);
  if (opts?.minScore != null) params.set("min_score", String(opts.minScore));
  if (opts?.limit != null) params.set("limit", String(opts.limit));
  return request<CanonScoreListResponse>(`/api/canon-score?${params}`);
}
