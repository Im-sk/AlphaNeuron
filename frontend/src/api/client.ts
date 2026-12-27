import type { StockFilings } from "@/types/filings";
import type { TradebookRebuildStatus, TradebookUploadQueued } from "@/types/uploads";
import type {
  Account,
  BasketPerformanceSeries,
  BasketDataHealth,
  ChartHistoryResponse,
  ChartRange,
  DeliveryMetric,
  IndexHistory,
  IndexTile,
  IPOListing,
  MultibaggerResearchEntry,
  MultibaggerScreenResult,
  MultibaggerSnapshot,
  MultibaggerUniverseStatus,
  KiteStatus,
  KiteSyncResult,
  Mmi,
  OfficialFilingsResponse,
  PerformanceSeries,
  PortfolioDataHealth,
  PortfolioOptimizerAnalysis,
  PortfolioOptimizerSettingsRead,
  AnalystView,
  AnalystViewRefresh,
  SignalTrackRecord,
  PortfolioSummary,
  ShareholdingResponse,
  StockMetricChangesResponse,
  SymbolSearchResult,
  TradebookSummary,
  TradePlan,
  TradePlanCreate,
  TradePlanUpdate,
  WatchlistItemRead,
  WatchlistListRead,
  WatchlistMetric,
} from "@/types/api";
import { formatApiErrorBody } from "@/lib/apiError";
import { authHeaders, clearToken, setToken } from "@/lib/authToken";

const BASE = "";

/** Max symbols per watchlist metrics/delivery request (URL length + server cap 200). */
const WATCHLIST_SYMBOLS_CHUNK = 50;

/** Prevents infinite "Signing in…" when the API is down or the proxy cannot connect. */
const REQUEST_TIMEOUT_MS = 25_000;

/** Large watchlist metric batches hit Yahoo + DB; short timeouts surface false "backend down" errors. */
const WATCHLIST_METRICS_TIMEOUT_MS = 75_000;

type RequestOpts = RequestInit & { skipAuth?: boolean; timeoutMs?: number };

// ── Server-status event helpers ─────────────────────────────────────────────
// These fire once so the ServerStatusProvider can react immediately.

/** Consecutive network-failure counter — we only declare "unreachable" after 2 failures
 *  to avoid a single slow request masking as a server outage. */
let _networkFailures = 0;
const UNREACHABLE_THRESHOLD = 2;

function _emitMaintenance(message?: string) {
  _networkFailures = 0;
  try {
    window.dispatchEvent(
      new CustomEvent("pa:server:maintenance", { detail: { message } })
    );
  } catch { /* SSR / test env */ }
}

function _emitUnreachable(message?: string) {
  _networkFailures++;
  if (_networkFailures < UNREACHABLE_THRESHOLD) return;
  try {
    window.dispatchEvent(
      new CustomEvent("pa:server:unreachable", { detail: { message } })
    );
  } catch { /* SSR / test env */ }
}

function _clearNetworkFailures() {
  _networkFailures = 0;
}
// ─────────────────────────────────────────────────────────────────────────────

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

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
      if (skipAuth && path === "/api/auth/login") {
        // wrong password, etc.
      } else {
        clearToken();
        try {
          window.dispatchEvent(new CustomEvent("pa:auth:logout"));
        } catch {
          // ignore
        }
      }
    }
    // ── Maintenance mode — server explicitly tells us it's down ──────────
    if (res.status === 503) {
      const body = await res.json().catch(() => ({})) as Record<string, unknown>;
      _emitMaintenance(typeof body.message === "string" ? body.message : undefined);
      throw new Error(
        typeof body.message === "string"
          ? body.message
          : "Service temporarily unavailable — maintenance in progress."
      );
    }
    if (!res.ok) {
      const text = await res.text().catch(() => "");
      throw new Error(formatApiErrorBody(text, res.status));
    }
    // Successful response — reset the failure counter
    _clearNetworkFailures();
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  } catch (e: unknown) {
    const aborted =
      (e instanceof DOMException && e.name === "AbortError") ||
      (e instanceof Error && e.name === "AbortError");
    if (aborted) {
      const route = path.split("?")[0] || path;
      throw new Error(
        `Request timed out after ${cap / 1000}s (${route}). The server may be busy (e.g. loading prices for a long list). If this persists, ensure the API is running and try refreshing.`
      );
    }
    // TypeError("Failed to fetch") = network-level failure (server unreachable)
    if (
      e instanceof TypeError &&
      /failed to fetch|network request failed|load failed/i.test(e.message)
    ) {
      _emitUnreachable("Cannot reach the AlphaNeuron server. Check your connection.");
    }
    throw e;
  } finally {
    clearTimeout(timeoutId);
  }
}

async function fetchBlob(path: string): Promise<Blob> {
  const controller = new AbortController();
  const cap = REQUEST_TIMEOUT_MS;
  const timeoutId = setTimeout(() => controller.abort(), cap);
  try {
    const res = await fetch(`${BASE}${path}`, {
      method: "GET",
      signal: controller.signal,
      headers: {
        Accept: "application/pdf",
        ...authHeaders(),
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
    return res.blob();
  } catch (e: unknown) {
    const aborted =
      (e instanceof DOMException && e.name === "AbortError") ||
      (e instanceof Error && e.name === "AbortError");
    if (aborted) {
      throw new Error(
        `PDF request timed out after ${REQUEST_TIMEOUT_MS / 1000}s. Check that the API is running.`
      );
    }
    throw e;
  } finally {
    clearTimeout(timeoutId);
  }
}

export const api = {
  login: async (username: string, password: string) => {
    const r = await request<{ access_token: string; token_type: string }>(
      "/api/auth/login",
      {
        method: "POST",
        body: JSON.stringify({ username, password }),
        skipAuth: true,
      }
    );
    if (!setToken(r.access_token)) {
      throw new Error(
        "Could not save your session in the browser. Allow site storage (avoid strict private mode) or try another browser, then sign in again."
      );
    }
    await request<{ username: string }>("/api/auth/me", { method: "GET" });
    return r;
  },
  loginDefaults: () =>
    request<{ exposed: boolean; username: string; password: string }>(
      "/api/auth/login-defaults",
      { method: "GET", skipAuth: true }
    ),
  me: () =>
    request<{ username: string }>("/api/auth/me", { method: "GET" }),

  listAccounts: () => request<Account[]>("/api/accounts"),
  createAccount: (
    name: string,
    broker = "zerodha",
    opts?: { kiteApiKey?: string; kiteApiSecret?: string }
  ) => {
    const body: Record<string, string> = { name, broker };
    const k = opts?.kiteApiKey?.trim();
    const s = opts?.kiteApiSecret?.trim();
    if (k && s) {
      body.kite_api_key = k;
      body.kite_api_secret = s;
    }
    return request<Account>("/api/accounts", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  deleteAccount: (id: number) =>
    request<void>(`/api/accounts/${id}`, { method: "DELETE" }),

  watchlistLists: () => request<WatchlistListRead[]>("/api/watchlist/lists"),
  createWatchlistList: (name: string) =>
    request<WatchlistListRead>("/api/watchlist/lists", {
      method: "POST",
      body: JSON.stringify({ name }),
    }),
  renameWatchlistList: (id: number, name: string) =>
    request<WatchlistListRead>(`/api/watchlist/lists/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    }),
  deleteWatchlistList: (id: number) =>
    request<void>(`/api/watchlist/lists/${id}`, { method: "DELETE" }),

  watchlist: (listId?: number | null) => {
    const q =
      listId != null && Number.isFinite(listId)
        ? `?list_id=${encodeURIComponent(String(listId))}`
        : "";
    return request<WatchlistItemRead[]>(`/api/watchlist${q}`);
  },
  addWatchlistItem: (item: {
    symbol: string;
    companyName?: string | null;
    note?: string | null;
    listId?: number | null;
  }) => {
    const body: Record<string, unknown> = {
      symbol: item.symbol,
      company_name: item.companyName ?? null,
      note: item.note ?? null,
    };
    if (item.listId != null && Number.isFinite(item.listId)) {
      body.list_id = item.listId;
    }
    return request<WatchlistItemRead>("/api/watchlist/add", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  removeWatchlistItem: (symbol: string, listId?: number | null) => {
    const q =
      listId != null && Number.isFinite(listId)
        ? `?list_id=${encodeURIComponent(String(listId))}`
        : "";
    return request<void>(
      `/api/watchlist/remove/${encodeURIComponent(symbol)}${q}`,
      { method: "DELETE" }
    );
  },
  reorderWatchlist: (listId: number, symbols: string[]) =>
    request<WatchlistItemRead[]>("/api/watchlist/reorder", {
      method: "PUT",
      body: JSON.stringify({ list_id: listId, symbols }),
    }),
  updateWatchlistNote: (
    symbol: string,
    note: string | null,
    listId: number
  ) =>
    request<WatchlistItemRead>("/api/watchlist/note", {
      method: "PUT",
      body: JSON.stringify({ symbol, note, list_id: listId }),
    }),

  summary: (
    accounts: string,
    opts?: { refreshPrices?: boolean; riskRange?: string }
  ) => {
    const params = new URLSearchParams();
    params.set("accounts", accounts);
    if (opts?.refreshPrices) params.set("refresh_prices", "true");
    if (opts?.riskRange) params.set("risk_range", opts.riskRange);
    return request<PortfolioSummary>(
      `/api/portfolio/summary?${params.toString()}`
    );
  },
  performance: (accounts: string, range: string) =>
    request<PerformanceSeries>(
      `/api/portfolio/performance?accounts=${encodeURIComponent(
        accounts
      )}&range=${encodeURIComponent(range)}`
    ),
  portfolioDataHealth: (accounts: string, refresh = false) => {
    const params = new URLSearchParams();
    params.set("accounts", accounts);
    if (refresh) params.set("refresh", "true");
    return request<PortfolioDataHealth>(`/api/portfolio/data-health?${params.toString()}`);
  },
  basketPerformanceCached: (range: string, top_n: number, cadence = "W") => {
    const params = new URLSearchParams();
    params.set("range", range);
    params.set("top_n", String(top_n));
    params.set("cadence", cadence);
    return request<BasketPerformanceSeries>(
      `/api/baskets/performance?${params.toString()}`,
      { cache: "no-store" }
    );
  },
  triggerBasketRefresh: () =>
    request<{ status: string }>("/api/baskets/refresh", { method: "POST" }),
  basketRefreshStatus: () =>
    request<{ running: boolean }>("/api/baskets/refresh/status"),
  screenerStatus: () =>
    request<{ total_symbols: number; screener_enriched: number; screener_enabled: boolean; refreshed_at?: string | null }>("/api/screener/status"),
  screenerRefresh: () =>
    request<{ status: string; message: string }>("/api/screener/refresh", { method: "POST" }),
  basketDataHealth: (range = "3M", top_n = 7) => {
    const params = new URLSearchParams();
    params.set("range", range);
    params.set("top_n", String(top_n));
    return request<BasketDataHealth>(`/api/baskets/health?${params.toString()}`);
  },
  triggerSnapshot: (opts?: { backfillNav?: boolean }) => {
    const params = opts?.backfillNav ? "?backfill_nav=true" : "";
    return request<{ snapshots_written: number; nav_written: number; nav_backfilled?: number }>(
      `/api/portfolio/snapshot${params}`,
      {
        method: "POST",
      }
    );
  },
  reconcileNav: () =>
    request<{ status: string; nav_filled: number; holdings_seeded: number }>(
      "/api/portfolio/nav-reconcile",
      { method: "POST" }
    ),

  listTradePlans: (includeClosed = false) =>
    request<TradePlan[]>(
      `/api/trade-plans${includeClosed ? "?include_closed=true" : ""}`
    ),
  createTradePlan: (body: TradePlanCreate) =>
    request<TradePlan>("/api/trade-plans", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateTradePlan: (id: number, body: TradePlanUpdate) =>
    request<TradePlan>(`/api/trade-plans/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteTradePlan: (id: number) =>
    request<void>(`/api/trade-plans/${id}`, { method: "DELETE" }),

  portfolioOptimizerAnalysis: (accounts = "all") => {
    const params = new URLSearchParams();
    params.set("accounts", accounts);
    return request<PortfolioOptimizerAnalysis>(
      `/api/portfolio-optimizer/analysis?${params.toString()}`
    );
  },
  signalTrack: (currentOnly = false) =>
    request<SignalTrackRecord>(`/api/signal-track${currentOnly ? "?current_only=true" : ""}`),
  analystView: () => request<AnalystView>("/api/analyst-view"),
  stockFilings: (symbol: string) =>
    request<StockFilings>(`/api/filings/${encodeURIComponent(symbol)}`),
  refreshAnalystView: () => request<AnalystViewRefresh>("/api/analyst-view/refresh", { method: "POST" }),
  recordSignalsNow: () => request<{ scanner_new: number; holding_new: number; errors: string[] }>("/api/signal-track/record", { method: "POST" }),
  portfolioOptimizerSettings: (accounts = "all") => {
    const params = new URLSearchParams();
    params.set("accounts", accounts);
    return request<PortfolioOptimizerSettingsRead>(
      `/api/portfolio-optimizer/settings?${params.toString()}`
    );
  },
  updatePortfolioOptimizerSettings: (
    accounts: string,
    changes: { target_holdings?: number; max_position_pct?: number; reset_max_position_pct?: boolean },
  ) => {
    const params = new URLSearchParams();
    params.set("accounts", accounts);
    return request<PortfolioOptimizerSettingsRead>(
      `/api/portfolio-optimizer/settings?${params.toString()}`,
      {
        method: "PUT",
        body: JSON.stringify(changes),
      }
    );
  },

  /** Server-built PDF from `compute_summary` (ReportLab). */
  portfolioReportPdf: (
    accounts: string,
    opts?: { refreshPrices?: boolean }
  ) => {
    const params = new URLSearchParams();
    params.set("accounts", accounts);
    if (opts?.refreshPrices) params.set("refresh_prices", "true");
    return fetchBlob(`/api/portfolio/report/pdf?${params.toString()}`);
  },
  watchlistMetrics: async (
    symbols: string[],
    opts?: { refreshPrices?: boolean }
  ): Promise<WatchlistMetric[]> => {
    const uniq = [
      ...new Set(symbols.map((s) => s.trim().toUpperCase()).filter(Boolean)),
    ];
    if (uniq.length === 0) return [];
    const merged: WatchlistMetric[] = [];
    let hadFailedChunk = false;
    for (let i = 0; i < uniq.length; i += WATCHLIST_SYMBOLS_CHUNK) {
      const chunk = uniq.slice(i, i + WATCHLIST_SYMBOLS_CHUNK);
      const params = new URLSearchParams();
      params.set("symbols", chunk.join(","));
      if (opts?.refreshPrices) params.set("refresh_prices", "true");
      const url = `/api/portfolio/watchlist/metrics?${params.toString()}`;
      let part: WatchlistMetric[] | null = null;
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          part = await request<WatchlistMetric[]>(url, {
            timeoutMs: WATCHLIST_METRICS_TIMEOUT_MS,
          });
          break;
        } catch {
          if (attempt === 0) await delay(1200);
        }
      }
      if (part) merged.push(...part);
      else hadFailedChunk = true;
    }
    if (hadFailedChunk && merged.length === 0) {
      throw new Error(
        "Could not load watchlist metrics. The request timed out or failed — try refreshing or a smaller list."
      );
    }
    if (hadFailedChunk) {
      console.warn(
        "[api] watchlistMetrics: partial result — one or more symbol batches failed after retry."
      );
    }
    return merged;
  },
  deliveryMetrics: async (
    symbols: string[],
    opts?: { refresh?: boolean }
  ): Promise<DeliveryMetric[]> => {
    const uniq = [
      ...new Set(symbols.map((s) => s.trim().toUpperCase()).filter(Boolean)),
    ];
    if (uniq.length === 0) return [];
    const merged: DeliveryMetric[] = [];
    let hadFailedChunk = false;
    for (let i = 0; i < uniq.length; i += WATCHLIST_SYMBOLS_CHUNK) {
      const chunk = uniq.slice(i, i + WATCHLIST_SYMBOLS_CHUNK);
      const params = new URLSearchParams();
      params.set("symbols", chunk.join(","));
      if (opts?.refresh) params.set("refresh", "true");
      const url = `/api/portfolio/watchlist/delivery-data?${params.toString()}`;
      let part: DeliveryMetric[] | null = null;
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          part = await request<DeliveryMetric[]>(url, {
            timeoutMs: WATCHLIST_METRICS_TIMEOUT_MS,
          });
          break;
        } catch {
          if (attempt === 0) await delay(1200);
        }
      }
      if (part) merged.push(...part);
      else hadFailedChunk = true;
    }
    if (hadFailedChunk && merged.length === 0) {
      throw new Error(
        "Could not load delivery metrics. The request timed out or failed — try refreshing."
      );
    }
    if (hadFailedChunk) {
      console.warn(
        "[api] deliveryMetrics: partial result — one or more symbol batches failed after retry."
      );
    }
    return merged;
  },

  indices: (opts?: { refreshPrices?: boolean }) => {
    const q = opts?.refreshPrices ? "?refresh_prices=true" : "";
    return request<IndexTile[]>(`/api/indices${q}`);
  },
  indicesHistory: (range: string) =>
    request<IndexHistory[]>(
      `/api/indices/history?range=${encodeURIComponent(range)}`
    ),
  symbolSearch: (query: string, limit = 10) =>
    request<SymbolSearchResult[]>(
      `/api/symbols/search?q=${encodeURIComponent(query)}&limit=${limit}`
    ),
  shareholding: (symbol: string) =>
    request<ShareholdingResponse>(
      `/api/shareholding/${encodeURIComponent(symbol)}`
    ),
  shareholdingRefresh: (symbol: string) =>
    request<ShareholdingResponse>(
      `/api/shareholding/${encodeURIComponent(symbol)}/refresh`
    ),
  chartHistory: (symbol: string, range: ChartRange = "3M") =>
    request<ChartHistoryResponse>(
      `/api/chart/history/${encodeURIComponent(symbol)}?range=${range}`
    ),
  shareholdingFilings: (symbol: string, parseLatest = true) =>
    request<OfficialFilingsResponse>(
      `/api/shareholding/${encodeURIComponent(symbol)}/filings?parse_latest=${parseLatest}`
    ),
  mmi: () => request<Mmi>("/api/mmi"),

  kiteStatus: () => request<KiteStatus>("/api/kite/status"),
  /** Full-page redirect (must hit backend /api, not JSON). */
  kiteLoginUrl: (accountId: number) =>
    `${window.location.origin}/api/kite/login?account_id=${accountId}`,
  kiteSync: (accountId: number) =>
    request<KiteSyncResult>(`/api/kite/sync/${accountId}`, { method: "POST" }),
  kiteDisconnect: (accountId: number) =>
    request<{ ok: boolean }>(`/api/kite/disconnect/${accountId}`, { method: "POST" }),

  // ── IPO universe ────────────────────────────────────────────────────────
  ipoListings: (months = 12) =>
    request<IPOListing[]>(`/api/ipo/listings?months=${months}`),
  ipoRefresh: () =>
    request<{ status: string }>(`/api/ipo/refresh`, { method: "POST" }),

  // ── 100X Multibagger Research ───────────────────────────────────────────
  multibaggerScreen: (params: {
    mcap_min?: number;
    mcap_max?: number;
    min_sales_growth?: number;
    min_roce?: number;
    min_roe?: number;
    min_score?: number;
    fii_buying_only?: boolean;
    sector?: string;
    theme?: string;
    limit?: number;
  } = {}) => {
    const q = new URLSearchParams();
    if (params.mcap_min != null) q.set("mcap_min", String(params.mcap_min));
    if (params.mcap_max != null) q.set("mcap_max", String(params.mcap_max));
    if (params.min_sales_growth != null) q.set("min_sales_growth", String(params.min_sales_growth));
    if (params.min_roce != null) q.set("min_roce", String(params.min_roce));
    if (params.min_roe != null) q.set("min_roe", String(params.min_roe));
    if (params.min_score != null) q.set("min_score", String(params.min_score));
    if (params.fii_buying_only) q.set("fii_buying_only", "true");
    if (params.sector) q.set("sector", params.sector);
    if (params.theme) q.set("theme", params.theme);
    if (params.limit != null) q.set("limit", String(params.limit));
    const qs = q.toString();
    return request<MultibaggerScreenResult>(
      `/api/multibagger/screen${qs ? `?${qs}` : ""}`
    );
  },
  multibaggerUniverseStatus: () =>
    request<MultibaggerUniverseStatus & { refresh_running?: boolean }>("/api/multibagger/universe/status"),
  multibaggerUniverseRefresh: () =>
    request<{ status: string; message?: string }>("/api/multibagger/universe/refresh", { method: "POST" }),
  multibaggerResearchList: () =>
    request<MultibaggerResearchEntry[]>("/api/multibagger/research"),
  multibaggerResearchAdd: (body: {
    symbol: string;
    name?: string;
    sector?: string;
    theme?: string;
  }) =>
    request<{ id: number; symbol: string; status: string }>(
      "/api/multibagger/research",
      { method: "POST", body: JSON.stringify(body) }
    ),
  multibaggerResearchUpdate: (
    id: number,
    body: Partial<{
      name: string;
      sector: string;
      theme: string;
      notes_moat: string;
      notes_mgmt: string;
      notes_order_book: string;
      notes_capex: string;
      notes_risks: string;
      notes_industry_runway: string;
      notes_customer_concentration: string;
      export_revenue_pct: number;
      score_mgmt_execution: number;
      score_order_book: number;
      score_capex: number;
      score_moat: number;
      score_industry_tailwind: number;
    }>
  ) =>
    request<{ id: number; symbol: string; status: string }>(
      `/api/multibagger/research/${id}`,
      { method: "PUT", body: JSON.stringify(body) }
    ),
  multibaggerResearchDelete: (id: number) =>
    request<{ status: string }>(`/api/multibagger/research/${id}`, {
      method: "DELETE",
    }),
  multibaggerSnapshot: (
    id: number,
    body: {
      quarter_label?: string;
      notes?: string;
      score_mgmt_execution?: number;
      score_order_book?: number;
      score_capex?: number;
      score_moat?: number;
      score_industry_tailwind?: number;
    } = {}
  ) =>
    request<{
      id: number;
      quarter_label: string;
      multibagger_score: number;
      tier: string;
      status: string;
    }>(`/api/multibagger/research/${id}/snapshot`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  multibaggerHistory: (id: number) =>
    request<MultibaggerSnapshot[]>(`/api/multibagger/research/${id}/history`),
  multibaggerSuggestScores: (id: number) =>
    request<{
      symbol: string;
      source: string;
      data_available: boolean;
      pillars: Record<string, { score: number; reason: string }>;
    }>(`/api/multibagger/research/${id}/suggest-scores`),

  whatsChanged: (days = 30, symbols?: string[]) => {
    const params = new URLSearchParams();
    params.set("days", String(days));
    if (symbols?.length) params.set("symbols", symbols.join(","));
    return request<StockMetricChangesResponse>(
      `/api/stock/unified/changes/recent?${params.toString()}`
    );
  },

  tradebookSummary: (accounts = "all") =>
    request<TradebookSummary>(`/api/portfolio/tradebook/summary?accounts=${encodeURIComponent(accounts)}`),
  tradebookUpload: (accountId: number, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<TradebookUploadQueued>(`/api/portfolio/tradebook/upload?account_id=${accountId}`, {
      method: "POST",
      body: fd,
    });
  },
  tradebookRebuildStatus: () => request<TradebookRebuildStatus>("/api/portfolio/tradebook/rebuild-status"),
};
