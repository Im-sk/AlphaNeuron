/**
 * D13 — Stock deep dive API client (own request helper; does not edit client.ts).
 */

import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  ChartHistoryResponse,
  StockMetricChangesResponse,
  WatchlistMetric,
} from "@/types/api";
import type {
  DeepDiveChartRange,
  ScoreHistoryPoint,
  StockFinancialsResponse,
  StockUnifiedResponse,
} from "@/types/stockDeepDive";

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

export function fetchStockUnified(symbol: string): Promise<StockUnifiedResponse> {
  const s = encodeURIComponent(symbol.trim().toUpperCase());
  return request<StockUnifiedResponse>(`/api/stock/unified/${s}`);
}

export function fetchStockWhatsChanged(
  symbol: string,
  days = 180
): Promise<StockMetricChangesResponse> {
  const params = new URLSearchParams();
  params.set("days", String(days));
  params.set("symbols", symbol.trim().toUpperCase());
  return request<StockMetricChangesResponse>(
    `/api/stock/unified/changes/recent?${params.toString()}`
  );
}

export function fetchStockScoreHistory(
  symbol: string,
  accounts = "all"
): Promise<ScoreHistoryPoint[]> {
  const s = encodeURIComponent(symbol.trim().toUpperCase());
  const params = new URLSearchParams();
  params.set("accounts", accounts);
  return request<ScoreHistoryPoint[]>(
    `/api/portfolio-optimizer/history/${s}?${params.toString()}`
  );
}

/** Lifecycle coords live on WatchlistMetric from portfolio momentum. */
export function fetchStockMomentum(symbol: string): Promise<WatchlistMetric> {
  const s = encodeURIComponent(symbol.trim().toUpperCase());
  return request<WatchlistMetric>(`/api/portfolio/momentum/${s}`);
}

/** Yearly + Quarterly Financial Results (₹ Cr) with YoY & QoQ deltas. */
export function fetchStockFinancials(
  symbol: string,
  refresh = false
): Promise<StockFinancialsResponse> {
  const s = encodeURIComponent(symbol.trim().toUpperCase());
  const qs = refresh ? "?refresh=true" : "";
  return request<StockFinancialsResponse>(`/api/financials/${s}${qs}`, {
    timeoutMs: 30_000,
  });
}

/** Daily OHLCV chart history for Overview price chart (1M → 5Y). */
export function fetchStockChart(
  symbol: string,
  range: DeepDiveChartRange
): Promise<ChartHistoryResponse> {
  const s = encodeURIComponent(symbol.trim().toUpperCase());
  return request<ChartHistoryResponse>(
    `/api/chart/history/${s}?range=${encodeURIComponent(range)}`
  );
}
