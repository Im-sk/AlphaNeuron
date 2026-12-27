import { useMemo } from "react";
import { X } from "lucide-react";
import type { HoldingDetail } from "@/types/api";
import { fmtInr, fmtPct, signClass } from "@/lib/format";
import { GlassModal } from "@/components/GlassModal";

type Props = {
  open: boolean;
  onClose: () => void;
  holdings: HoldingDetail[];
  asOf: string | null;
};

/** Intraday price return vs previous close (per share). */
function dayPriceChangePct(h: HoldingDetail): number | null {
  if (
    h.last_price == null ||
    h.previous_close == null ||
    !(h.previous_close > 0)
  ) {
    return null;
  }
  return ((h.last_price - h.previous_close) / h.previous_close) * 100;
}

/** When price % is missing, infer day % on the position from P&L / prior value. */
function dayPositionChangePct(h: HoldingDetail): number | null {
  if (
    h.day_pnl == null ||
    h.previous_close == null ||
    h.quantity == null ||
    h.quantity <= 0
  ) {
    return null;
  }
  const prevVal = h.previous_close * h.quantity;
  if (!(prevVal > 0)) return null;
  return (h.day_pnl / prevVal) * 100;
}

function displayDayPct(h: HoldingDetail): number | null {
  return dayPriceChangePct(h) ?? dayPositionChangePct(h);
}

export function DayPnlByStockModal({
  open,
  onClose,
  holdings,
  asOf,
}: Props) {
  const rows = useMemo(() => {
    return [...holdings]
      .filter((h) => h.day_pnl != null)
      .sort((a, b) => {
        const pa = displayDayPct(a);
        const pb = displayDayPct(b);
        if (pa != null && pb != null) {
          if (pb !== pa) return pb - pa;
          return (b.day_pnl ?? 0) - (a.day_pnl ?? 0);
        }
        if (pa == null && pb == null) {
          return Math.abs(b.day_pnl ?? 0) - Math.abs(a.day_pnl ?? 0);
        }
        if (pa == null) return 1;
        return -1;
      });
  }, [holdings]);

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      scrollable={false}
      panelClassName="max-w-xl max-h-[min(90vh,720px)]"
      labelledBy="day-pnl-modal-title"
    >
      <div className="flex items-start justify-between gap-3 p-4 border-b border-line shrink-0">
        <div>
          <h2
            id="day-pnl-modal-title"
            className="text-lg font-semibold pr-2"
          >
            Day P&amp;L by stock
          </h2>
          <p className="text-xs text-muted mt-0.5 leading-relaxed">
            Sorted by day % (highest first). Today&apos;s % move vs previous
            close and your position&apos;s day P&amp;L in rupees
            {asOf ? (
              <>
                {" "}
                · as of{" "}
                <span className="text-fg/90">
                  {new Date(asOf).toLocaleString()}
                </span>
              </>
            ) : null}
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="text-muted hover:text-fg shrink-0 p-1 rounded-md hover:bg-hover"
          aria-label="Close"
        >
          <X size={20} />
        </button>
      </div>

      <div className="overflow-y-auto p-4 min-h-0">
        {rows.length === 0 ? (
          <p className="text-sm text-muted leading-relaxed">
            No per-stock day figures. Sync holdings and ensure live quotes are
            available.
          </p>
        ) : (
          <ul className="space-y-0 divide-y divide-line/80">
            {rows.map((h) => {
              const pct = displayDayPct(h);
              const hasPrice = dayPriceChangePct(h) != null;
              const pctSourceLabel =
                pct == null
                  ? null
                  : hasPrice
                    ? "Price vs prev close"
                    : "Est. on position";
              return (
                <li
                  key={h.symbol}
                  className="flex flex-nowrap items-end gap-3 sm:gap-4 py-3 first:pt-0"
                >
                  <div className="min-w-0 flex-1">
                    <div className="font-medium text-fg truncate">
                      {h.symbol}
                    </div>
                    {h.long_name ? (
                      <div className="text-[11px] text-muted truncate">
                        {h.long_name}
                      </div>
                    ) : null}
                  </div>
                  <div className="shrink-0 w-[7.25rem] sm:w-[8rem] text-sm tabular-nums text-right">
                    {pct != null ? (
                      <div className="flex flex-col items-end whitespace-nowrap">
                        <span className={`font-medium ${signClass(pct)}`}>
                          {fmtPct(pct)}
                        </span>
                        {pctSourceLabel ? (
                          <span className="text-[10px] text-muted uppercase tracking-wide leading-tight text-right">
                            {pctSourceLabel}
                          </span>
                        ) : null}
                      </div>
                    ) : (
                      <span className="text-muted text-xs">— %</span>
                    )}
                  </div>
                  <div className="shrink-0 w-[5.75rem] sm:w-[6rem] text-sm tabular-nums text-right">
                    <div className="flex flex-col items-end whitespace-nowrap">
                      <span
                        className={`font-medium ${signClass(h.day_pnl)}`}
                      >
                        {fmtInr(h.day_pnl)}
                      </span>
                      <span className="text-[10px] text-muted uppercase tracking-wide leading-tight">
                        Day P&amp;L
                      </span>
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </GlassModal>
  );
}
