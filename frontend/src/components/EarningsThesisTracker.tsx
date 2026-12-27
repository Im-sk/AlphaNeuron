import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowLeft, ChevronRight, Plus } from "lucide-react";
import { earningsThesisApi } from "@/api/earningsThesisApi";
import { ScoreRing } from "@/components/ui";
import type { ScoreRingTone } from "@/components/ui";
import type {
  GuidanceInput,
  GuidanceItemEval,
  ThesisColor,
  ThesisRules,
  ThesisStatus,
} from "@/types/earningsThesis";

interface Props {
  /** With a symbol: guidance items for one company. Without: portfolio overview. */
  symbol?: string;
  /** Account selection string ("all" or comma ids) for the overview. */
  selection?: string;
  /** Optional: clicking an overview row. */
  onSelectSymbol?: (symbol: string) => void;
}

type OverviewFilter = "all" | "intact" | "watch" | "at_risk" | "none";

const DOT: Record<string, string> = {
  green: "bg-pos",
  yellow: "bg-warn",
  red: "bg-neg",
  unknown: "bg-muted/50",
  none: "bg-muted/40",
};

const CHIP: Record<string, string> = {
  green: "chip chip-pos",
  yellow: "chip chip-warn",
  red: "chip chip-neg",
  unknown: "chip chip-neutral",
  none: "chip chip-neutral",
};

const STATUS_LABEL: Record<ThesisStatus, string> = {
  intact: "Thesis intact",
  watch: "Watch",
  at_risk: "At risk",
  unknown: "Unknown",
  none: "No guidance",
};

function Dot({ c }: { c: string }) {
  return <span className={clsx("inline-block h-2 w-2 rounded-full shrink-0", DOT[c] ?? DOT.unknown)} />;
}

function Chip({ c }: { c: ThesisColor }) {
  return (
    <span className={clsx(CHIP[c] ?? CHIP.unknown, "font-semibold uppercase")}>
      {c === "green" ? "G" : c === "yellow" ? "Y" : c === "red" ? "R" : "?"}
    </span>
  );
}

function StatusChip({ color, status }: { color: string; status: ThesisStatus }) {
  return (
    <span className={CHIP[color] ?? CHIP.unknown}>
      <Dot c={color} />
      {STATUS_LABEL[status]}
    </span>
  );
}

function fmtVal(v: number | null | undefined, unit?: string): string {
  if (v == null) return "—";
  const s =
    Math.abs(v) >= 1000
      ? v.toLocaleString("en-IN", { maximumFractionDigits: 0 })
      : v.toFixed(2);
  return unit ? `${s}${unit === "%" ? "%" : unit === "x" ? "x" : ""}` : s;
}

function GyrBar({ counts }: { counts: Record<ThesisColor, number> }) {
  const g = counts.green ?? 0;
  const y = counts.yellow ?? 0;
  const r = counts.red ?? 0;
  const u = counts.unknown ?? 0;
  const graded = g + y + r;
  const total = graded + u;

  return (
    <div className="inline-flex items-center gap-2.5">
      <div
        className="flex h-2 w-24 shrink-0 overflow-hidden rounded-full"
        style={{ background: "var(--track-bg)" }}
        title={`${g} green · ${y} yellow · ${r} red${u > 0 ? ` · ${u} ungraded` : ""}`}
      >
        {total > 0 ? (
          <>
            {g > 0 ? <div className="h-full bg-pos" style={{ width: `${(g / total) * 100}%` }} /> : null}
            {y > 0 ? <div className="h-full bg-warn" style={{ width: `${(y / total) * 100}%` }} /> : null}
            {r > 0 ? <div className="h-full bg-neg" style={{ width: `${(r / total) * 100}%` }} /> : null}
            {u > 0 ? <div className="h-full bg-muted/35" style={{ width: `${(u / total) * 100}%` }} /> : null}
          </>
        ) : null}
      </div>
      <span className="text-[11px] tabular-nums whitespace-nowrap">
        <span className={clsx("font-medium", g > 0 ? "text-pos-strong dark:text-pos" : "text-muted")}>
          {g}
        </span>
        <span className="text-muted/60">/</span>
        <span className={clsx("font-medium", y > 0 ? "text-warn-strong dark:text-warn" : "text-muted")}>
          {y}
        </span>
        <span className="text-muted/60">/</span>
        <span className={clsx("font-medium", r > 0 ? "text-neg-strong dark:text-neg" : "text-muted")}>
          {r}
        </span>
      </span>
    </div>
  );
}

function TargetBar({ item }: { item: GuidanceItemEval }) {
  const a = item.actual?.value;
  const t = item.target_value;
  if (a == null || !t) {
    return (
      <div
        className="relative h-2 w-full rounded-full"
        style={{ background: "var(--track-bg)" }}
      >
        <div
          className="absolute -top-0.5 h-3 w-0.5 rounded-full bg-fg/30"
          style={{ left: "80%" }}
          title="Target"
        />
      </div>
    );
  }
  const lower = item.direction === "lower";
  const ratio = lower ? (a === 0 ? 1 : t / a) : a / t;
  const pct = Math.max(0, Math.min(ratio, 1.25)) * 80;
  return (
    <div
      className="relative h-2 w-full rounded-full"
      style={{ background: "var(--track-bg)" }}
    >
      <div
        className={clsx("h-2 rounded-full transition-[width] duration-300", DOT[item.status] ?? DOT.unknown)}
        style={{ width: `${pct}%` }}
      />
      <div
        className="absolute -top-0.5 h-3 w-0.5 rounded-full bg-fg/70"
        style={{ left: "80%" }}
        title="Target"
      />
    </div>
  );
}

function ringToneFromColor(color: string | undefined): ScoreRingTone {
  if (color === "green") return "pos";
  if (color === "yellow") return "warn";
  if (color === "red") return "neg";
  return "auto";
}

const EMPTY: GuidanceInput = { metric: "revenue_growth_pct", period: "FY27", target_value: 0 };

export function EarningsThesisTracker({ symbol, selection = "all", onSelectSymbol }: Props) {
  const qc = useQueryClient();
  const [drill, setDrill] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<OverviewFilter>("all");
  const active = symbol ?? drill ?? undefined;

  const overviewQ = useQuery({
    queryKey: ["earnings-thesis-overview", selection],
    queryFn: () => earningsThesisApi.overview(selection),
    enabled: !active,
    staleTime: 60_000,
  });
  const companyQ = useQuery({
    queryKey: ["earnings-thesis-company", active],
    queryFn: () => earningsThesisApi.company(active as string),
    enabled: !!active,
    staleTime: 30_000,
  });

  const [editId, setEditId] = useState<number | "new" | null>(null);
  const [form, setForm] = useState<GuidanceInput>(EMPTY);
  const [actualFor, setActualFor] = useState<number | null>(null);
  const [actualVal, setActualVal] = useState("");

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["earnings-thesis-company"] });
    void qc.invalidateQueries({ queryKey: ["earnings-thesis-overview"] });
  };
  const save = useMutation({
    mutationFn: () =>
      editId === "new"
        ? earningsThesisApi.addGuidance(active as string, form)
        : earningsThesisApi.updateGuidance(editId as number, form),
    onSuccess: () => {
      setEditId(null);
      refresh();
    },
  });
  const del = useMutation({
    mutationFn: (id: number) => earningsThesisApi.deleteGuidance(id),
    onSuccess: refresh,
  });
  const actual = useMutation({
    mutationFn: (p: { id: number; value: number | null }) =>
      earningsThesisApi.setActual(p.id, { value: p.value, asof: new Date().toISOString().slice(0, 10) }),
    onSuccess: () => {
      setActualFor(null);
      setActualVal("");
      refresh();
    },
  });

  const pick = (s: string) => {
    if (onSelectSymbol) onSelectSymbol(s);
    else setDrill(s);
  };

  // ---------------- Overview ----------------
  if (!active) {
    const rows = overviewQ.data?.companies ?? [];
    const intact = rows.filter((r) => r.thesis_status === "intact").length;
    const watch = rows.filter((r) => r.thesis_status === "watch").length;
    const atRisk = rows.filter((r) => r.thesis_status === "at_risk").length;
    const tracked = intact + watch + atRisk;
    const noGuidance = rows.length - tracked;
    const intactPct = tracked > 0 ? (intact / tracked) * 100 : null;

    const filterOptions: Array<{ key: OverviewFilter; label: string; count: number }> = [
      { key: "all", label: "All", count: rows.length },
      { key: "intact", label: "Intact", count: intact },
      { key: "watch", label: "Watch", count: watch },
      { key: "at_risk", label: "At risk", count: atRisk },
      { key: "none", label: "No guidance", count: noGuidance },
    ];

    const filteredRows =
      statusFilter === "all"
        ? rows
        : statusFilter === "none"
          ? rows.filter((r) => r.thesis_status === "none" || r.thesis_status === "unknown")
          : rows.filter((r) => r.thesis_status === statusFilter);

    return (
      <section className="card-data overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-line px-4 py-3.5 sm:px-5 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-center gap-3.5 min-w-0">
            <ScoreRing
              value={intactPct}
              size={52}
              strokeWidth={4.5}
              displayValue={intactPct != null ? `${Math.round(intactPct)}%` : "—"}
              tone={intactPct == null ? "neutral" : atRisk > 0 ? "warn" : "pos"}
              ariaLabel="Portfolio thesis intact percentage"
            />
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h3 className="text-sm font-semibold text-fg tracking-tight">Earnings Thesis</h3>
                {tracked > 0 ? (
                  <span className="chip chip-neutral text-[10px] tabular-nums">
                    {tracked} tracked
                  </span>
                ) : null}
              </div>
              <p className="mt-0.5 text-xs text-muted tabular-nums truncate">
                {intact} intact · {watch} watch · {atRisk} at risk · {noGuidance} untracked
              </p>
            </div>
          </div>

          <div
            className="glass-well inline-flex flex-wrap items-center gap-0.5 rounded-2xl p-0.5 sm:rounded-full self-start lg:self-auto"
            role="tablist"
            aria-label="Filter companies by thesis status"
          >
            {filterOptions.map((opt) => {
              const isActive = statusFilter === opt.key;
              return (
                <button
                  key={opt.key}
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  onClick={() => setStatusFilter(opt.key)}
                  className={clsx(
                    "inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium transition-colors whitespace-nowrap",
                    isActive
                      ? "bg-brand text-on-brand shadow-sm"
                      : "text-muted hover:text-fg"
                  )}
                >
                  <span>{opt.label}</span>
                  {rows.length > 0 ? (
                    <span
                      className={clsx(
                        "tabular-nums text-[10px]",
                        isActive ? "text-on-brand/80" : "text-muted/75"
                      )}
                    >
                      {opt.count}
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>
        </div>

        <div className="max-h-[480px] min-h-[220px] overflow-auto">
          {overviewQ.isLoading ? (
            <p className="p-5 text-xs text-muted">Loading…</p>
          ) : null}
          {overviewQ.isError ? (
            <p className="p-5 text-xs text-neg-strong dark:text-neg">
              {(overviewQ.error as Error).message}
            </p>
          ) : null}
          {overviewQ.isSuccess && !rows.length ? (
            <p className="p-5 text-xs text-muted">
              No holdings or guidance yet. Open a stock and add guidance.
            </p>
          ) : null}
          {rows.length > 0 && !filteredRows.length ? (
            <div className="flex items-center justify-between gap-3 p-5 text-xs text-muted">
              <span>No companies match the selected thesis filter.</span>
              <button
                type="button"
                className="btn-ghost btn-sm"
                onClick={() => setStatusFilter("all")}
              >
                Show all
              </button>
            </div>
          ) : null}
          {filteredRows.length ? (
            <table className="w-full min-w-[640px] text-sm">
              <thead className="sticky top-0 z-10 bg-table-sticky shadow-sticky">
                <tr className="border-b border-line text-left text-[11px] uppercase tracking-wide text-muted">
                  <th className="bg-table-sticky py-2.5 pl-4 pr-3 font-medium sm:pl-5">Symbol</th>
                  <th className="bg-table-sticky py-2.5 px-3 font-medium">Thesis</th>
                  <th className="bg-table-sticky py-2.5 px-3 font-medium">G / Y / R</th>
                  <th className="bg-table-sticky py-2.5 px-3 font-medium text-right">Items</th>
                  <th className="bg-table-sticky py-2.5 px-3 font-medium">200 DMA</th>
                  <th className="bg-table-sticky py-2.5 pl-3 pr-2 text-right font-medium">From 52w high</th>
                  <th className="bg-table-sticky py-2.5 pl-1 pr-3 w-8 sm:pr-4" aria-label="Open" />
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {filteredRows.map((r) => (
                  <tr
                    key={r.symbol}
                    className="group cursor-pointer tr-hover"
                    onClick={() => pick(r.symbol)}
                  >
                    <td className="py-2.5 pl-4 pr-3 font-semibold text-fg sm:pl-5">
                      <span className="inline-flex items-center gap-1.5">
                        {r.symbol}
                        {r.held ? <span className="chip chip-neutral text-[10px]">held</span> : null}
                      </span>
                    </td>
                    <td className="py-2.5 px-3">
                      <StatusChip color={r.color} status={r.thesis_status} />
                    </td>
                    <td className="py-2.5 px-3">
                      <GyrBar counts={r.counts} />
                    </td>
                    <td className="py-2.5 px-3 text-right text-xs tabular-nums text-fg">
                      {r.item_count}
                    </td>
                    <td className="py-2.5 px-3 text-xs">
                      {r.above_200 == null ? (
                        <span className="text-muted">—</span>
                      ) : r.above_200 ? (
                        <span className="chip chip-pos">Above</span>
                      ) : (
                        <span className="chip chip-neg">Below</span>
                      )}
                    </td>
                    <td className="py-2.5 pl-3 pr-2 text-right text-xs tabular-nums text-fg">
                      {r.pct_from_52w_high == null ? (
                        <span className="text-muted">—</span>
                      ) : (
                        `${r.pct_from_52w_high.toFixed(1)}%`
                      )}
                    </td>
                    <td className="py-2.5 pl-1 pr-3 text-right sm:pr-4">
                      <ChevronRight
                        className="ml-auto h-4 w-4 text-muted/50 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-fg"
                        aria-hidden="true"
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}
        </div>
      </section>
    );
  }

  // ---------------- Company ----------------
  const c = companyQ.data;
  const rules: ThesisRules | undefined = c?.rules;
  const metricKeys = rules ? Object.keys(rules.metrics) : ["revenue_growth_pct"];
  const ps = c?.price_structure;

  const greenCount = c?.rollup.counts.green ?? 0;
  const yellowCount = c?.rollup.counts.yellow ?? 0;
  const redCount = c?.rollup.counts.red ?? 0;
  const gradedCount = greenCount + yellowCount + redCount;
  const passRate = gradedCount > 0 ? (greenCount / gradedCount) * 100 : null;

  const startEdit = (it?: GuidanceItemEval) => {
    setEditId(it ? it.id : "new");
    setForm(
      it
        ? {
            metric: it.metric,
            period: it.period,
            target_value: it.target_value,
            target_high: it.target_high,
            weight: it.weight,
            miss_band: it.miss_band,
            source_note: it.source_note,
            source_date: it.source_date,
            thesis_note: it.thesis_note,
          }
        : EMPTY
    );
  };
  const num = (v: string) => (v.trim() === "" ? null : Number(v));

  return (
    <section className="card-data p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-3.5">
        <div className="flex items-center gap-3 min-w-0">
          {!symbol ? (
            <button
              type="button"
              className="btn-ghost btn-sm rounded-full shrink-0"
              onClick={() => {
                setEditId(null);
                setActualFor(null);
                setDrill(null);
              }}
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              Back
            </button>
          ) : null}

          <ScoreRing
            value={passRate}
            size={48}
            strokeWidth={4.5}
            displayValue={passRate != null ? `${Math.round(passRate)}%` : "—"}
            tone={passRate == null ? "neutral" : ringToneFromColor(c?.rollup.color)}
            ariaLabel={`${active} guidance pass rate`}
          />

          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold text-fg tracking-tight">{active}</h3>
              {c ? (
                <StatusChip color={c.rollup.color} status={c.rollup.thesis_status} />
              ) : null}
              {gradedCount > 0 ? (
                <span className="text-[11px] text-muted tabular-nums">
                  {greenCount}/{gradedCount} passing
                </span>
              ) : null}
            </div>

            {ps?.available ? (
              <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                {ps.above_200 != null ? (
                  <span className={ps.above_200 ? "chip chip-pos" : "chip chip-neg"}>
                    200 DMA: {ps.above_200 ? "Above" : "Below"}
                  </span>
                ) : null}
                {ps.above_50 != null ? (
                  <span className="chip chip-neutral">
                    50 DMA: {ps.above_50 ? "Above" : "Below"}
                  </span>
                ) : null}
                {ps.pct_from_52w_high != null ? (
                  <span className="chip chip-neutral tabular-nums">
                    {ps.pct_from_52w_high.toFixed(1)}% from 52w high
                  </span>
                ) : null}
                {ps.stale ? (
                  <span className="chip chip-warn">Price stale</span>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>

        <button
          type="button"
          className="btn-primary btn-sm rounded-full shrink-0"
          onClick={() => startEdit()}
        >
          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          Add guidance
        </button>
      </div>

      {c?.rollup.reasons.length ? (
        <p className="mt-2.5 text-xs text-muted leading-relaxed">
          {c.rollup.reasons.join(" · ")}
        </p>
      ) : null}

      {editId != null ? (
        <div
          className={clsx(
            "glass-well mt-3 grid gap-2.5 p-3.5 text-xs",
            symbol ? "grid-cols-2" : "grid-cols-2 md:grid-cols-4"
          )}
        >
          <select
            className="input-base text-xs"
            value={form.metric}
            onChange={(e) => setForm({ ...form, metric: e.target.value })}
          >
            {metricKeys.map((k) => (
              <option key={k} value={k}>
                {rules?.metrics[k]?.label ?? k}
              </option>
            ))}
          </select>
          <input
            className="input-base text-xs"
            placeholder="Period (FY27 / Q2FY27)"
            maxLength={8}
            value={form.period}
            onChange={(e) => setForm({ ...form, period: e.target.value.toUpperCase() })}
          />
          <input
            className="input-base text-xs"
            placeholder="Target"
            type="number"
            value={form.target_value}
            onChange={(e) => setForm({ ...form, target_value: Number(e.target.value) })}
          />
          <input
            className="input-base text-xs"
            placeholder="Range high (opt.)"
            type="number"
            value={form.target_high ?? ""}
            onChange={(e) => setForm({ ...form, target_high: num(e.target.value) })}
          />
          <select
            className="input-base text-xs"
            value={form.weight ?? 1}
            onChange={(e) => setForm({ ...form, weight: Number(e.target.value) })}
          >
            {[1, 2, 3, 4, 5].map((w) => (
              <option key={w} value={w}>
                Weight {w}
              </option>
            ))}
          </select>
          <input
            className="input-base text-xs"
            placeholder="Miss band (opt.)"
            type="number"
            value={form.miss_band ?? ""}
            onChange={(e) => setForm({ ...form, miss_band: num(e.target.value) })}
          />
          <input
            className="input-base col-span-2 text-xs"
            placeholder="Source note"
            maxLength={500}
            value={form.source_note ?? ""}
            onChange={(e) => setForm({ ...form, source_note: e.target.value })}
          />
          <input
            className="input-base col-span-2 text-xs"
            placeholder="Thesis note"
            maxLength={1000}
            value={form.thesis_note ?? ""}
            onChange={(e) => setForm({ ...form, thesis_note: e.target.value })}
          />
          <input
            className="input-base text-xs"
            type="date"
            value={form.source_date ?? ""}
            onChange={(e) => setForm({ ...form, source_date: e.target.value || null })}
          />
          <div
            className={clsx(
              "col-span-2 flex flex-wrap items-center gap-2",
              !symbol && "md:col-span-3"
            )}
          >
            <button
              type="button"
              className="btn-primary btn-sm"
              disabled={save.isPending}
              onClick={() => save.mutate()}
            >
              {save.isPending ? "Saving…" : "Save"}
            </button>
            <button
              type="button"
              className="btn-ghost btn-sm"
              onClick={() => setEditId(null)}
            >
              Cancel
            </button>
            {save.isError ? (
              <span className="text-neg-strong dark:text-neg">
                {(save.error as Error).message}
              </span>
            ) : null}
          </div>
        </div>
      ) : null}

      <div className="mt-3.5 max-h-[480px] min-h-[200px] overflow-auto">
        {companyQ.isLoading ? <p className="text-xs text-muted">Loading…</p> : null}
        {companyQ.isError ? (
          <p className="text-xs text-neg-strong dark:text-neg">
            {(companyQ.error as Error).message}
          </p>
        ) : null}
        {c && !c.items.length ? (
          <p className="glass-well p-4 text-xs text-muted">
            No guidance yet. Add management guidance to start tracking.
          </p>
        ) : null}
        {c?.items.length ? (
          <div
            className={clsx(
              "grid",
              symbol ? "grid-cols-1 gap-2.5" : "grid-cols-1 md:grid-cols-2 gap-3"
            )}
          >
            {c.items.map((it) => (
              <div key={it.id} className="glass-well p-3.5 flex flex-col gap-2 text-xs">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                    <Chip c={it.status} />
                    <span className="font-semibold text-fg leading-snug">
                      {it.label ?? it.metric}
                    </span>
                    <span className="chip chip-neutral text-[10px]">{it.period}</span>
                    {it.weight > 1 ? (
                      <span className="text-[10px] text-muted tabular-nums">w{it.weight}</span>
                    ) : null}
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <button
                      type="button"
                      className="btn-ghost btn-sm"
                      onClick={() => {
                        setActualFor(it.id);
                        setActualVal(it.actual_value?.toString() ?? "");
                      }}
                    >
                      Actual
                    </button>
                    <button
                      type="button"
                      className="btn-ghost btn-sm"
                      onClick={() => startEdit(it)}
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      className="btn-ghost btn-sm hover:text-neg-strong dark:hover:text-neg"
                      onClick={() => {
                        if (window.confirm("Delete this guidance item?")) del.mutate(it.id);
                      }}
                    >
                      Delete
                    </button>
                  </div>
                </div>

                <div className="flex items-baseline justify-between gap-3 tabular-nums">
                  <div>
                    <span className="text-[11px] text-muted">Target </span>
                    <strong className="font-semibold text-fg">
                      {fmtVal(it.target_value, it.unit)}
                      {it.target_high != null ? `–${fmtVal(it.target_high, it.unit)}` : ""}
                    </strong>
                  </div>
                  <div className="text-right">
                    <span className="text-[11px] text-muted">Actual </span>
                    <strong className="font-semibold text-fg">
                      {fmtVal(it.actual?.value, it.unit)}
                    </strong>
                    {it.actual?.stale ? (
                      <span className="text-warn-strong dark:text-warn"> (stale)</span>
                    ) : null}
                  </div>
                </div>

                <TargetBar item={it} />

                <p className="text-[11px] text-muted leading-relaxed">
                  {it.reason}
                  {it.actual?.basis ? ` · ${it.actual.basis.replace(/_/g, " ")}` : ""}
                  {it.actual?.confidence === "low" ? " · proxy" : ""}
                </p>

                {it.thesis_note || it.source_note || it.source_date ? (
                  <div className="border-t border-line/70 pt-2 text-[11px] text-muted space-y-0.5 leading-relaxed">
                    {it.thesis_note ? (
                      <p className="text-fg/80">{it.thesis_note}</p>
                    ) : null}
                    {it.source_note || it.source_date ? (
                      <p className="text-muted/85">
                        {[it.source_note, it.source_date].filter(Boolean).join(" · ")}
                      </p>
                    ) : null}
                  </div>
                ) : null}

                {actualFor === it.id ? (
                  <div className="flex flex-wrap items-center gap-2 border-t border-line pt-2.5">
                    <input
                      className="input-base w-28 text-xs"
                      type="number"
                      placeholder="Actual"
                      value={actualVal}
                      onChange={(e) => setActualVal(e.target.value)}
                    />
                    <button
                      type="button"
                      className="btn-primary btn-sm"
                      disabled={actual.isPending}
                      onClick={() => actual.mutate({ id: it.id, value: num(actualVal) })}
                    >
                      {actualVal.trim() === "" ? "Clear" : "Set"}
                    </button>
                    <button
                      type="button"
                      className="btn-ghost btn-sm"
                      onClick={() => setActualFor(null)}
                    >
                      Cancel
                    </button>
                    {actual.isError ? (
                      <span className="text-neg-strong dark:text-neg">
                        {(actual.error as Error).message}
                      </span>
                    ) : null}
                  </div>
                ) : null}
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </section>
  );
}

export default EarningsThesisTracker;
