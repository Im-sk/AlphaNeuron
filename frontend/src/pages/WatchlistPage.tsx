import { useLayoutEffect, useMemo, useState } from "react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  Camera,
  FileDown,
  ImageIcon,
  Link2,
  Loader2,
  PieChart,
  RefreshCw,
  Table2,
  TrendingDown,
  TrendingUp,
  Wallet,
} from "lucide-react";
import clsx from "clsx";
import { api } from "@/api/client";
import { downloadPortfolioReportPdfFromDom } from "@/lib/generatePortfolioReportPdf";
import { AccountSwitcher } from "@/components/AccountSwitcher";
import { AddAccountModal } from "@/components/AddAccountModal";
import { AppShell } from "@/components/AppShell";
import { IndexDetailModal } from "@/components/IndexDetailModal";
import { KpiCard } from "@/components/KpiCard";
import { KiteDialog } from "@/components/KiteDialog";
import { KiteSessionBanner } from "@/components/KiteSessionBanner";
import { KiteSwitchUserModal } from "@/components/KiteSwitchUserModal";
import { LifecycleScatter } from "@/components/LifecycleScatter";
import { RelativeStrengthHeatmap } from "@/components/RelativeStrengthHeatmap";
import { SectorDonut } from "@/components/SectorDonut";
import { SegmentedControl } from "@/components/SegmentedControl";
import { StockDeepDiveModal } from "@/components/StockDeepDiveModal";
import { WatchlistHoldingsTable } from "@/components/WatchlistHoldingsTable";
import { CustomWatchlistPanel } from "@/components/CustomWatchlistPanel";
import { ShareholdingPanel } from "@/components/ShareholdingPanel";
import {
  DEFAULT_SUB,
  labelForSub,
  WatchlistSectionNav,
  type WatchlistSection,
} from "@/components/WatchlistSectionNav";
import { PortfolioReportPanels } from "@/components/PortfolioReportPanels";
import { PortfolioFundamentalsPanel } from "@/components/PortfolioFundamentalsPanel";
import type { IndexTile as IndexTileT } from "@/types/api";
import { fmtInr, fmtNum, fmtPct, signClass } from "@/lib/format";
import { dayMovementFromDelta } from "@/lib/dayMovement";
import {
  PENDING_OPEN_KITE_DIALOG_KEY,
} from "@/lib/kiteEvents";
import { useKiteOAuthGate } from "@/lib/useKiteOAuthGate";
import { useWatchlistMetrics } from "@/hooks/useWatchlistMetrics";

type MainTab = "details" | "breakdown";

interface Props {
  onSignOut: () => void;
  navigate: (path: string) => void;
  currentPath: string;
}

const BREADCRUMB_SECTION: Record<WatchlistSection, string> = {
  report: "Report",
  portfolio: "",
  watchlist: "",
  technicals: "Technicals",
  fundamentals: "Fundamentals",
  shareholding: "Shareholding",
};

export function WatchlistPage({ onSignOut, navigate, currentPath }: Props) {
  const qc = useQueryClient();
  const [selection, setSelection] = useState<string>("all");
  const [mainTab, setMainTab] = useState<MainTab>("details");
  const [section, setSection] = useState<WatchlistSection>("portfolio");
  const [subId, setSubId] = useState<string>("");
  const [kiteDialogOpen, setKiteDialogOpen] = useState(false);
  const [addAccountOpen, setAddAccountOpen] = useState(false);
  const [addAccountDefaultName, setAddAccountDefaultName] = useState("");
  const [selectedIndex, setSelectedIndex] = useState<IndexTileT | null>(null);
  const [deepDiveSymbol, setDeepDiveSymbol] = useState<string | null>(null);
  const [pricesRefreshing, setPricesRefreshing] = useState(false);
  const [screenerRefreshing, setScreenerRefreshing] = useState(false);
  const [pdfBusy, setPdfBusy] = useState<null | "dom" | "server">(null);

  useLayoutEffect(() => {
    try {
      if (sessionStorage.getItem(PENDING_OPEN_KITE_DIALOG_KEY) === "1") {
        sessionStorage.removeItem(PENDING_OPEN_KITE_DIALOG_KEY);
        setKiteDialogOpen(true);
      }
    } catch {
      /* ignore */
    }
  }, []);

  const accountsQ = useQuery({
    queryKey: ["accounts"],
    queryFn: api.listAccounts,
    refetchInterval: 60_000,
  });

  const summaryQ = useQuery({
    queryKey: ["summary", selection],
    queryFn: () => api.summary(selection),
    enabled: (accountsQ.data?.length ?? 0) > 0,
    refetchInterval: 60_000,
  });

  const indicesQ = useQuery({
    queryKey: ["indices"],
    queryFn: () => api.indices(),
    refetchInterval: 60_000,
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

  const holdingSymbols = useMemo(
    () => (summary?.holdings ?? []).map((row) => row.symbol),
    [summary?.holdings]
  );
  const holdingSymbolsKey = useMemo(
    () => holdingSymbols.join(","),
    [holdingSymbols]
  );
  const holdingSymbolSet = useMemo(
    () => new Set(holdingSymbols.map((s) => s.toUpperCase())),
    [holdingSymbols]
  );
  const holdingSectorBySymbol = useMemo(() => {
    const map: Record<string, string> = {};
    for (const h of summary?.holdings ?? []) {
      if (h.sector) {
        map[h.symbol.toUpperCase()] = h.sector;
      }
    }
    return map;
  }, [summary?.holdings]);

  const holdingMetricsQ = useWatchlistMetrics(["holdings-metrics", holdingSymbolsKey], holdingSymbols, {
    enabled:
      section === "portfolio" &&
      mainTab === "details" &&
      holdingSymbols.length > 0,
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });

  const holdingMetrics = useMemo(
    () =>
      (holdingMetricsQ.data ?? []).filter((m) =>
        holdingSymbolSet.has(m.symbol.toUpperCase())
      ),
    [holdingMetricsQ.data, holdingSymbolSet]
  );

  const nifty = useMemo(
    () => indices.find((t) => t.symbol === "^NSEI") ?? indices[0],
    [indices]
  );

  const hasAccounts = accounts.length > 0;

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

  const dayPnlIcon = useMemo(() => {
    const v = summary?.day_pnl ?? 0;
    return v >= 0 ? <TrendingUp size={18} /> : <TrendingDown size={18} />;
  }, [summary?.day_pnl]);

  async function onPdfFromScreenshot() {
    setPdfBusy("dom");
    try {
      await downloadPortfolioReportPdfFromDom();
    } catch (e) {
      window.alert(e instanceof Error ? e.message : "Could not create PDF");
    } finally {
      setPdfBusy(null);
    }
  }

  async function onPdfFromServer() {
    setPdfBusy("server");
    try {
      const blob = await api.portfolioReportPdf(selection);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `alphaneuron-portfolio-${new Date().toISOString().slice(0, 10)}.pdf`;
      a.rel = "noopener";
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      window.alert(e instanceof Error ? e.message : "Could not download PDF");
    } finally {
      setPdfBusy(null);
    }
  }

  async function refreshData() {
    setPricesRefreshing(true);
    try {
      const [sum, idx] = await Promise.all([
        api.summary(selection, { refreshPrices: true }),
        api.indices({ refreshPrices: true }),
      ]);
      qc.setQueryData(["summary", selection], sum);
      qc.setQueryData(["indices"], idx);
    } catch {
      qc.invalidateQueries({ queryKey: ["summary"] });
      qc.invalidateQueries({ queryKey: ["indices"] });
    } finally {
      setPricesRefreshing(false);
    }
  }

  function onSectionSelect(s: WatchlistSection, sub: string) {
    setSection(s);
    setSubId(sub);
  }

  const portfolioMain = useMemo(() => {
    const h = summary?.holdings ?? [];
    if (section === "report") {
      const reportSub = subId || DEFAULT_SUB.report;
      return (
        <div id="portfolio-report-print-root" className="space-y-4">
          <PortfolioReportPanels subId={reportSub} summary={summary} accounts={selection} />
        </div>
      );
    }
    if (section === "portfolio") {
      if (mainTab === "breakdown") {
        return (
          <SectorDonut sectors={summary?.sector_breakdown ?? []} />
        );
      }
      return (
        <div className="space-y-5">
          <WatchlistHoldingsTable
            holdings={h}
            category="portfolio"
            tableTitle="Holdings detail"
          />
          {holdingSymbols.length > 0 ? (
            holdingMetricsQ.isLoading && holdingMetrics.length === 0 ? (
              <div className="card p-4 text-xs text-muted flex items-center gap-2">
                <Loader2
                  size={14}
                  className="animate-spin shrink-0"
                  aria-hidden
                />
                <span>
                  Loading holdings relative strength &amp; lifecycle map…
                </span>
              </div>
            ) : holdingMetrics.length > 0 ? (
              <>
                <RelativeStrengthHeatmap
                  metrics={holdingMetrics}
                  sectorBySymbol={
                    Object.keys(holdingSectorBySymbol).length > 0
                      ? holdingSectorBySymbol
                      : undefined
                  }
                  groupBySector={false}
                  title="Holdings relative strength"
                  subtitle="Ranked strongest to weakest across your current holdings · click any stock for deep dive"
                  onSelectSymbol={setDeepDiveSymbol}
                />
                <LifecycleScatter
                  metrics={holdingMetrics}
                  title="Holdings lifecycle map"
                  subtitle="Expectations vs acceleration — each dot is a stock you currently hold, colored by phase."
                  onSelectSymbol={setDeepDiveSymbol}
                  height={340}
                />
              </>
            ) : null
          ) : null}
        </div>
      );
    }
    if (section === "watchlist") {
      return <CustomWatchlistPanel holdings={h} />;
    }

    if (section === "technicals") {
      if (subId === "price-charts") {
        return (
          <WatchlistTradingViewLinks symbols={h.map((row) => row.symbol)} />
        );
      }
      return (
        <WatchlistHoldingsTable
          holdings={h}
          category="technicals"
          tableTitle="Technicals"
        />
      );
    }

    if (section === "fundamentals") {
      if (subId === "portfolio-agg") {
        return <PortfolioFundamentalsPanel accounts={selection} />;
      }
      return (
        <WatchlistHoldingsTable
          holdings={h}
          category="fundamentals"
          tableTitle="Valuation and ratios"
        />
      );
    }

    if (section === "shareholding") {
      return <ShareholdingPanel quickSymbols={holdingSymbols} />;
    }


    return null;
  }, [
    section,
    subId,
    mainTab,
    summary,
    selection,
    holdingSymbols.length,
    holdingMetricsQ.isLoading,
    holdingMetrics,
    holdingSectorBySymbol,
  ]);

  const showUnmatchedWarning =
    (summary?.unmatched_symbols.length ?? 0) > 0 &&
    ((section === "portfolio" && mainTab === "details") ||
      (section === "technicals" && subId === "technicals") ||
      (section === "fundamentals" && subId === "valuation"));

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
          "btn-ghost rounded-full relative",
          kiteToolbarAttention === "expired" &&
            "ring-1 ring-amber-500/55 rounded-full"
        )}
        title={
          kiteToolbarAttention === "expired"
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
        onClick={() => void refreshData()}
        className={clsx(
          "btn-ghost rounded-full",
          pricesRefreshing && "pointer-events-none opacity-75"
        )}
        disabled={pricesRefreshing}
        aria-label="Refresh prices"
        title="Fetch fresh Yahoo quotes (bypasses cache). For Zerodha LTP, use Sync from Kite."
      >
        <RefreshCw
          size={14}
          className={clsx(pricesRefreshing && "animate-spin")}
        />
      </button>
      <button
        type="button"
        onClick={() => qc.invalidateQueries({ queryKey: ["performance"] })}
        className="btn-ghost rounded-full text-xs"
        title="Refresh snapshots chart data on Summary"
      >
        <Camera size={14} /> Snapshot job
      </button>
      <button
        type="button"
        disabled={screenerRefreshing}
        title="Refresh fundamentals from Screener.in — fetches ROE, ROCE, margins, growth rates. Runs in background (~3–5 min). Refreshes weekly automatically."
        className={clsx(
          "btn-ghost rounded-full text-xs flex items-center gap-1.5",
          screenerRefreshing && "pointer-events-none opacity-60"
        )}
        onClick={async () => {
          setScreenerRefreshing(true);
          try {
            await api.screenerRefresh();
          } finally {
            setTimeout(() => setScreenerRefreshing(false), 5000);
          }
        }}
      >
        <RefreshCw size={13} className={clsx(screenerRefreshing && "animate-spin")} />
        {screenerRefreshing ? "Screener…" : "Screener data"}
      </button>
    </>
  ) : null;

  return (
    <>
      <AppShell
        currentPath={currentPath}
        onNavigate={navigate}
        onSignOut={onSignOut}
        toolbar={toolbar}
        banner={
          hasAccounts ? (
            <KiteSessionBanner
              accounts={accounts}
              onOpenKite={() => setKiteDialogOpen(true)}
            />
          ) : null
        }
      >
        <main className="w-full min-w-0 max-w-[1800px] mx-auto px-4 sm:px-6 pt-4 pb-8 space-y-5 flex-1">
          {!hasAccounts ? (
            <>
              <div>
                <h1 className="text-2xl font-semibold tracking-tight text-fg">
                  Portfolio
                </h1>
                <p className="text-sm text-muted mt-1 max-w-3xl leading-relaxed">
                  Holdings-style view inspired by professional portfolio screens (
                  <a
                    className="text-brand hover:underline"
                    href="https://trendlyne.com/portfolio/holdings/"
                    target="_blank"
                    rel="noreferrer"
                  >
                    Trendlyne
                  </a>
                  ) — tabbed columns for positions vs fundamentals; data is from
                  your synced accounts and Yahoo quotes (same as Summary).
                </p>
              </div>
              <div className="card p-10 text-center">
                <Wallet className="mx-auto text-muted" size={40} />
                <p className="mt-4 text-sm text-muted">
                  Add an account on the Summary page first, then return here.
                </p>
                <button
                  type="button"
                  className="btn-primary rounded-full mt-4"
                  onClick={() => navigate("/")}
                >
                  Go to Summary
                </button>
              </div>
            </>
          ) : (
            <>
              {/* Portfolio hero band — solid neutral monochrome Layer A card */}
              <section className="card p-5 sm:p-6 space-y-5">
                <div className="flex flex-col gap-1">
                  <h1 className="text-2xl font-semibold tracking-tight text-fg">
                    Portfolio
                  </h1>
                  <p className="max-w-3xl text-sm leading-relaxed text-muted">
                    Holdings-style view inspired by professional portfolio
                    screens (
                    <a
                      className="text-brand font-medium hover:underline underline-offset-2"
                      href="https://trendlyne.com/portfolio/holdings/"
                      target="_blank"
                      rel="noreferrer"
                    >
                      Trendlyne
                    </a>
                    ) — tabbed columns for positions vs fundamentals; data is
                    from your synced accounts and Yahoo quotes (same as
                    Summary).
                  </p>
                </div>

                <div className="border-t border-line pt-5">
                  <div className="flex flex-wrap items-end justify-between gap-2 mb-3">
                    <span className="kpi-label">Portfolio metrics</span>
                    <span className="hidden sm:inline text-[11px] text-muted">
                      Same scope as the account filter in the header
                    </span>
                  </div>
                  <div className="grid w-full min-w-0 grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
                    <KpiCard
                      label="Current value"
                      accent="brand"
                      value={fmtInr(summary?.current_value)}
                      sub={
                        summary ? (
                          <span className={signClass(summary.total_pnl_pct)}>
                            {fmtPct(summary.total_pnl_pct)} vs cost
                          </span>
                        ) : (
                          "—"
                        )
                      }
                    />
                    <KpiCard
                      label="Invested"
                      value={fmtInr(summary?.invested)}
                      sub={
                        summary
                          ? `${summary.holdings.length} stocks · ${summary.accounts.length} acct`
                          : "—"
                      }
                    />
                    <KpiCard
                      label="Day P&L"
                      accent={
                        (summary?.day_pnl ?? 0) > 0
                          ? "pos"
                          : (summary?.day_pnl ?? 0) < 0
                            ? "neg"
                            : "neutral"
                      }
                      dayMovement={dayMovementFromDelta(summary?.day_pnl)}
                      icon={dayPnlIcon}
                      value={
                        <span className={signClass(summary?.day_pnl)}>
                          {fmtInr(summary?.day_pnl)}
                        </span>
                      }
                      sub={
                        <span className={signClass(summary?.day_pnl_pct)}>
                          {fmtPct(summary?.day_pnl_pct)}
                        </span>
                      }
                    />
                    <KpiCard
                      label="Unrealized P&L"
                      accent={
                        (summary?.total_pnl ?? 0) > 0
                          ? "pos"
                          : (summary?.total_pnl ?? 0) < 0
                            ? "neg"
                            : "neutral"
                      }
                      dayMovement={dayMovementFromDelta(summary?.day_pnl)}
                      value={
                        <span className={signClass(summary?.total_pnl)}>
                          {fmtInr(summary?.total_pnl)}
                        </span>
                      }
                      sub={
                        <span className={signClass(summary?.total_pnl_pct)}>
                          {fmtPct(summary?.total_pnl_pct)}
                        </span>
                      }
                    />
                    <KpiCard
                      label="Benchmark (Nifty 50)"
                      dayMovement={dayMovementFromDelta(nifty?.day_change)}
                      value={nifty ? fmtNum(nifty.last_price, 2) : "—"}
                      sub={
                        nifty ? (
                          <span className={signClass(nifty.day_change)}>
                            {nifty.day_change != null
                              ? nifty.day_change.toFixed(2)
                              : "—"}{" "}
                            ({fmtPct(nifty.day_change_pct)})
                          </span>
                        ) : (
                          "—"
                        )
                      }
                      onClick={
                        nifty ? () => setSelectedIndex(nifty) : undefined
                      }
                      title={
                        nifty ? "Open index detail and history" : undefined
                      }
                    />
                  </div>
                </div>
              </section>

              <WatchlistSectionNav
                section={section}
                subId={subId}
                onSelect={onSectionSelect}
              />

              {section !== "portfolio" &&
              section !== "watchlist" &&
              section !== "shareholding" ? (
                <p className="text-xs text-muted min-w-0 truncate">
                  <span className="text-fg/90 font-medium">
                    {BREADCRUMB_SECTION[section]}
                  </span>
                  {labelForSub(section, subId || DEFAULT_SUB[section]) ? (
                    <>
                      {" · "}
                      <span>
                        {labelForSub(section, subId || DEFAULT_SUB[section])}
                      </span>
                    </>
                  ) : null}
                </p>
              ) : null}

              {section === "report" ? (
                <div className="flex flex-wrap justify-end gap-2 print:hidden">
                  <button
                    type="button"
                    className="btn-ghost btn-sm rounded-full inline-flex items-center gap-2"
                    title="Pixel snapshot of the Report panel (html2canvas + jsPDF)"
                    disabled={pdfBusy !== null}
                    onClick={() => void onPdfFromScreenshot()}
                  >
                    {pdfBusy === "dom" ? (
                      <Loader2 size={14} className="animate-spin" aria-hidden />
                    ) : (
                      <ImageIcon size={14} aria-hidden />
                    )}
                    Screenshot PDF
                  </button>
                  <button
                    type="button"
                    className="btn-primary btn-sm rounded-full inline-flex items-center gap-2"
                    title="Tabular PDF from the server (ReportLab, same data as API summary)"
                    disabled={pdfBusy !== null}
                    onClick={() => void onPdfFromServer()}
                  >
                    {pdfBusy === "server" ? (
                      <Loader2 size={14} className="animate-spin" aria-hidden />
                    ) : (
                      <FileDown size={14} aria-hidden />
                    )}
                    Server PDF
                  </button>
                  <button
                    type="button"
                    className="btn-ghost btn-sm rounded-full inline-flex items-center gap-2"
                    title="Browser print / Save as PDF"
                    onClick={() => window.print()}
                  >
                    <Camera size={14} aria-hidden />
                    Print
                  </button>
                </div>
              ) : null}

              {section === "portfolio" ? (
                <div className="flex min-w-0 flex-col gap-2 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
                  <p className="text-[11px] uppercase tracking-wider text-muted shrink-0">
                    Table & sectors
                  </p>
                  <SegmentedControl<MainTab>
                    aria-label="Holdings table or sector breakdown"
                    value={mainTab}
                    onChange={(v) => {
                      setSection("portfolio");
                      setSubId("");
                      setMainTab(v);
                    }}
                    size="sm"
                    className="w-full sm:w-auto min-w-0"
                    options={[
                      {
                        value: "details",
                        label: "Holdings",
                        icon: <Table2 className="h-3.5 w-3.5" />,
                      },
                      {
                        value: "breakdown",
                        label: "Sectors",
                        icon: <PieChart className="h-3.5 w-3.5" />,
                      },
                    ]}
                  />
                </div>
              ) : null}

              <div
                key={`${section}-${subId}-${mainTab}`}
                className="w-full min-w-0 glass-page-enter-right"
              >
                {portfolioMain}
              </div>

              {showUnmatchedWarning ? (
                <div className="card p-3 text-xs border-l-4 border-l-amber-500/70 text-amber-800 dark:text-amber-200">
                  No Yahoo quote for:{" "}
                  {summary!.unmatched_symbols.join(", ")} — some columns may show
                  &ldquo;—&rdquo;.
                </div>
              ) : null}
            </>
          )}
        </main>
      </AppShell>

      <AddAccountModal
        open={addAccountOpen}
        onClose={() => {
          createAccountM.reset();
          setAddAccountOpen(false);
        }}
        serverKiteEnvConfigured={Boolean(kiteStatusQ.data?.configured)}
        isPending={createAccountM.isPending}
        defaultName={addAccountDefaultName}
        title="Add account"
        submitLabel="Create account"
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

      <IndexDetailModal
        tile={selectedIndex}
        open={selectedIndex !== null}
        onClose={() => setSelectedIndex(null)}
      />

      <StockDeepDiveModal
        symbol={deepDiveSymbol ?? ""}
        open={deepDiveSymbol !== null}
        onClose={() => setDeepDiveSymbol(null)}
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
    </>
  );
}

function WatchlistTradingViewLinks({ symbols }: { symbols: string[] }) {
  if (symbols.length === 0) {
    return (
      <div className="card w-full min-w-0 p-8 text-center text-sm text-muted">
        No symbols in the selected account scope.
      </div>
    );
  }
  return (
    <div className="card w-full min-w-0 overflow-hidden">
      <div className="px-4 py-3 border-b border-line">
        <div className="kpi-label">Price charts</div>
        <p className="text-xs text-muted mt-1">
          Open each symbol on TradingView (NSE). Links open in a new tab.
        </p>
      </div>
      <ul className="divide-y divide-line max-h-[min(60vh,480px)] overflow-y-auto">
        {symbols.map((sym) => (
          <li
            key={sym}
            className="px-4 py-2.5 flex items-center justify-between gap-3 hover:bg-hover"
          >
            <span className="font-medium text-sm">{sym}</span>
            <a
              href={`https://www.tradingview.com/chart/?symbol=NSE%3A${encodeURIComponent(sym)}`}
              className="text-sm text-brand hover:underline shrink-0"
              target="_blank"
              rel="noreferrer"
            >
              TradingView
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}
