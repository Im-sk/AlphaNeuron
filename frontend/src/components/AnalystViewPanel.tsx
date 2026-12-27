import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { RefreshCw } from "lucide-react";
import { api } from "@/api/client";
import { SegmentedControl, type SegmentedOption } from "@/components/SegmentedControl";
import type { AnalystViewRow } from "@/types/api";

type Show = "flags" | "held" | "all";

const SHOW: SegmentedOption<Show>[] = [
  { value: "flags", label: "Disagreements" },
  { value: "held", label: "My holdings" },
  { value: "all", label: "All stocks" },
];

const FLAG: Record<NonNullable<AnalystViewRow["flag"]>, { label: string; className: string }> = {
  app_keener: { label: "App is more positive", className: "text-amber-600 dark:text-amber-400" },
  analysts_keener: { label: "Analysts are more positive", className: "text-sky-600 dark:text-sky-400" },
};

const money = (v: number | null) => (v == null ? "–" : v.toLocaleString("en-IN", { maximumFractionDigits: v < 100 ? 2 : 0 }));
const signed = (v: number | null) => (v == null ? "–" : `${v > 0 ? "+" : ""}${Math.round(v)}%`);

export function AnalystViewPanel() {
  const qc = useQueryClient();
  const [show, setShow] = useState<Show>("flags");
  const viewQ = useQuery({
    queryKey: ["analyst-view"],
    queryFn: () => api.analystView(),
    refetchInterval: (q) => (q.state.data?.refresh.running ? 5000 : false),
  });
  const refreshM = useMutation({
    mutationFn: () => api.refreshAnalystView(),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["analyst-view"] }),
  });

  const data = viewQ.data;
  const all = data?.rows ?? [];
  const rows = all.filter((r) => (show === "flags" ? r.flag : show === "held" ? r.held : true));
  const running = !!data?.refresh.running || refreshM.isPending;
  const covered = data ? all.filter((r) => r.analysts >= data.min_analysts).length : 0;
  const unchecked = all.filter((r) => !r.checked).length;
  const lastChecked = all.reduce<string | null>((m, r) => (r.checked && r.as_of && (!m || r.as_of > m) ? r.as_of : m), null);

  return (
    <div className="card p-5 flex flex-col gap-4 min-w-0">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 max-w-3xl">
          <h2 className="text-lg font-semibold text-fg">Analyst view</h2>
          <p className="mt-1 text-sm text-muted leading-relaxed">
            Where analysts' target prices and the app disagree about your stocks. A flag says where to look, not who is right.
          </p>
        </div>
        <button
          className="btn-ghost btn-sm min-h-[40px] sm:min-h-[34px] flex items-center gap-1.5"
          onClick={() => refreshM.mutate()}
          disabled={running}
          title="Fetches analyst data for every held and watched stock. Also runs every Sunday."
        >
          <RefreshCw size={12} className={running ? "animate-spin" : ""} aria-hidden />
          {running && data?.refresh.total ? `Checking ${data.refresh.done}/${data.refresh.total}` : "Refresh"}
        </button>
      </div>

      <SegmentedControl<Show> value={show} onChange={setShow} options={SHOW} size="sm" aria-label="Which stocks to show" />

      {viewQ.isLoading && <p className="text-sm text-muted">Loading…</p>}
      {viewQ.isError && <p className="text-sm text-red-600 dark:text-red-400">Could not load the analyst view.</p>}
      {data && (
        <p className="text-xs text-muted">
          {covered} of {all.length} stocks have at least {data.min_analysts} analysts
          {unchecked > 0 ? ` · ${unchecked} not checked yet, press Refresh` : ""}
          {lastChecked ? ` · last checked ${lastChecked}` : ""}
        </p>
      )}
      {data && rows.length === 0 && (
        <p className="text-sm text-muted">{show === "flags" ? "No disagreements right now." : "No stocks to show."}</p>
      )}

      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm whitespace-nowrap">
            <thead>
              <tr className="text-left text-xs text-muted border-b border-line">
                <th className="py-2 pr-3 font-medium">Stock</th>
                <th className="py-2 px-3 font-medium" title="Holdings: recommendation. Watchlist: phase and price trend">Your app says</th>
                <th className="py-2 px-3 font-medium text-right" title="Latest daily close">Price</th>
                <th className="py-2 px-3 font-medium text-right" title="Average of analysts' target prices">Analyst target</th>
                <th className="py-2 px-3 font-medium text-right" title="Target compared with the price">Gap</th>
                <th className="py-2 px-3 font-medium text-right">Analysts</th>
                <th className="py-2 px-3 font-medium text-right" title="Analysts' expected earnings growth for next year">Profit growth next yr</th>
                <th className="py-2 pl-3 font-medium">Flag</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.symbol} className={clsx("border-b border-line/60", r.analysts < (data?.min_analysts ?? 0) && "text-muted")}>
                  <td className="py-2 pr-3">
                    <span className="font-medium text-fg">{r.symbol}</span>
                    {r.held && <span className="ml-1.5 text-xs text-muted">held</span>}
                  </td>
                  <td className="py-2 px-3">{r.app_view}</td>
                  <td className="py-2 px-3 text-right tabular-nums">{money(r.price)}</td>
                  <td className="py-2 px-3 text-right tabular-nums">{money(r.target)}</td>
                  <td className="py-2 px-3 text-right tabular-nums">{signed(r.gap_pct)}</td>
                  <td className="py-2 px-3 text-right tabular-nums">{r.checked ? r.analysts : "–"}</td>
                  <td className="py-2 px-3 text-right tabular-nums">{signed(r.profit_growth_next_pct)}</td>
                  <td className={clsx("py-2 pl-3", r.flag ? FLAG[r.flag].className : "text-muted")}>{r.flag ? FLAG[r.flag].label : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {data && (
        <p className="text-xs text-muted leading-relaxed">
          Analysts count as positive when their target is {data.positive_gap_pct}% or more above the price, and negative when it is{" "}
          {Math.abs(data.negative_gap_pct)}% or more below. No flag with fewer than {data.min_analysts} analysts. After a sharp fall or
          rise, targets are often out of date. Data from Yahoo. Flags are recorded in Track Record. Not advice.
        </p>
      )}
    </div>
  );
}
