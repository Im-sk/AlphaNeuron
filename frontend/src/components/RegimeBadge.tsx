import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { regimeApi } from "@/api/regimeApi";
import type { MarketRegime, RegimeCurrentResponse } from "@/types/regime";

function toneFor(regime: MarketRegime | undefined): string {
  if (regime === "Risk-On") return "bg-pos/15 text-pos ring-pos/30";
  if (regime === "Risk-Off") return "bg-neg/15 text-neg ring-neg/30";
  return "bg-brand/10 text-brand ring-brand/25";
}

function SignalRow({
  label,
  value,
  vote,
}: {
  label: string;
  value: string;
  vote: number | null | undefined;
}) {
  const voteLabel =
    vote == null ? "—" : vote > 0 ? "+1" : vote < 0 ? "−1" : "0";
  const voteCls =
    vote == null
      ? "text-muted"
      : vote > 0
        ? "text-pos"
        : vote < 0
          ? "text-neg"
          : "text-muted";
  return (
    <div className="flex items-center justify-between gap-3 py-1 text-[11px]">
      <span className="text-muted shrink-0">{label}</span>
      <span className="tabular-nums text-right truncate">{value}</span>
      <span className={clsx("w-6 shrink-0 text-right font-medium tabular-nums", voteCls)}>
        {voteLabel}
      </span>
    </div>
  );
}

function fmtPct(v: unknown): string {
  if (typeof v !== "number" || Number.isNaN(v)) return "—";
  return `${(v * 100).toFixed(1)}%`;
}

function Panel({ data }: { data: RegimeCurrentResponse }) {
  const tilt = data.basket_weight_tilt;
  const nifty50 = data.signals.price_vs_50dma as { value?: number | null; vote?: number | null } | undefined;
  const nifty200 = data.signals.price_vs_200dma as { value?: number | null; vote?: number | null } | undefined;
  const r1 = data.signals.return_1m as { value?: number | null; vote?: number | null } | undefined;
  const r3 = data.signals.return_3m as { value?: number | null; vote?: number | null } | undefined;
  const dd = data.signals.drawdown_from_52w_high as { value?: number | null; vote?: number | null } | undefined;
  const breadth = data.signals.breadth as {
    mean_breadth?: number | null;
    pct_ema_aligned?: number | null;
    pct_pos_return_1m?: number | null;
    pct_near_52w_high?: number | null;
    vote?: number | null;
  } | undefined;
  const mmi = data.signals.mmi as {
    value?: number | null;
    zone?: string | null;
    vote?: number | null;
  } | undefined;

  return (
    <div className="glass-popover dropdown-open w-[min(360px,92vw)] p-3">
      <div className="mb-2 flex items-baseline justify-between gap-2">
        <div>
          <div className="text-sm font-semibold">
            {data.regime}{" "}
            <span className="text-muted font-normal">({data.regime_alias})</span>
          </div>
          <div className="text-[11px] text-muted">
            confidence {(data.confidence * 100).toFixed(0)}% · vote {data.vote_sum} ·
            advisory only
          </div>
        </div>
      </div>

      <div className="divide-y divide-line">
        <div className="py-1">
          <div className="mb-0.5 text-[10px] font-semibold uppercase tracking-wider text-muted">
            NIFTY signals
          </div>
          <SignalRow label="vs 50 DMA" value={fmtPct(nifty50?.value)} vote={nifty50?.vote} />
          <SignalRow label="vs 200 DMA" value={fmtPct(nifty200?.value)} vote={nifty200?.vote} />
          <SignalRow label="1M return" value={fmtPct(r1?.value)} vote={r1?.vote} />
          <SignalRow label="3M return" value={fmtPct(r3?.value)} vote={r3?.vote} />
          <SignalRow label="52w drawdown" value={fmtPct(dd?.value)} vote={dd?.vote} />
        </div>
        <div className="py-1">
          <div className="mb-0.5 text-[10px] font-semibold uppercase tracking-wider text-muted">
            Breadth / MMI
          </div>
          <SignalRow
            label="Breadth mean"
            value={
              breadth?.mean_breadth == null
                ? "—"
                : `${(breadth.mean_breadth * 100).toFixed(0)}%`
            }
            vote={breadth?.vote}
          />
          <SignalRow
            label="MMI"
            value={
              mmi?.value == null
                ? "—"
                : `${mmi.value.toFixed(0)}${mmi.zone ? ` · ${mmi.zone}` : ""}`
            }
            vote={mmi?.vote}
          />
        </div>
        <div className="py-2">
          <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-muted">
            Suggested tilt
          </div>
          <div className="grid grid-cols-3 gap-2 text-[11px]">
            <div>
              <div className="text-muted">Aggressive</div>
              <div className="font-medium tabular-nums">
                {tilt.aggressive_basket_tilt_pct > 0 ? "+" : ""}
                {tilt.aggressive_basket_tilt_pct}%
              </div>
            </div>
            <div>
              <div className="text-muted">Defensive</div>
              <div className="font-medium tabular-nums">
                {tilt.defensive_basket_tilt_pct > 0 ? "+" : ""}
                {tilt.defensive_basket_tilt_pct}%
              </div>
            </div>
            <div>
              <div className="text-muted">Equity ×</div>
              <div className="font-medium tabular-nums">{tilt.equity_multiplier.toFixed(2)}</div>
            </div>
          </div>
          <p className="mt-2 text-[10px] leading-snug text-muted">{tilt.note}</p>
        </div>
      </div>

      {(data.data_gaps.length > 0 || data.blockers.length > 0) && (
        <div className="mt-2 border-t border-line pt-2 text-[10px] text-muted">
          {data.blockers.length > 0 && (
            <div>Blockers: {data.blockers.join(", ")}</div>
          )}
          {data.data_gaps.length > 0 && (
            <div>Gaps: {data.data_gaps.slice(0, 6).join(", ")}</div>
          )}
        </div>
      )}
    </div>
  );
}

export function RegimeBadge({ className }: { className?: string }) {
  const [open, setOpen] = useState(false);
  const q = useQuery({
    queryKey: ["market-regime"],
    queryFn: () => regimeApi.current(),
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  });

  if (q.isLoading) {
    return (
      <span
        className={clsx(
          "inline-flex h-7 items-center rounded-full px-2.5 text-[11px] text-muted ring-1 ring-line",
          className
        )}
      >
        Regime…
      </span>
    );
  }

  if (q.isError || !q.data) {
    return (
      <span
        className={clsx(
          "inline-flex h-7 items-center rounded-full px-2.5 text-[11px] text-muted ring-1 ring-line",
          className
        )}
        title={q.error instanceof Error ? q.error.message : "Regime unavailable"}
      >
        Regime n/a
      </span>
    );
  }

  const data = q.data;

  return (
    <div className={clsx("relative inline-flex", className)}>
      <button
        type="button"
        className={clsx(
          "inline-flex h-7 items-center gap-1.5 whitespace-nowrap shrink-0 rounded-full px-2.5 text-[11px] font-medium ring-1 transition",
          toneFor(data.regime)
        )}
        onClick={() => setOpen((v) => !v)}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        aria-expanded={open}
        aria-label={`Market regime ${data.regime}`}
      >
        <span
          className={clsx(
            "h-1.5 w-1.5 rounded-full",
            data.regime === "Risk-On"
              ? "bg-pos"
              : data.regime === "Risk-Off"
                ? "bg-neg"
                : "bg-brand"
          )}
        />
        {data.regime}
        <span className="opacity-70">{(data.confidence * 100).toFixed(0)}%</span>
      </button>
      {open ? (
        <div
          className="absolute left-0 top-full z-40 mt-2"
          onMouseEnter={() => setOpen(true)}
          onMouseLeave={() => setOpen(false)}
        >
          <Panel data={data} />
        </div>
      ) : null}
    </div>
  );
}
