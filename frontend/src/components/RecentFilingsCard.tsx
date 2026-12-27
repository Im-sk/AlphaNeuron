/**
 * Recent company filings (NSE) of one stock, with AI key points where made.
 * Information only: filings do not change any score or rank.
 */

import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { StockFiling, StockWeek } from "@/types/filings";

const DOT = {
  good: { icon: "🟢", label: "Good news" },
  bad: { icon: "🔴", label: "Bad news" },
  none: { icon: "⚪", label: "No clear signal" },
};

const shortDay = (iso: string) => new Date(iso).toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
const signed = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;

/** Same words as the Telegram message. */
function weekLine(w: StockWeek | null): string {
  if (!w) return "";
  const big = Math.abs(w.big_pct) >= 5 ? ` (${signed(w.big_pct)} on ${shortDay(w.big_day)})` : "";
  const price = `${shortDay(w.from)} to ${shortDay(w.to)}: price ${signed(w.price_pct)}${big}`;
  if (w.delivery_x == null || w.peak_x == null || !w.peak_day) return `${price} · 📦 Delivery: no NSE figure`;
  const x = `${w.delivery_x.toFixed(1)}x usual`;
  const peak = `${w.peak_x.toFixed(1)}x`;
  let delivery: string;
  if (w.delivery_x >= 1.5) {
    delivery = `rising: ${x}${w.peak_x >= 2 ? `, most on ${shortDay(w.peak_day)} (${peak})` : ""}`;
  } else if (w.peak_x >= 2) {
    delivery = `jumped one day: ${peak} usual on ${shortDay(w.peak_day)}`;
  } else {
    delivery = `${w.delivery_x < 0.8 ? "low" : "normal"}: ${x}`;
  }
  return `${price} · 📦 Delivery ${delivery}`;
}

export function RecentFilingsCard({ symbol }: { symbol: string }) {
  const q = useQuery({
    queryKey: ["stock-filings", symbol],
    queryFn: () => api.stockFilings(symbol),
    staleTime: 10 * 60_000,
    enabled: Boolean(symbol),
  });
  const items = q.data?.items ?? [];

  let empty: string | null = null;
  if (q.isLoading) empty = "Loading…";
  else if (q.isError) empty = q.error instanceof Error ? q.error.message : "Unavailable";
  else if (items.length === 0) {
    empty = q.data?.followed
      ? "No important NSE filings stored yet. BSE-only companies are not covered."
      : "Filings are collected for holdings and watchlist stocks only.";
  }

  return (
    <section className="card p-4 sm:p-5 flex flex-col gap-3.5">
      <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
        <h3 className="text-sm font-semibold text-fg tracking-tight">Recent filings</h3>
        <span className="text-[11px] text-muted tabular-nums shrink-0">
          {symbol} · last 3 months · routine notices hidden
        </span>
      </div>
      {empty ? (
        <p className="text-xs text-muted">{empty}</p>
      ) : (
        <ul className="flex flex-col gap-2 max-h-96 overflow-y-auto">
          {items.map((f) => (
            <li key={f.id} className="glass-well px-3 py-2 flex flex-col gap-1">
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-xs font-medium text-fg">
                  <span role="img" aria-label={DOT[f.verdict ?? "none"].label} title={DOT[f.verdict ?? "none"].label}>
                    {DOT[f.verdict ?? "none"].icon}
                  </span>{" "}
                  {f.short ?? f.category}
                  {f.big ? <span className="ml-1.5 text-[11px] font-semibold uppercase">Big</span> : null}
                  {f.falling || f.rising ? (
                    <span className="ml-1.5 text-[11px] font-normal text-muted">
                      {f.falling ? "downtrend over months" : "uptrend over months"}
                    </span>
                  ) : null}
                </span>
                <span className="text-[11px] text-muted tabular-nums shrink-0">
                  {new Date(f.filed_at).toLocaleDateString("en-IN", { day: "2-digit", month: "short" })}
                  {f.url ? (
                    <>
                      {" · "}
                      <a href={f.url} target="_blank" rel="noreferrer" className="text-brand hover:underline">
                        filing
                      </a>
                    </>
                  ) : null}
                </span>
              </div>
              {f.short || f.week ? (
                <p className="text-[11px] text-muted tabular-nums">
                  {[f.short ? f.category : "", weekLine(f.week)].filter(Boolean).join(" · ")}
                </p>
              ) : null}
              {f.points.length > 0 ? (
                <ul className="list-disc pl-4 text-xs text-fg leading-relaxed">
                  {f.points.map((p) => (
                    <li key={p}>{p}</li>
                  ))}
                </ul>
              ) : f.headline !== f.category ? (
                <p className="text-xs text-muted leading-relaxed">{f.headline}</p>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      {empty ? null : (
        <p className="text-[11px] text-muted">
          🟢 good news · 🔴 bad news · ⚪ no clear signal. A colour shows only when the AI and the app&apos;s rules
          agree. It describes the news, not where the price will go. Uptrend / downtrend: price against its 50 and
          200-day averages before the news; good news in a downtrend often did not hold. Price and 📦 delivery run from a
          week before the filing to up to a week after, as news is often out first. Rising delivery means the market
          noticed, not that the price will keep rising.
        </p>
      )}
    </section>
  );
}
