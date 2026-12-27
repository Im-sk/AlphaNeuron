import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  TelegramFilingsPreviewResult,
  TelegramFilingsResult,
  TelegramScannerDigestResult,
  TelegramStatus,
} from "@/types/telegramAlerts";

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

export const telegramAlertsApi = {
  status: () => request<TelegramStatus>("/api/telegram-alerts/status"),
  previewScannerDigest: () =>
    request<TelegramScannerDigestResult>(
      "/api/telegram-alerts/scanner-digest?dry_run=true&mode=evening",
      { method: "POST" }
    ),
  /** Send the latest real scanner digest immediately. */
  sendScannerDigest: () =>
    request<TelegramScannerDigestResult>(
      "/api/telegram-alerts/send-now",
      { method: "POST" }
    ),
  /** Fast read-only preview of pending & recent corporate filings. */
  previewFilings: (limit = 15) =>
    request<TelegramFilingsPreviewResult>(
      `/api/telegram-alerts/filings/preview?limit=${limit}`
    ),
  /** Send the company filings not sent yet. Reading and summarising new ones can take minutes. */
  sendFilings: () =>
    request<TelegramFilingsResult>("/api/telegram-alerts/filings?dry_run=false", {
      method: "POST",
      timeoutMs: 600_000,
    }),
};
