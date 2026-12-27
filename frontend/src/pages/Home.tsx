import { useEffect, useLayoutEffect, useMemo, useState } from "react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  Camera,
  Info,
  Link2,
  RefreshCw,
  Wallet,
  X,
} from "lucide-react";
import clsx from "clsx";
import { api } from "@/api/client";
import { AccountSwitcher } from "@/components/AccountSwitcher";
import { AddAccountModal } from "@/components/AddAccountModal";
import { AppShell } from "@/components/AppShell";
import { DayPnlByStockModal } from "@/components/DayPnlByStockModal";
import { GlassModal } from "@/components/GlassModal";
import { HoldingsTable } from "@/components/HoldingsTable";
import { IndexDetailModal } from "@/components/IndexDetailModal";
import { IndexTile } from "@/components/IndexTile";
import { MmiDetailModal } from "@/components/MmiDetailModal";
import { MmiGauge } from "@/components/MmiGauge";
import {
  PerformanceChart,
  type Range,
} from "@/components/PerformanceChart";
import { TradebookUpload } from "@/components/TradebookUpload";
import { RegimeBadge } from "@/components/RegimeBadge";
import { HomeUpdatesCard } from "@/components/HomeUpdatesCard";
import { TelegramAlertsCard } from "@/components/TelegramAlertsCard";
import { KiteDialog } from "@/components/KiteDialog";
import { KiteSessionBanner } from "@/components/KiteSessionBanner";
import { KiteSwitchUserModal } from "@/components/KiteSwitchUserModal";
import { PortfolioKpiMetric } from "@/components/PortfolioKpiMetric";
import { APP_DISPLAY_NAME } from "@/lib/appName";
import { KITE_SYNC_COMPLETE_EVENT, PENDING_OPEN_KITE_DIALOG_KEY, type KiteSyncCompleteDetail } from "@/lib/kiteEvents";
import { clearKiteOAuthQueryParams, parseKiteOAuthError } from "@/lib/kiteLogin";
import { useKiteOAuthGate } from "@/lib/useKiteOAuthGate";
import { fmtInr, fmtNum, fmtPct, signClass } from "@/lib/format";

interface HomeProps {
  onSignOut: () => void;
  navigate: (path: string) => void;
  currentPath: string;
}

export function Home({ onSignOut, navigate, currentPath }: HomeProps) {
  const qc = useQueryClient();
  const [selection, setSelection] = useState<string>("all");
  const [range, setRange] = useState<Range>("3M");
  const [kiteDialogOpen, setKiteDialogOpen] = useState(false);
  const [addAccountOpen, setAddAccountOpen] = useState(false);
  const [addAccountDefaultName, setAddAccountDefaultName] = useState("");
  const [mmiOpen, setMmiOpen] = useState(false);
  const [selectedIndex, setSelectedIndex] = useState<
    import("@/types/api").IndexTile | null
  >(null);
  const [kiteBanner, setKiteBanner] = useState<string | null>(null);
  const [holdingsModalOpen, setHoldingsModalOpen] = useState(false);
  const [dayPnlModalOpen, setDayPnlModalOpen] = useState(false);
  const [pricesRefreshing, setPricesRefreshing] = useState(false);

  useLayoutEffect(() => {
    try {
      if (sessionStorage.getItem(PENDING_OPEN_KITE_DIALOG_KEY) === "1") {
        sessionStorage.removeItem(PENDING_OPEN_KITE_DIALOG_KEY);
        setKiteDialogOpen(true);
      }
    } catch {
      /* private mode / blocked */
    }
  }, []);

  useEffect(() => {
    function onKiteSyncDone(ev: Event) {
      const ce = ev as CustomEvent<KiteSyncCompleteDetail>;
      const d = ce.detail;
      if (d?.ok) {
        setKiteBanner(
          "Holdings and broker prices were updated from Kite after login."
        );
      } else if (d && !d.ok) {
        setKiteBanner(d.message);
      }
    }
    window.addEventListener(KITE_SYNC_COMPLETE_EVENT, onKiteSyncDone);
    return () =>
      window.removeEventListener(KITE_SYNC_COMPLETE_EVENT, onKiteSyncDone);
  }, []);

  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    if (p.get("kite") === "ok") {
      setKiteBanner(
        "Kite session saved; syncing holdings…"
      );
      window.history.replaceState(
        {},
        document.title,
        window.location.pathname + window.location.hash
      );
    } else if (p.get("kite") === "error") {
      setKiteBanner(
        parseKiteOAuthError() ??
          "Kite login was cancelled or failed. Check backend logs and KITE_REDIRECT_URL."
      );
      clearKiteOAuthQueryParams();
    }
  }, []);

  const accountsQ = useQuery({
    queryKey: ["accounts"],
    queryFn: api.listAccounts,
    refetchInterval: 60_000,
  });

  const summaryQ = useQuery({
    queryKey: ["summary", selection, range],
    queryFn: () => api.summary(selection, { riskRange: range }),
    enabled: (accountsQ.data?.length ?? 0) > 0,
    refetchInterval: 60_000,
    staleTime: 0,
  });

  const performanceQ = useQuery({
    queryKey: ["performance", selection, range],
    queryFn: () => api.performance(selection, range),
    enabled: (accountsQ.data?.length ?? 0) > 0,
    staleTime: 5 * 60_000,
    gcTime: 30 * 60_000,
    // Keep showing the previous timeframe's data while the new one loads so the
    // chart never blanks out when the user switches 1M → 3M → 6M etc.
    placeholderData: keepPreviousData,
  });

  const indicesQ = useQuery({
    queryKey: ["indices"],
    queryFn: () => api.indices(),
    refetchInterval: 60_000,
  });

  const mmiQ = useQuery({
    queryKey: ["mmi"],
    queryFn: api.mmi,
    refetchInterval: 15 * 60 * 1000,
  });

  const kiteStatusQ = useQuery({
    queryKey: ["kiteStatus"],
    queryFn: api.kiteStatus,
    staleTime: 60_000,
  });

  const deleteAccountM = useMutation({
    mutationFn: (id: number) => api.deleteAccount(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["summary"] });
      qc.invalidateQueries({ queryKey: ["performance"] });
    },
  });

  const snapshotM = useMutation({
    mutationFn: () => api.triggerSnapshot(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["performance", selection, range] });
    },
  });

  const accounts = accountsQ.data ?? [];
  const { requestLogin, cancelLogin, confirmLogin, switchPending } =
    useKiteOAuthGate(accounts);

  const createAccountM = useMutation({
    mutationFn: (vars: {
      name: string;
      connectKite: boolean;
      kiteApiKey?: string;
      kiteApiSecret?: string;
    }) =>
      api
        .createAccount(vars.name, "zerodha", {
          kiteApiKey: vars.kiteApiKey,
          kiteApiSecret: vars.kiteApiSecret,
        })
        .then((account) => ({ account, connectKite: vars.connectKite })),
    onSuccess: async ({ account, connectKite }) => {
      setAddAccountOpen(false);
      await qc.invalidateQueries({ queryKey: ["accounts"] });
      if (!connectKite) return;
      if (account.kite_app_ready) {
        requestLogin(account.id, account.name);
      }
    },
  });

  const existingAccountNames = useMemo(
    () => accounts.map((a) => a.name),
    [accounts]
  );
  const summary = summaryQ.data;
  const indices = indicesQ.data ?? [];

  const hasAccounts = accounts.length > 0;
  const hasHoldings = (summary?.holdings.length ?? 0) > 0;

  const kiteToolbarAttention = useMemo(() => {
    if (!accounts.length) return null;
    if (accounts.some((a) => a.kite_connected && a.kite_session_status === "expired")) {
      return "expired" as const;
    }
    if (
      accounts.some(
        (a) =>
          a.kite_connected && a.kite_app_ready && !a.kite_last_sync_at
      )
    ) {
      return "nosync" as const;
    }
    return null;
  }, [accounts]);

  async function refreshAll() {
    setPricesRefreshing(true);
    try {
      const [sum, idx] = await Promise.all([
        api.summary(selection, { refreshPrices: true, riskRange: range }),
        api.indices({ refreshPrices: true }),
      ]);
      qc.setQueryData(["summary", selection, range], sum);
      qc.setQueryData(["indices"], idx);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["performance"] }),
        qc.invalidateQueries({ queryKey: ["mmi"] }),
      ]);
    } catch {
      qc.invalidateQueries({ queryKey: ["summary"] });
      qc.invalidateQueries({ queryKey: ["indices"] });
      qc.invalidateQueries({ queryKey: ["performance"] });
      qc.invalidateQueries({ queryKey: ["mmi"] });
    } finally {
      setPricesRefreshing(false);
    }
  }

  const toolbar = hasAccounts ? (
    <>
      <AccountSwitcher
        accounts={accounts}
        selection={selection}
        onSelectionChange={setSelection}
        onOpenAddAccount={() => {
          setAddAccountDefaultName("");
          setAddAccountOpen(true);
        }}
        onDelete={(id) => deleteAccountM.mutate(id)}
      />
      <button
        type="button"
        onClick={() => setKiteDialogOpen(true)}
        className={clsx(
          "btn-ghost rounded-full text-xs relative",
          kiteToolbarAttention === "expired" &&
            "ring-1 ring-amber-500/55 rounded-full"
        )}
        disabled={!hasAccounts}
        title={
          !hasAccounts
            ? "Add an account first"
            : kiteToolbarAttention === "expired"
              ? "Kite session expired — click to reconnect"
              : kiteToolbarAttention === "nosync"
                ? "Run Sync from Kite for at least one account"
                : "Kite: connect and sync"
        }
      >
        <Link2 size={14} /> Kite
        {kiteToolbarAttention === "expired" ? (
          <span
            className="absolute -top-0.5 -right-1 w-2 h-2 rounded-full bg-amber-500"
            aria-hidden
          />
        ) : null}
      </button>
      <button
        type="button"
        onClick={() => snapshotM.mutate()}
        className="btn-ghost rounded-full text-xs"
        disabled={!hasHoldings || snapshotM.isPending}
        title="Save today's EOD snapshot + daily performance NAV (same as 4pm IST job)"
      >
        <Camera size={14} /> {snapshotM.isPending ? "Saving…" : "Snapshot"}
      </button>
      <button
        type="button"
        onClick={() => void refreshAll()}
        className={clsx("btn-ghost rounded-full text-xs", pricesRefreshing && "pointer-events-none opacity-75")}
        disabled={pricesRefreshing}
        aria-label="Refresh prices"
        title="Fetch fresh prices from Yahoo (bypasses cache). Per-stock MTM still prefers Zerodha after Sync from Kite; sync again for broker-timed LTP."
      >
        <RefreshCw
          size={14}
          className={clsx(pricesRefreshing && "animate-spin")}
        />
      </button>
    </>
  ) : null;

  const banner =
    kiteBanner || accounts.length > 0 ? (
      <div className="flex flex-col">
        {accounts.length > 0 ? (
          <KiteSessionBanner
            accounts={accounts}
            onOpenKite={() => setKiteDialogOpen(true)}
          />
        ) : null}
        {kiteBanner ? (
          <div className="theme-morph-fast border-b border-line bg-brand/5 px-4 sm:px-6 py-2 text-sm text-fg/90 flex items-center justify-between max-w-[1800px] mx-auto w-full">
            <span>{kiteBanner}</span>
            <button
              type="button"
              className="text-muted hover:text-fg"
              onClick={() => setKiteBanner(null)}
            >
              Dismiss
            </button>
          </div>
        ) : null}
      </div>
    ) : null;

  return (
    <AppShell
      currentPath={currentPath}
      onNavigate={navigate}
      onSignOut={onSignOut}
      toolbar={toolbar}
      banner={banner}
    >
      <main className="w-full min-w-0 max-w-[1800px] mx-auto px-4 sm:px-6 pt-4 pb-8 space-y-6 flex-1">
        {!hasAccounts ? (
          <EmptyState
            onGetStarted={() => {
              setAddAccountDefaultName("Primary");
              setAddAccountOpen(true);
            }}
            pending={createAccountM.isPending}
          />
        ) : (
          <>
            {/* Band 1: Portfolio headline + Market pulse */}
            <section className="glass-card p-5 sm:p-6 space-y-5">
              <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 sm:gap-3 flex-1 min-w-0">
                  <div className="glass-well px-3.5 py-2.5">
                    <div className="kpi-label">Portfolio value</div>
                    <div className="text-xl sm:text-2xl font-semibold tabular-nums tracking-tight mt-0.5 text-fg">
                      {summary ? fmtInr(summary.current_value) : "—"}
                    </div>
                  </div>
                  <div className="glass-well px-3.5 py-2.5">
                    <div className="kpi-label">Day P&amp;L</div>
                    <div
                      className={clsx(
                        "text-xl sm:text-2xl font-semibold tabular-nums tracking-tight mt-0.5",
                        summary ? signClass(summary.day_pnl) : "text-fg"
                      )}
                    >
                      {summary ? fmtInr(summary.day_pnl) : "—"}
                    </div>
                    {summary ? (
                      <div className={clsx("text-xs tabular-nums", signClass(summary.day_pnl))}>
                        {fmtPct(summary.day_pnl_pct)}
                      </div>
                    ) : null}
                  </div>
                  <div className="glass-well px-3.5 py-2.5">
                    <div className="kpi-label">Total P&amp;L</div>
                    <div
                      className={clsx(
                        "text-xl sm:text-2xl font-semibold tabular-nums tracking-tight mt-0.5",
                        summary ? signClass(summary.total_pnl) : "text-fg"
                      )}
                    >
                      {summary ? fmtInr(summary.total_pnl) : "—"}
                    </div>
                    {summary ? (
                      <div className={clsx("text-xs tabular-nums", signClass(summary.total_pnl))}>
                        {fmtPct(summary.total_pnl_pct)}
                      </div>
                    ) : null}
                  </div>
                  <div className="glass-well px-3.5 py-2.5">
                    <div className="kpi-label">Invested</div>
                    <div className="text-xl sm:text-2xl font-semibold tabular-nums tracking-tight mt-0.5 text-fg">
                      {summary ? fmtInr(summary.invested) : "—"}
                    </div>
                    {summary ? (
                      <div className="text-xs text-muted tabular-nums">
                        {summary.holdings.length} holding{summary.holdings.length === 1 ? "" : "s"}
                      </div>
                    ) : null}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  <button
                    type="button"
                    className="btn-primary btn-sm rounded-full"
                    onClick={() => navigate("/portfolio")}
                  >
                    Open portfolio
                  </button>
                  {hasHoldings ? (
                    <>
                      <button
                        type="button"
                        className="btn-ghost btn-sm rounded-full"
                        onClick={() => setHoldingsModalOpen(true)}
                      >
                        Holdings table
                      </button>
                      <button
                        type="button"
                        className="btn-ghost btn-sm rounded-full"
                        onClick={() => setDayPnlModalOpen(true)}
                      >
                        Day P&amp;L by stock
                      </button>
                    </>
                  ) : null}
                </div>
              </div>

              <div className="border-t border-line pt-4">
                <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
                  <div className="flex items-center gap-2.5">
                    <span className="kpi-label">Major indices &amp; market mood</span>
                    <RegimeBadge />
                  </div>
                  <span className="hidden sm:inline text-[11px] text-muted">
                    Tap an index for trend history
                  </span>
                </div>
                <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_260px] gap-3 xl:items-stretch">
                  <div className="flex gap-2.5 overflow-x-auto pb-1 -mx-1 px-1 snap-x snap-mandatory sm:grid sm:grid-cols-3 sm:overflow-visible sm:mx-0 sm:px-0 sm:snap-none lg:grid-cols-5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
                    {indicesQ.isLoading && indices.length === 0 ? (
                      Array.from({ length: 5 }).map((_, i) => (
                        <div
                          key={i}
                          className="min-w-[152px] shrink-0 sm:min-w-0 h-[86px] glass-well skeleton"
                        />
                      ))
                    ) : indices.length === 0 ? (
                      <div className="col-span-full text-sm text-muted min-w-full py-4">
                        Index data unavailable right now.
                      </div>
                    ) : (
                      indices.map((t) => (
                        <div
                          key={t.symbol}
                          className="min-w-[152px] shrink-0 snap-start sm:min-w-0"
                        >
                          <IndexTile tile={t} onClick={setSelectedIndex} />
                        </div>
                      ))
                    )}
                  </div>
                  <div className="flex min-w-0 items-stretch">
                    <MmiGauge
                      mmi={mmiQ.data}
                      loading={mmiQ.isLoading}
                      onClick={() => setMmiOpen(true)}
                    />
                  </div>
                </div>
              </div>
            </section>

            {/* Band 2: Performance chart (2/3) + Core KPIs (1/3) */}
            <section className="grid grid-cols-1 lg:grid-cols-3 gap-4 lg:items-stretch">
              <div className="lg:col-span-2 min-h-[360px] min-w-0">
                <PerformanceChart
                  data={performanceQ.data}
                  loading={performanceQ.isLoading}
                  range={range}
                  onRangeChange={setRange}
                />
              </div>
              <div className="glass-card p-4 sm:p-5 min-w-0 h-full flex flex-col gap-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="kpi-label">Portfolio KPIs (weighted)</div>
                  <span
                    className="text-muted cursor-help"
                    title={`Hover a KPI for details. Fundamentals are weighted by current value. Beta, Jensen alpha, Sharpe and max drawdown use stored EOD returns vs NIFTY 50 from ${summary?.risk_metrics_days != null ? `${summary.risk_metrics_days} session(s)` : "daily NAV"}${summary?.risk_metrics_reliable === false && (summary?.risk_metrics_days ?? 0) > 0 ? " (early estimate; needs ~20+ sessions)" : ""}.`}
                    aria-label="KPI notes"
                  >
                    <Info size={14} />
                  </span>
                </div>

                {/* Fundamentals — 4-column row (1 part of vertical flex height) */}
                <div className="flex-[1] flex flex-col gap-1.5 min-h-0">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-muted shrink-0">
                    Fundamentals
                  </div>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 flex-1">
                    <PortfolioKpiMetric
                      id="pe"
                      name="PE"
                      value={fmtNum(summary?.weighted_pe)}
                      summary={summary}
                      range={range}
                      compact
                    />
                    <PortfolioKpiMetric
                      id="peg"
                      name="PEG"
                      value={fmtNum(summary?.weighted_peg)}
                      summary={summary}
                      range={range}
                      compact
                    />
                    <PortfolioKpiMetric
                      id="roe"
                      name="ROE"
                      value={fmtWeightedPct(summary?.weighted_roe)}
                      summary={summary}
                      range={range}
                      compact
                    />
                    <PortfolioKpiMetric
                      id="roce"
                      name="ROCE"
                      value={fmtWeightedPct(summary?.weighted_roce)}
                      summary={summary}
                      range={range}
                      compact
                    />
                  </div>
                </div>

                {/* Risk & Return — 3×3 grid (3 parts of vertical flex height -> all 4 rows equal height!) */}
                <div className="flex-[3] flex flex-col gap-1.5 pt-2 border-t border-line min-h-0">
                  <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-muted shrink-0">
                    <span>Risk &amp; Return · {range}</span>
                    {summary?.risk_metrics_reliable === false &&
                    (summary?.risk_metrics_days ?? 0) > 0 ? (
                      <span className="font-normal normal-case tracking-normal text-amber-700 dark:text-amber-300">
                        {summary.risk_metrics_days}d · early estimate
                      </span>
                    ) : null}
                  </div>
                  <div className="grid grid-cols-2 sm:grid-cols-3 sm:grid-rows-3 gap-2 flex-1">
                    <PortfolioKpiMetric
                      id="sharpe"
                      name="Sharpe"
                      value={fmtNum(summary?.sharpe_ratio, 2)}
                      summary={summary}
                      range={range}
                      compact
                    />
                    <PortfolioKpiMetric
                      id="sortino"
                      name="Sortino"
                      value={fmtNum(summary?.sortino_ratio, 2)}
                      summary={summary}
                      range={range}
                      compact
                    />
                    <PortfolioKpiMetric
                      id="jensen_alpha"
                      name="Jensen α"
                      value={fmtSignedPct(summary?.jensen_alpha_pct)}
                      summary={summary}
                      range={range}
                      compact
                    />
                    <PortfolioKpiMetric
                      id="portfolio_beta"
                      name="Portfolio β"
                      value={fmtNum(summary?.portfolio_beta, 2)}
                      summary={summary}
                      range={range}
                      compact
                    />
                    <PortfolioKpiMetric
                      id="avg_beta"
                      name="Avg Stock β"
                      value={fmtNum(summary?.weighted_beta, 2)}
                      summary={summary}
                      range={range}
                      compact
                    />
                    <PortfolioKpiMetric
                      id="max_dd"
                      name="Max DD"
                      value={fmtSignedPct(summary?.max_drawdown_pct)}
                      summary={summary}
                      range={range}
                      compact
                    />
                    <PortfolioKpiMetric
                      id="treynor"
                      name="Treynor"
                      value={fmtSignedPct(summary?.treynor_ratio_pct)}
                      summary={summary}
                      range={range}
                      compact
                    />
                    <PortfolioKpiMetric
                      id="calmar"
                      name="Calmar"
                      value={fmtNum(summary?.calmar_ratio, 2)}
                      summary={summary}
                      range={range}
                      compact
                    />
                    <PortfolioKpiMetric
                      id="capture"
                      name="Capture ↑/↓"
                      value={fmtCapture(
                        summary?.upside_capture_pct,
                        summary?.downside_capture_pct
                      )}
                      summary={summary}
                      range={range}
                      compact
                    />
                  </div>
                </div>

                <div className="pt-2 border-t border-line flex items-center justify-between text-[11px] text-muted">
                  <span>Hover any tile for formula &amp; details</span>
                  <span className="tabular-nums">13 ratios</span>
                </div>
              </div>
            </section>

            {/* Band 3: one tabbed Updates card (alerts · movers · after results) */}
            <HomeUpdatesCard accounts={selection} />

            {/* Band 4: Lifetime FIFO ledger strip + quiet Telegram footer */}
            <div className="space-y-3">
              <TradebookUpload accounts={accounts} selection={selection} />
              <TelegramAlertsCard />
            </div>

            {(summary?.unmatched_symbols.length ?? 0) > 0 ? (
              <div className="glass-card p-3.5 text-xs border-l-4 border-l-amber-500 text-amber-800 dark:text-amber-200">
                Could not fetch live data for: {summary!.unmatched_symbols.join(", ")}.
                These may be newly-listed, delisted, or need a different Yahoo
                ticker. Their values are excluded from totals and weighted KPIs.
              </div>
            ) : null}

          </>
        )}
      </main>

      <AddAccountModal
        open={addAccountOpen}
        onClose={() => {
          createAccountM.reset();
          setAddAccountOpen(false);
        }}
        serverKiteEnvConfigured={Boolean(kiteStatusQ.data?.configured)}
        isPending={createAccountM.isPending}
        defaultName={addAccountDefaultName}
        title={addAccountDefaultName === "Primary" ? "Welcome" : "Add account"}
        submitLabel={
          addAccountDefaultName === "Primary" ? "Create 'Primary' account" : "Create account"
        }
        existingAccountNames={existingAccountNames}
        hasLinkedKiteAccounts={accounts.some((a) => a.kite_connected)}
        submitError={
          createAccountM.isError && createAccountM.error instanceof Error
            ? createAccountM.error.message
            : null
        }
        onDismissApiError={() => createAccountM.reset()}
        onSubmit={(v) => {
          createAccountM.mutate({
            name: v.name,
            connectKite: v.connectKite,
            kiteApiKey: v.kiteApiKey,
            kiteApiSecret: v.kiteApiSecret,
          });
        }}
      />

      <KiteSwitchUserModal
        open={switchPending != null}
        targetAccountName={switchPending?.accountName ?? ""}
        linkedAccounts={switchPending?.linked ?? []}
        onCancel={cancelLogin}
        onContinue={confirmLogin}
      />

      <KiteDialog
        accounts={accounts}
        open={kiteDialogOpen}
        onClose={() => setKiteDialogOpen(false)}
        onDataChanged={() => {
          qc.invalidateQueries({ queryKey: ["accounts"] });
          qc.invalidateQueries({ queryKey: ["kiteStatus"] });
          qc.invalidateQueries({ queryKey: ["summary"] });
          qc.invalidateQueries({ queryKey: ["performance"] });
        }}
      />

      <MmiDetailModal
        mmi={mmiQ.data}
        open={mmiOpen}
        onClose={() => setMmiOpen(false)}
      />

      <IndexDetailModal
        tile={selectedIndex}
        open={selectedIndex !== null}
        onClose={() => setSelectedIndex(null)}
      />

      <DayPnlByStockModal
        open={dayPnlModalOpen}
        onClose={() => setDayPnlModalOpen(false)}
        holdings={summary?.holdings ?? []}
        asOf={summary?.as_of ?? null}
      />

      <GlassModal
        open={holdingsModalOpen}
        onClose={() => setHoldingsModalOpen(false)}
        scrollable={false}
        labelledBy="holdings-modal-title"
        panelClassName="max-w-5xl max-h-[min(90dvh,900px)]"
      >
        <div className="flex items-start justify-between gap-3 p-4 sm:px-5 border-b border-line shrink-0">
          <div>
            <h2 id="holdings-modal-title" className="text-lg font-semibold pr-2">
              Holdings
            </h2>
            <p className="text-xs text-muted mt-0.5">
              Same scope as the Summary filter · sort columns from the header row
            </p>
          </div>
          <button
            type="button"
            onClick={() => setHoldingsModalOpen(false)}
            className="text-muted hover:text-fg shrink-0 p-1 rounded-md hover:bg-hover inline-flex items-center justify-center min-h-[44px] min-w-[44px] -m-2 sm:m-0 sm:min-h-0 sm:min-w-0"
            aria-label="Close"
          >
            <X size={20} />
          </button>
        </div>
        <div className="overflow-y-auto p-4 sm:p-5 min-h-0 flex-1">
          <HoldingsTable
            holdings={summary?.holdings ?? []}
            embedded
            onKiteClick={() => {
              setHoldingsModalOpen(false);
              setKiteDialogOpen(true);
            }}
          />
        </div>
      </GlassModal>
    </AppShell>
  );
}

function fmtWeightedPct(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return `${fmtNum(v, 1)}%`;
}

function fmtSignedPct(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  const sign = v > 0 ? "+" : "";
  return `${sign}${fmtNum(v, 2)}%`;
}

function fmtCapture(
  up: number | null | undefined,
  down: number | null | undefined
): string {
  const u = up != null && !Number.isNaN(up) ? `${Math.round(up)}%` : "—";
  const d = down != null && !Number.isNaN(down) ? `${Math.round(down)}%` : "—";
  if (u === "—" && d === "—") return "—";
  return `${u} / ${d}`;
}

function EmptyState({
  onGetStarted,
  pending,
}: {
  onGetStarted: () => void;
  pending: boolean;
}) {
  return (
    <div className="glass-card p-10 text-center max-w-xl mx-auto mt-10">
      <div className="w-12 h-12 mx-auto rounded-xl bg-brand/20 text-brand flex items-center justify-center">
        <Wallet size={22} />
      </div>
      <h2 className="mt-4 text-xl font-semibold">Welcome to {APP_DISPLAY_NAME}</h2>
      <p className="mt-2 text-sm text-muted max-w-md mx-auto">
        Create your first portfolio account. You can paste a{" "}
        <a
          className="text-brand hover:underline"
          href="https://developers.kite.trade/"
          target="_blank"
          rel="noreferrer"
        >
          Kite
        </a>{" "}
        API key and secret in the form (or set them once in the server{" "}
        <code className="text-fg/90">.env</code> for all accounts), then
        sign in to Zerodha to sync holdings.
      </p>
      <div className="mt-6 flex justify-center">
        <button
          onClick={onGetStarted}
          disabled={pending}
          className="btn-primary disabled:opacity-50"
        >
          {pending ? "Please wait…" : "Get started — add account"}
        </button>
      </div>
    </div>
  );
}
