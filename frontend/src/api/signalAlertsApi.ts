import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  SignalAlertListResponse,
  SignalAlertMarkReadResponse,
  SignalAlertScanResponse,
  SignalAlertUnreadCountResponse,
} from "@/types/signalAlerts";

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

export const signalAlertsApi = {
  list: (unreadOnly = false, limit = 40) =>
    request<SignalAlertListResponse>(
      `/api/signal-alerts?unread_only=${unreadOnly ? "true" : "false"}&limit=${limit}`
    ),
  unreadCount: () =>
    request<SignalAlertUnreadCountResponse>("/api/signal-alerts/unread-count"),
  scan: (sinceHours = 24, dryRun = false) =>
    request<SignalAlertScanResponse>(
      `/api/signal-alerts/scan?since_hours=${sinceHours}&dry_run=${dryRun ? "true" : "false"}`,
      { method: "POST" }
    ),
  markRead: (ids: number[]) =>
    request<SignalAlertMarkReadResponse>("/api/signal-alerts/mark-read", {
      method: "POST",
      body: JSON.stringify({ ids }),
    }),
  markAllRead: () =>
    request<SignalAlertMarkReadResponse>("/api/signal-alerts/mark-read", {
      method: "POST",
      body: JSON.stringify({ ids: [], mark_all: true }),
    }),
};
