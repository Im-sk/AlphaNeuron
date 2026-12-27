/**
 * Signal timeline + daily delta API — own request helper (does not edit client.ts).
 */

import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  DailyDeltaResponse,
  DailyDeltaScope,
  SignalTimelineResponse,
} from "@/types/signalTimeline";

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

export function fetchSignalTimeline(
  symbol: string,
  days = 180
): Promise<SignalTimelineResponse> {
  const s = encodeURIComponent(symbol.trim().toUpperCase());
  const params = new URLSearchParams();
  params.set("days", String(days));
  return request<SignalTimelineResponse>(`/api/signal-timeline/${s}?${params}`);
}

export function fetchDailyDelta(opts?: {
  scope?: DailyDeltaScope;
  min_abs?: number;
  limit?: number;
}): Promise<DailyDeltaResponse> {
  const params = new URLSearchParams();
  params.set("scope", opts?.scope ?? "all");
  if (opts?.min_abs != null) params.set("min_abs", String(opts.min_abs));
  if (opts?.limit != null) params.set("limit", String(opts.limit));
  return request<DailyDeltaResponse>(`/api/signal-timeline/daily-delta?${params}`);
}
