import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken } from "@/lib/authToken";
import type {
  PortfolioAlertsQuery,
  PortfolioAlertsResponse,
} from "@/types/portfolioAlerts";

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

function buildQuery(q?: PortfolioAlertsQuery): string {
  const params = new URLSearchParams();
  params.set("accounts", q?.accounts ?? "all");
  params.set("min_severity", q?.min_severity ?? "info");
  if (q?.range_tolerance_pct != null) params.set("range_tolerance_pct", String(q.range_tolerance_pct));
  if (q?.top_n_concentration != null) params.set("top_n_concentration", String(q.top_n_concentration));
  if (q?.top_n_weight_pct != null) params.set("top_n_weight_pct", String(q.top_n_weight_pct));
  if (q?.sector_concentration_pct != null) {
    params.set("sector_concentration_pct", String(q.sector_concentration_pct));
  }
  if (q?.day_move_holding_pct != null) params.set("day_move_holding_pct", String(q.day_move_holding_pct));
  if (q?.portfolio_day_pnl_pct != null) params.set("portfolio_day_pnl_pct", String(q.portfolio_day_pnl_pct));
  if (q?.trailing_stop_below_52w_pct != null) {
    params.set("trailing_stop_below_52w_pct", String(q.trailing_stop_below_52w_pct));
  }
  if (q?.trade_plan_near_pct != null) params.set("trade_plan_near_pct", String(q.trade_plan_near_pct));
  return params.toString();
}

export function fetchPortfolioAlerts(
  q?: PortfolioAlertsQuery
): Promise<PortfolioAlertsResponse> {
  return request<PortfolioAlertsResponse>(`/api/portfolio-alerts?${buildQuery(q)}`);
}

export const portfolioAlertsApi = {
  list: fetchPortfolioAlerts,
};
