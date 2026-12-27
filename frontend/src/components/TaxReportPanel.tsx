import { useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { taxReportApi } from "@/api/taxReportApi";
import { fmtInr } from "@/lib/format";
import type { TaxFySummary, TaxTradeLine } from "@/types/taxReport";
import type { TaxReconcile } from "@/types/uploads";

interface Props {
  /** Same account selection string used by Portfolio filters ("all" or comma ids). */
  accounts?: string;
}

function currentFyLabel(d = new Date()): string {
  const y = d.getFullYear();
  const m = d.getMonth() + 1;
  if (m >= 4) return `${y}-${String(y + 1).slice(2)}`;
  return `${y - 1}-${String(y).slice(2)}`;
}

function fyOptionsAround(center: string, span = 4): string[] {
  const start = Number(center.split("-")[0]);
  const out: string[] = [];
  for (let i = span; i >= 0; i--) {
    const y = start - i;
    out.push(`${y}-${String(y + 1).slice(2)}`);
  }
  for (let i = 1; i <= 1; i++) {
    const y = start + i;
    out.push(`${y}-${String(y + 1).slice(2)}`);
  }
  return out;
}

export function TaxReportPanel({ accounts = "all" }: Props) {
  const [fy, setFy] = useState(currentFyLabel);
  const [downloading, setDownloading] = useState(false);
  const [dlError, setDlError] = useState<string | null>(null);

  const summaryQ = useQuery({
    queryKey: ["tax-report", accounts, fy],
    queryFn: () => taxReportApi.summary({ accounts, fy }),
    staleTime: 60_000,
  });

  const tradesQ = useQuery({
    queryKey: ["tax-report-trades", accounts, fy],
    queryFn: () => taxReportApi.trades({ accounts, fy }),
    staleTime: 60_000,
  });

  const qc = useQueryClient();
  const stmtRef = useRef<HTMLInputElement>(null);
  const reconQ = useQuery({
    queryKey: ["tax-reconcile", accounts, fy],
    queryFn: () => taxReportApi.reconcile({ accounts, fy }),
    staleTime: 60_000,
  });
  const uploadStmt = useMutation({
    mutationFn: (file: File) => taxReportApi.uploadStatement(file, { accounts, fy }),
    onSuccess: (r) => {
      if (r.fy !== fy) setFy(r.fy);
      qc.setQueryData(["tax-reconcile", accounts, r.fy], r);
    },
  });

  const s: TaxFySummary | null | undefined = summaryQ.data?.summary;
  const trades: TaxTradeLine[] = tradesQ.data?.summary?.trades ?? [];
  const unmatched = tradesQ.data?.summary?.unmatched_sells ?? [];
  const fyChoices = useMemo(() => {
    const fromApi = (summaryQ.data?.by_fy ?? []).map((r) => r.fy);
    const base = fyOptionsAround(fy);
    return Array.from(new Set([...base, ...fromApi, fy])).sort();
  }, [summaryQ.data?.by_fy, fy]);

  const pnlTone = (v?: number | null) =>
    v == null ? "" : v >= 0 ? "text-pos" : "text-neg";

  const onCsv = async () => {
    setDownloading(true);
    setDlError(null);
    try {
      await taxReportApi.downloadCsv({ accounts, fy });
    } catch (e) {
      setDlError(e instanceof Error ? e.message : "CSV download failed");
    } finally {
      setDownloading(false);
    }
  };

  return (
    <section className="card flex h-auto max-h-[70dvh] flex-col sm:h-[420px] overflow-hidden p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold">Tax report (STCG / LTCG / Intraday)</h3>
          <p className="text-[11px] text-muted">
            FIFO from trade ledger · listed equity estimate
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-[11px] text-muted" htmlFor="tax-fy">
            FY
          </label>
          <select
            id="tax-fy"
            className="rounded-md border border-line bg-transparent px-2 py-1 text-xs min-h-[40px] sm:min-h-0"
            value={fy}
            onChange={(e) => setFy(e.target.value)}
          >
            {fyChoices.map((f) => (
              <option key={f} value={f}>
                {f}
              </option>
            ))}
          </select>
          <input
            ref={stmtRef}
            type="file"
            accept=".xlsx,.csv"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) uploadStmt.mutate(f);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            className="rounded-md border border-line px-3 py-1 text-xs min-h-[40px] sm:min-h-0 hover:bg-hover disabled:opacity-50"
            disabled={uploadStmt.isPending}
            onClick={() => stmtRef.current?.click()}
            title="Zerodha Console → Reports → Tax P&L (Equity) — XLSX or CSV. Compared with the app's FIFO numbers."
          >
            {uploadStmt.isPending ? "Checking…" : "Upload Tax P&L"}
          </button>
          <button
            type="button"
            className="rounded-md border border-line px-3 py-1 text-xs min-h-[40px] sm:min-h-0 hover:bg-hover disabled:opacity-50"
            disabled={downloading || tradesQ.isLoading}
            onClick={() => void onCsv()}
          >
            {downloading ? "Downloading…" : "Download CSV"}
          </button>
        </div>
      </div>

      <div
        className="mt-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-100"
        role="status"
      >
        Estimate, not tax advice. Rates are configurable dated estimates for STT-paid equity
        transfers — confirm with a tax professional before filing.
        {summaryQ.data?.incomplete_ledger_warning ? (
          <p className="mt-1 font-semibold text-neg">{summaryQ.data.incomplete_ledger_warning}.</p>
        ) : null}
        <p className="mt-1">
          Not modelled: surcharge, basic-exemption adjustment, Section 87A rebate, 31-Jan-2018
          grandfathering, transaction costs, non-STT trades. Loss carry-forward needs timely
          return filing. FIFO is per account; long-term means sold more than 12 months after purchase.
        </p>
        {s?.mixed_rate_fy ? (
          <p className="mt-1">
            This FY mixes pre/post 23-Jul-2024 rates; exemption and set-off are allocated to the
            higher-rate gains first (assumption). Professional review recommended.
          </p>
        ) : null}
        {summaryQ.data?.needs_professional_review ? (
          <details className="mt-1">
            <summary className="cursor-pointer">Assumptions &amp; caveats</summary>
            <ul className="mt-1 list-disc pl-4">
              {(summaryQ.data.assumptions ?? []).map((a) => <li key={a}>{a}</li>)}
              {(summaryQ.data.caveats ?? []).map((c) => <li key={c}>{c}</li>)}
            </ul>
          </details>
        ) : null}
      </div>

      {summaryQ.isLoading ? (
        <p className="mt-3 text-xs text-muted">Loading tax summary…</p>
      ) : summaryQ.isError ? (
        <p className="mt-3 text-xs text-neg">
          {(summaryQ.error as Error).message}
        </p>
      ) : s ? (
        <>
          {uploadStmt.isError ? (
            <p className="mt-2 shrink-0 text-[11px] text-neg">
              Tax P&amp;L upload failed: {(uploadStmt.error as Error).message}
            </p>
          ) : null}
          {reconQ.data?.has_statement ? <ReconcileStrip r={reconQ.data} /> : null}
          <div className="mt-3 grid shrink-0 grid-cols-2 gap-3 md:grid-cols-5">
            <Metric label="STCG total" value={fmtInr(s.stcg_total)} tone={pnlTone(s.stcg_total)} />
            <Metric label="LTCG total" value={fmtInr(s.ltcg_total)} tone={pnlTone(s.ltcg_total)} />
            <Metric
              label="Intraday (speculative)"
              value={fmtInr(s.intraday_total ?? 0)}
              tone={pnlTone(s.intraday_total)}
              title={s.intraday_note}
            />
            <Metric
              label="LTCG exemption applied"
              value={fmtInr(s.ltcg_exemption_applied)}
            />
            <Metric
              label="Estimated tax (incl. cess)"
              value={fmtInr(s.estimated_tax)}
              tone={pnlTone(s.estimated_tax)}
            />
          </div>
          <p className="mt-2 shrink-0 text-[11px] text-muted">
            Taxable STCG {fmtInr(s.taxable_stcg)} · Taxable LTCG {fmtInr(s.taxable_ltcg)} · Rates{" "}
            {(s.stcg_rate * 100).toFixed(1)}% / {(s.ltcg_rate * 100).toFixed(2)}% · Cess{" "}
            {(s.cess_rate * 100).toFixed(0)}%
            {s.rule_label ? ` · ${s.rule_label}` : ""}
          </p>
          {s.warning ? (
            <p className="mt-1 shrink-0 text-[11px] text-neg">{s.warning}</p>
          ) : null}
          {dlError ? <p className="mt-1 shrink-0 text-[11px] text-neg">{dlError}</p> : null}

          <div className="mt-2 min-h-0 flex-1 overflow-auto -mx-4 px-4 sm:mx-0 sm:px-0">
            {tradesQ.isLoading ? (
              <p className="text-xs text-muted">Loading trades…</p>
            ) : trades.length === 0 && unmatched.length === 0 ? (
              <p className="text-xs text-muted">No closed lots in this FY.</p>
            ) : (
              <table className="w-full min-w-[640px] text-xs">
                <thead className="sticky top-0 z-20 bg-[var(--card,transparent)] text-muted">
                  <tr>
                    <th className="py-1 text-left whitespace-nowrap sticky left-0 z-20 bg-[var(--card)]">Symbol</th>
                    <th className="text-left whitespace-nowrap">Buy</th>
                    <th className="text-left whitespace-nowrap">Sell</th>
                    <th className="text-right whitespace-nowrap">Qty</th>
                    <th className="text-right whitespace-nowrap">Cost</th>
                    <th className="text-right whitespace-nowrap">Sale</th>
                    <th className="text-right whitespace-nowrap">Gain</th>
                    <th className="text-left whitespace-nowrap">Term</th>
                  </tr>
                </thead>
                <tbody>
                  {trades.map((r, i) => (
                    <tr key={`${r.symbol}-${r.buy_date}-${r.sell_date}-${i}`} className="border-t border-line">
                      <td className="py-1 sticky left-0 z-10 bg-[var(--card)]">
                        {r.symbol}
                        {r.isin ? (
                          <span className="ml-1 text-[11px] sm:text-[10px] text-muted">{r.isin}</span>
                        ) : null}
                      </td>
                      <td>{r.buy_date}</td>
                      <td>{r.sell_date}</td>
                      <td className="text-right tabular-nums">{r.qty}</td>
                      <td className="text-right tabular-nums">{fmtInr(r.cost)}</td>
                      <td className="text-right tabular-nums">{fmtInr(r.sale_value)}</td>
                      <td className={`text-right tabular-nums ${pnlTone(r.gain)}`}>
                        {fmtInr(r.gain)}
                      </td>
                      <td className="pr-4 sm:pr-0">{r.term}</td>
                    </tr>
                  ))}
                  {unmatched.map((u, i) => (
                    <tr key={`um-${u.symbol}-${u.sell_date}-${i}`} className="border-t border-line text-neg">
                      <td className="py-1 sticky left-0 z-10 bg-[var(--card)]">{u.symbol}</td>
                      <td>—</td>
                      <td>{u.sell_date}</td>
                      <td className="text-right tabular-nums">{u.qty}</td>
                      <td className="text-right">—</td>
                      <td className="text-right tabular-nums">{fmtInr(u.sale_value)}</td>
                      <td className="text-right">—</td>
                      <td className="pr-4 sm:pr-0">UNMATCHED</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      ) : (
        <p className="mt-3 text-xs text-muted">No tax data for this selection.</p>
      )}
    </section>
  );
}

function ReconcileStrip({ r }: { r: TaxReconcile }) {
  return (
    <div
      className={`mt-2 shrink-0 rounded-md border px-3 py-2 text-[11px] ${
        r.all_match ? "border-pos/40 bg-pos/10" : "border-amber-500/40 bg-amber-500/10"
      }`}
      role="status"
    >
      <div className="font-semibold">
        {r.all_match ? "✓ Matches Zerodha Tax P&L" : "Differs from Zerodha Tax P&L"}
        <span className="ml-1 font-normal text-muted">
          ({r.filename || "statement"} · uploaded {r.uploaded_at?.slice(0, 10)})
        </span>
      </div>
      <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 tabular-nums">
        {(r.rows ?? []).map((row) => (
          <span key={row.head} className={row.match === false ? "text-neg" : ""}>
            {row.label}: Console {row.console == null ? "—" : fmtInr(row.console)} · App{" "}
            {row.app == null ? "—" : fmtInr(row.app)}
            {row.diff != null && row.match === false ? ` (Δ ${fmtInr(row.diff)})` : ""}
          </span>
        ))}
      </div>
      {r.hint ? <p className="mt-1 text-muted">{r.hint}</p> : null}
    </div>
  );
}

function Metric({
  label,
  value,
  tone = "",
  title,
}: {
  label: string;
  value: string;
  tone?: string;
  title?: string;
}) {
  return (
    <div title={title}>
      <div className="text-[11px] text-muted">{label}</div>
      <div className={`text-base font-semibold tabular-nums ${tone}`}>{value}</div>
    </div>
  );
}
