import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronUp, Search, Upload } from "lucide-react";
import clsx from "clsx";
import { api } from "@/api/client";
import type { Account } from "@/types/api";
import { fmtInr } from "@/lib/format";

interface Props {
  accounts: Account[];
  /** Same account selection string used by the Summary filter ("all" or comma ids). */
  selection: string;
}

export function TradebookUpload({ accounts, selection }: Props) {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [accountId, setAccountId] = useState<number | null>(accounts[0]?.id ?? null);
  const [open, setOpen] = useState(false);
  const [warnOpen, setWarnOpen] = useState(false);
  const [stockFilter, setStockFilter] = useState<"all" | "winners" | "losers">("all");
  const [stockSearch, setStockSearch] = useState("");

  const summaryQ = useQuery({
    queryKey: ["tradebook-summary", selection],
    queryFn: () => api.tradebookSummary(selection),
    staleTime: 60_000,
  });

  const refreshAll = () => {
    for (const key of ["tradebook-summary", "performance", "tax-report", "tax-report-trades",
      "realized-pnl", "summary", "portfolio-summary-tiles", "portfolio-performance",
      "portfolio-performance-trusted", "portfolio-data-health"]) {
      void qc.invalidateQueries({ queryKey: [key] });
    }
  };

  const [polling, setPolling] = useState(false);
  const upload = useMutation({
    mutationFn: (file: File) => api.tradebookUpload(accountId ?? accounts[0].id, file),
    onSuccess: (res) => {
      if (res.mode === "rebuild") setPolling(true);
      else refreshAll();
    },
  });

  // Background job: validate → DB backup → import → rebuild holdings/NAV history.
  const statusQ = useQuery({
    queryKey: ["tradebook-rebuild-status"],
    queryFn: () => api.tradebookRebuildStatus(),
    enabled: polling,
    refetchInterval: polling ? 2000 : false,
  });
  const job = statusQ.data;
  useEffect(() => {
    if (polling && job && (job.state === "done" || job.state === "failed")) {
      setPolling(false);
      if (job.state === "done") refreshAll();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [polling, job?.state]);
  const busy = upload.isPending || polling;

  const s = summaryQ.data;
  if (!accounts.length) return null;
  const pnlTone = (v?: number | null) =>
    v == null || v === 0 ? "text-fg" : v > 0 ? "text-pos" : "text-neg";

  return (
    <section className="card px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Left: title + inline lifetime metrics */}
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 min-w-0">
          <div className="shrink-0">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">
              Lifetime (FIFO)
            </h3>
            {s?.has_trades ? (
              <div className="text-[11px] text-muted tabular-nums">
                {s.trade_count} trades · {s.first_trade_date} → {s.last_trade_date}
              </div>
            ) : (
              <div className="text-[11px] text-muted">No trades yet</div>
            )}
          </div>

          {s?.has_trades ? (
            <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5">
              <InlineMetric
                label="Realized"
                value={fmtInr(s.realized_pnl ?? 0)}
                tone={pnlTone(s.realized_pnl)}
              />
              <InlineMetric
                label="Open lots"
                value={fmtInr(s.unrealized_pnl_on_open_lots ?? 0)}
                tone={pnlTone(s.unrealized_pnl_on_open_lots)}
              />
              <InlineMetric
                label={s.span_days != null ? `Return (${s.span_days}d)` : "Return"}
                value={
                  s.period_return_pct != null
                    ? `${s.period_return_pct > 0 ? "+" : ""}${s.period_return_pct.toFixed(1)}%`
                    : "—"
                }
                tone={pnlTone(s.period_return_pct)}
              />
              <InlineMetric
                label="XIRR"
                value={
                  s.xirr_reliable && s.xirr_pct != null
                    ? `${s.xirr_pct.toFixed(1)}%`
                    : "<90d"
                }
                tone={s.xirr_reliable ? pnlTone(s.xirr_pct) : "text-muted"}
                title={
                  s.xirr_short_period && s.xirr_reliable
                    ? "XIRR over <1 year is annualised and can look extreme; lead with period return."
                    : undefined
                }
              />
              <InlineMetric
                label="Win rate"
                value={s.win_rate_pct != null ? `${s.win_rate_pct}%` : "—"}
              />
            </div>
          ) : null}
        </div>

        {/* Right: compact controls */}
        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {s?.has_trades && s.has_unmatched_sells ? (
            <button
              type="button"
              onClick={() => setWarnOpen((v) => !v)}
              className="chip chip-warn cursor-pointer"
              aria-expanded={warnOpen}
            >
              {s.unmatched_sell_count ?? "Some"} unmatched sells
            </button>
          ) : null}

          {s?.has_trades ? (
            <button
              type="button"
              onClick={() => setOpen((v) => !v)}
              className="inline-flex items-center gap-1 rounded-full border border-line px-3 py-1 text-xs text-fg/85 hover:bg-hover transition-colors"
              aria-expanded={open}
            >
              Per-stock
              {open ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
            </button>
          ) : null}

          {accounts.length > 1 ? (
            <select
              className="rounded-full border border-line bg-transparent px-2.5 py-1 text-xs"
              value={accountId ?? ""}
              onChange={(e) => setAccountId(Number(e.target.value))}
              aria-label="Account for tradebook upload"
            >
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          ) : null}

          <input
            ref={fileRef}
            type="file"
            accept=".csv,text/csv"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) upload.mutate(f);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            className="inline-flex items-center gap-1.5 rounded-full border border-line px-3 py-1 text-xs font-medium hover:bg-hover disabled:opacity-50 transition-colors"
            disabled={busy}
            onClick={() => fileRef.current?.click()}
            title="Zerodha Console → Reports → Tradebook (Equity) CSV — any date range, overlaps are fine"
          >
            <Upload size={12} aria-hidden />
            {upload.isPending ? "Uploading…" : polling ? "Updating…" : "Upload CSV"}
          </button>
        </div>
      </div>

      {upload.isSuccess && upload.data.mode === "import_only" ? (
        <p className="mt-2 text-xs text-pos">
          Imported {upload.data.inserted} new trades ({upload.data.duplicates_skipped} duplicates skipped
          {upload.data.error_count ? `, ${upload.data.error_count} rows skipped` : ""}).
        </p>
      ) : null}
      {upload.isSuccess && upload.data.mode === "rebuild" ? (
        <p
          className={clsx(
            "mt-2 text-xs",
            job?.state === "failed" ? "text-neg" : job?.state === "done" && !polling ? "text-pos" : "text-muted",
          )}
          role="status"
        >
          {polling || !job || job.state === "idle" || job.state === "validating"
            ? polling && job?.state === "applying"
              ? "Backing up the database and rebuilding holdings + NAV history…"
              : `Checking ${upload.data.parsed} trades (${upload.data.first_trade_date} → ${upload.data.last_trade_date}) against your holdings…`
            : job.state === "done"
              ? `Done — ${job.result?.imports.reduce((a, r) => a + r.inserted, 0) ?? 0} new trades imported; history rebuilt ${job.result?.window.from} → ${job.result?.window.through}. Realized P&L, tax report and charts are updated.`
              : `Not applied — ${job.error ?? "unknown error"}${job.file_removed ? " (file discarded; nothing was changed)" : ""}`}
        </p>
      ) : null}
      {upload.isError ? (
        <p className="mt-2 text-xs text-neg">
          Upload failed: {(upload.error as Error).message}
        </p>
      ) : null}

      {warnOpen && s?.has_unmatched_sells ? (
        <p
          className="mt-2.5 rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-200"
          role="alert"
        >
          {s.incomplete_ledger_warning ??
            `${s.unmatched_sell_count ?? "Some"} sells (value ${fmtInr(s.unmatched_sell_value ?? 0)}) have no matching buy in the ledger; realized P&L and tax are incomplete`}
          . Upload the full Kite tradebook CSV (all accounts) for accuracy.
        </p>
      ) : null}

      {open && s?.has_trades ? (() => {
        const closed = (s.by_symbol ?? []).filter((r) => r.sold_value > 0);
        const winnersN = closed.filter((r) => r.realized_pnl > 0).length;
        const losersN = closed.filter((r) => r.realized_pnl < 0).length;
        const qStr = stockSearch.trim().toUpperCase();
        const visible = closed.filter((r) => {
          if (qStr && !r.symbol.toUpperCase().includes(qStr)) return false;
          if (stockFilter === "winners") return r.realized_pnl > 0;
          if (stockFilter === "losers") return r.realized_pnl < 0;
          return true;
        });
        const totalWL = Math.max(1, winnersN + losersN);

        return (
          <div className="mt-3 pt-3 border-t border-line space-y-2.5 glass-tab-enter">
            {/* Compact Filter Pills + Winners/Losers Breadth + Search */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                {(
                  [
                    { id: "all" as const, label: `All (${closed.length})`, tone: "brand" },
                    { id: "winners" as const, label: `↑ ${winnersN} Winners`, tone: "pos" },
                    { id: "losers" as const, label: `↓ ${losersN} Losers`, tone: "neg" },
                  ]
                ).map((f) => {
                  const active = stockFilter === f.id;
                  return (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => setStockFilter(f.id)}
                      className={clsx(
                        "px-2.5 py-0.5 rounded-full font-medium transition-colors border tabular-nums",
                        active
                          ? f.tone === "pos"
                            ? "bg-pos/15 text-pos-strong dark:text-pos border-pos/35"
                            : f.tone === "neg"
                              ? "bg-neg/15 text-neg-strong dark:text-neg border-neg/35"
                              : "bg-brand text-on-brand border-brand"
                          : "border-line text-muted hover:text-fg hover:bg-hover"
                      )}
                    >
                      {f.label}
                    </button>
                  );
                })}
              </div>

              <div className="flex items-center gap-2.5">
                <div
                  className="hidden sm:flex w-20 h-1.5 rounded-full overflow-hidden bg-subtle"
                  title={`${winnersN} profitable · ${losersN} loss-making`}
                >
                  <div className="bg-pos" style={{ width: `${(winnersN / totalWL) * 100}%` }} />
                  <div className="bg-neg" style={{ width: `${(losersN / totalWL) * 100}%` }} />
                </div>
                <div className="relative w-40">
                  <Search
                    size={12}
                    className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted"
                    aria-hidden
                  />
                  <input
                    type="text"
                    value={stockSearch}
                    onChange={(e) => setStockSearch(e.target.value)}
                    placeholder="Filter stock…"
                    aria-label="Filter per-stock FIFO P&L"
                    className="input-base h-7 w-full rounded-full pl-7 pr-2.5 py-0 text-[11px] uppercase placeholder:normal-case"
                  />
                </div>
              </div>
            </div>

            {/* Bounded vertical scroll container — 3–4 compact columns */}
            {visible.length === 0 ? (
              <div className="glass-well py-6 text-center text-xs text-muted">
                No stocks match this filter.
              </div>
            ) : (
              <div className="max-h-[300px] overflow-y-auto pr-1 [scrollbar-gutter:stable]">
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-2">
                  {visible.map((r) => {
                    const wr = r.win_rate != null ? Math.max(0, Math.min(100, r.win_rate)) : null;
                    const up = r.realized_pnl > 0;
                    const down = r.realized_pnl < 0;
                    return (
                      <div
                        key={r.symbol}
                        className={clsx(
                          "glass-well px-3 py-2 border-l-[3px] flex flex-col gap-1.5 transition-colors hover:border-line-strong",
                          up ? "border-l-pos" : down ? "border-l-neg" : "border-l-line-strong"
                        )}
                      >
                        <div className="flex items-baseline justify-between gap-2">
                          <span className="text-xs font-semibold text-fg truncate">
                            {r.symbol}
                          </span>
                          <span
                            className={clsx(
                              "text-xs font-semibold tabular-nums shrink-0",
                              pnlTone(r.realized_pnl)
                            )}
                          >
                            {up ? "+" : ""}
                            {fmtInr(r.realized_pnl)}
                          </span>
                        </div>

                        <div className="flex items-center gap-2 text-[10px] text-muted tabular-nums">
                          <span>Win</span>
                          <div
                            className="flex-1 h-1.5 rounded-full overflow-hidden"
                            style={{ background: "var(--track-bg)" }}
                          >
                            {wr != null ? (
                              <div
                                className={clsx(
                                  "h-full rounded-full",
                                  wr >= 50 ? "bg-pos/80" : "bg-warn/80"
                                )}
                                style={{ width: `${wr}%` }}
                              />
                            ) : null}
                          </div>
                          <span className="font-medium text-fg/80 w-9 text-right shrink-0">
                            {wr != null ? `${wr}%` : "—"}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        );
      })() : null}
    </section>
  );
}

function InlineMetric({
  label,
  value,
  tone = "text-fg",
  title,
}: {
  label: string;
  value: string;
  tone?: string;
  title?: string;
}) {
  return (
    <div title={title}>
      <div className="text-[10px] uppercase tracking-wider text-muted">{label}</div>
      <div className={clsx("text-sm font-semibold tabular-nums", tone)}>{value}</div>
    </div>
  );
}
