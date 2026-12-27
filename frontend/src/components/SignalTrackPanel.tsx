import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { RefreshCw } from "lucide-react";
import { api } from "@/api/client";
import { SegmentedControl, type SegmentedOption } from "@/components/SegmentedControl";
import type { SignalTrackItem, SignalTrackRow } from "@/types/api";

type Horizon = "5" | "20" | "60";

const HORIZONS: SegmentedOption<Horizon>[] = [
  { value: "5", label: "After 5 days" },
  { value: "20", label: "After 20 days" },
  { value: "60", label: "After 60 days" },
];

const VERDICT_CLASS: Record<string, string> = {
  Working: "text-emerald-600 dark:text-emerald-400 font-medium",
  "Not working": "text-red-600 dark:text-red-400 font-medium",
};

const pct = (v: number | null | undefined) => (v == null ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const share = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v)}%`);

function RecentResult({ item, horizon }: { item: SignalTrackItem; horizon: Horizon }) {
  const r = item.results[horizon];
  if (!r || r.status === "pending") return <span className="text-muted">waiting</span>;
  if (r.status === "split") return <span className="text-muted" title="Split or bonus inside the window">excluded</span>;
  if (r.status !== "ok" || r.ret == null) return <span className="text-muted">no price</span>;
  return <span className={r.ret > 0 ? "text-emerald-600 dark:text-emerald-400" : "text-red-600 dark:text-red-400"}>{pct(r.ret * 100)}</span>;
}

export function SignalTrackPanel() {
  const qc = useQueryClient();
  const [horizon, setHorizon] = useState<Horizon>("5");
  const [currentOnly, setCurrentOnly] = useState(false);
  const trackQ = useQuery({ queryKey: ["signal-track", currentOnly], queryFn: () => api.signalTrack(currentOnly) });
  const recordM = useMutation({
    mutationFn: () => api.recordSignalsNow(),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["signal-track"] }),
  });

  const data = trackQ.data;
  const rows: SignalTrackRow[] = (data?.summary ?? []).filter((r) => String(r.horizon) === horizon);

  return (
    <div className="card p-5 flex flex-col gap-4 min-w-0">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 max-w-3xl">
          <h2 className="text-lg font-semibold text-fg">Signal track record</h2>
          <p className="mt-1 text-sm text-muted leading-relaxed">
            What happened after the app flagged a stock. Entry is the next day's open. Recorded every weekday evening
            {data?.since ? `, since ${data.since}` : ""}.
          </p>
        </div>
        <button
          className="btn-ghost btn-sm min-h-[40px] sm:min-h-[34px] flex items-center gap-1.5"
          onClick={() => recordM.mutate()}
          disabled={recordM.isPending}
          title="The evening job does this automatically. Safe to press twice."
        >
          <RefreshCw size={12} className={recordM.isPending ? "animate-spin" : ""} aria-hidden />
          Record now
        </button>
      </div>

      <SegmentedControl<Horizon> value={horizon} onChange={setHorizon} options={HORIZONS} size="sm" aria-label="Holding period in trading days" />

      {data && (data.older_rule_signals > 0 || currentOnly) && (
        <label className="flex items-center gap-2 text-sm text-muted">
          <input type="checkbox" checked={currentOnly} onChange={(e) => setCurrentOnly(e.target.checked)} />
          Only signals made by today's scoring rules ({data.older_rule_signals} were made by older rules)
        </label>
      )}

      {trackQ.isLoading && <p className="text-sm text-muted">Loading…</p>}
      {trackQ.isError && <p className="text-sm text-red-600 dark:text-red-400">Could not load the track record.</p>}
      {data && data.total_signals === 0 && <p className="text-sm text-muted">No signals recorded yet. Press “Record now”.</p>}

      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm whitespace-nowrap">
            <thead>
              <tr className="text-left text-xs text-muted border-b border-line">
                <th className="py-2 pr-3 font-medium">Signal</th>
                <th className="py-2 px-3 font-medium text-right" title="Results in / signals recorded">Results</th>
                <th className="py-2 px-3 font-medium text-right" title="Share that did better than the typical watchlist stock (for Avoid signals: did worse)">Beat your list</th>
                <th className="py-2 px-3 font-medium text-right">Beat Nifty</th>
                <th className="py-2 px-3 font-medium text-right" title="Middle result, not the average">Median return</th>
                <th className="py-2 px-3 font-medium text-right">Median vs list</th>
                <th className="py-2 px-3 font-medium text-right" title="Setups only: how often the stop price was touched">Stop hit</th>
                <th className="py-2 pl-3 font-medium">Verdict</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.signal_type} className="border-b border-line/60">
                  <td className="py-2 pr-3 text-fg">
                    {r.label}
                    {r.direction === "avoid" && <span className="ml-1.5 text-xs text-muted">(avoid)</span>}
                  </td>
                  <td className="py-2 px-3 text-right tabular-nums">
                    {r.results}
                    <span className="text-muted"> / {r.signals}</span>
                  </td>
                  <td
                    className="py-2 px-3 text-right tabular-nums"
                    title={r.range_low_pct == null ? undefined : `Likely range ${share(r.range_low_pct)} to ${share(r.range_high_pct)}`}
                  >
                    {share(r.beat_list_pct)}
                  </td>
                  <td className="py-2 px-3 text-right tabular-nums">{share(r.beat_nifty_pct)}</td>
                  <td className="py-2 px-3 text-right tabular-nums">{pct(r.median_return_pct)}</td>
                  <td className="py-2 px-3 text-right tabular-nums">{pct(r.median_vs_list_pct)}</td>
                  <td className="py-2 px-3 text-right tabular-nums">{share(r.stop_hit_pct)}</td>
                  <td className={clsx("py-2 pl-3", VERDICT_CLASS[r.verdict] ?? "text-muted")}>{r.verdict}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {data && (
        <p className="text-xs text-muted leading-relaxed">
          No verdict until a signal has {data.min_results} results from {data.min_signal_days} different days. Signals from the same
          day move together, so treat early numbers with caution. Costs and taxes are not deducted. Not advice.
        </p>
      )}

      {data && data.recent.length > 0 && (
        <details>
          <summary className="cursor-pointer text-sm text-fg">Latest signals ({data.recent.length})</summary>
          <div className="mt-2 max-h-96 overflow-auto">
            <table className="w-full text-sm whitespace-nowrap">
              <tbody>
                {data.recent.map((i) => (
                  <tr key={`${i.source}-${i.signal_type}-${i.symbol}-${i.signal_date}`} className="border-b border-line/60">
                    <td className="py-1.5 pr-3 text-muted tabular-nums">{i.signal_date}</td>
                    <td className="py-1.5 px-3 text-fg font-medium">{i.symbol}</td>
                    <td className="py-1.5 px-3 text-muted">{i.label}</td>
                    <td className="py-1.5 pl-3 text-right tabular-nums">
                      <RecentResult item={i} horizon={horizon} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </div>
  );
}
