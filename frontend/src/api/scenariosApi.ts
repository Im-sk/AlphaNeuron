/**
 * Scenarios API client — own request helper (does not edit client.ts).
 */

import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  GrowthScenariosResponse,
  SectorRankingListResponse,
  SectorRankingSymbolResponse,
} from "@/types/scenarios";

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

export function fetchGrowthScenarios(symbol: string): Promise<GrowthScenariosResponse> {
  const s = encodeURIComponent(symbol.trim().toUpperCase());
  return request<GrowthScenariosResponse>(`/api/scenarios/growth/${s}`);
}

export function fetchSectorRanking(symbols?: string[]): Promise<SectorRankingListResponse> {
  const qs =
    symbols && symbols.length
      ? `?symbols=${encodeURIComponent(symbols.map((x) => x.trim().toUpperCase()).join(","))}`
      : "";
  return request<SectorRankingListResponse>(`/api/scenarios/sector-ranking${qs}`);
}

export function fetchSectorRankingForSymbol(
  symbol: string
): Promise<SectorRankingSymbolResponse> {
  const s = encodeURIComponent(symbol.trim().toUpperCase());
  return request<SectorRankingSymbolResponse>(`/api/scenarios/sector-ranking/${s}`);
}
