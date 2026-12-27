/**
 * Realized P&L report API client — own request helper (does not edit client.ts).
 */

import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  RealizedPnlLedger,
  RealizedPnlSeries,
  RealizedPnlSummary,
} from "@/types/realizedPnl";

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

function qs(params: Record<string, string | number | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export function fetchRealizedPnlSummary(
  accounts: string = "all"
): Promise<RealizedPnlSummary> {
  return request<RealizedPnlSummary>(
    `/api/realized-pnl/summary${qs({ accounts })}`
  );
}

export function fetchRealizedPnlSeries(
  accounts: string = "all"
): Promise<RealizedPnlSeries> {
  return request<RealizedPnlSeries>(
    `/api/realized-pnl/series${qs({ accounts })}`
  );
}

export function fetchRealizedPnlLedger(opts: {
  accounts?: string;
  symbol?: string;
  limit?: number;
  offset?: number;
  sort?: string;
  order?: "asc" | "desc";
}): Promise<RealizedPnlLedger> {
  const {
    accounts = "all",
    symbol,
    limit = 50,
    offset = 0,
    sort = "sell_date",
    order = "desc",
  } = opts;
  return request<RealizedPnlLedger>(
    `/api/realized-pnl/ledger${qs({ accounts, symbol, limit, offset, sort, order })}`
  );
}
