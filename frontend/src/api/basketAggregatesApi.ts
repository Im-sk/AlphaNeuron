import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  BasketAggregate,
  BasketAggregatesResponse,
} from "@/types/basketAggregates";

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

export function fetchBasketAggregates(
  topN: number = 7,
  accounts: string = "all",
  baskets: string = "all"
): Promise<BasketAggregatesResponse> {
  const q = new URLSearchParams({
    baskets: baskets || "all",
    top_n: String(topN),
    accounts: accounts || "all",
  });
  return request<BasketAggregatesResponse>(`/api/basket-aggregates?${q}`);
}

export function fetchBasketAggregate(
  basketId: string,
  topN: number = 7,
  accounts: string = "all"
): Promise<BasketAggregate> {
  const q = new URLSearchParams({
    top_n: String(topN),
    accounts: accounts || "all",
  });
  return request<BasketAggregate>(
    `/api/basket-aggregates/${encodeURIComponent(basketId)}?${q}`
  );
}

export const basketAggregatesApi = {
  list: fetchBasketAggregates,
  one: fetchBasketAggregate,
};
