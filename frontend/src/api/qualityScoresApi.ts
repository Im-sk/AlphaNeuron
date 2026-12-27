import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  QualityIngestResponse,
  QualityScoresBatchResponse,
  QualityScoresResponse,
} from "@/types/qualityScores";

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

export function fetchQualityScores(symbol: string): Promise<QualityScoresResponse> {
  const s = encodeURIComponent(symbol.trim().toUpperCase());
  return request<QualityScoresResponse>(`/api/quality-scores/${s}`);
}

export function fetchQualityScoresBatch(
  symbols: string[]
): Promise<QualityScoresBatchResponse> {
  const q = encodeURIComponent(symbols.map((s) => s.trim().toUpperCase()).join(","));
  return request<QualityScoresBatchResponse>(`/api/quality-scores?symbols=${q}`);
}

export function ingestQualityScores(opts?: {
  maxSymbols?: number;
  symbols?: string[];
  sync?: boolean;
}): Promise<QualityIngestResponse> {
  const params = new URLSearchParams();
  params.set("max_symbols", String(opts?.maxSymbols ?? 30));
  if (opts?.symbols?.length) params.set("symbols", opts.symbols.join(","));
  if (opts?.sync) params.set("sync", "true");
  return request<QualityIngestResponse>(`/api/quality-scores/ingest?${params}`, {
    method: "POST",
    timeoutMs: opts?.sync ? 180_000 : REQUEST_TIMEOUT_MS,
  });
}
