import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Crosshair, Save, Trash2, CheckCircle2, AlertTriangle, Search, Loader2 } from "lucide-react";
import { InfoButton, InfoDivider, InfoSection } from "@/components/InfoButton";
import { SegmentedControl } from "@/components/SegmentedControl";
import { ScoreRing } from "@/components/ui";
import clsx from "clsx";
import { api } from "@/api/client";
import { fmtInr, fmtNum, fmtPct, signClass } from "@/lib/format";
import type { HoldingDetail, TradePlan, WatchlistMetric } from "@/types/api";
import { useWatchlistMetrics } from "@/hooks/useWatchlistMetrics";

/** Parse a numeric input; returns null for empty/invalid. */
function num(s: string): number | null {
  const v = parseFloat(s);
  return Number.isFinite(v) && v > 0 ? v : null;
}

/** Format a numeric suggestion cleanly for decimal inputs (no grouping commas). */
function fmtInputPrice(v: number): string {
  const rounded = Math.round(v * 100) / 100;
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(2);
}

// ── Shared sizing math ────────────────────────────────────────────────────────

interface SizingResult {
  riskPerShare: number;
  qty: number;
  positionCost: number;
  amountAtRisk: number;
  targets: { r: number; price: number }[];
}

function computeSizing(
  capital: number,
  riskPct: number,
  entry: number,
  stop: number
): SizingResult | null {
  const riskPerShare = entry - stop;
  if (riskPerShare <= 0) return null;
  const riskBudget = (capital * riskPct) / 100;
  const qty = Math.floor(riskBudget / riskPerShare);
  if (qty <= 0) return null;
  return {
    riskPerShare,
    qty,
    positionCost: qty * entry,
    amountAtRisk: qty * riskPerShare,
    targets: [1, 2, 3].map((r) => ({ r, price: entry + r * riskPerShare })),
  };
}

// ── Info popover ──────────────────────────────────────────────────────────────

function PlannerInfo() {
  return (
    <InfoButton width={340}>
      <InfoSection title="Position & Exit Planner">
        A pre-trade calculator that turns your risk budget into a precise position size — and an exit plan tracker for existing holdings. No broker integration, no auto-execution.
      </InfoSection>
      <InfoDivider />
      <InfoSection title="New Trade tab">
        Enter: capital available, risk % per trade, entry price, stop price → get: quantity, position cost, amount at risk, 1R / 2R / 3R targets. Save to DB for tracking.
      </InfoSection>
      <InfoSection title="Holding Exits tab">
        Pick an existing holding → set stop and target → see risk:reward ratio and exact distances from current price. Save the plan so you get live status updates.
      </InfoSection>
      <InfoSection title="Saved plans">
        Plans show live status: On plan / Near stop / STOP HIT / TARGET HIT. Mark closed when done.
      </InfoSection>
      <InfoDivider />
      <InfoSection title="R-multiples">
        1R = your original risk amount. 2R = 2× risk as profit target. 3R = 3× risk. Professional traders size for at least 2R to keep win-rate requirements low.
      </InfoSection>
    </InfoButton>
  );
}

// ── Visual Price Ladder (STOP → ENTRY → 1R → 2R → 3R) ─────────────────────────

function PriceLadder({
  stop,
  entry,
  targets,
}: {
  stop: number;
  entry: number;
  targets: { r: number; price: number }[];
}) {
  const stopPct = ((stop - entry) / entry) * 100;
  const milestones = [
    {
      key: "stop",
      label: "STOP",
      price: stop,
      delta: `${fmtNum(stopPct, 1)}%`,
      posPct: 0,
      dotCls: "bg-neg w-2.5 h-2.5",
      labelCls: "text-neg-strong dark:text-neg",
      deltaCls: "text-neg-strong/85 dark:text-neg/85",
    },
    {
      key: "entry",
      label: "ENTRY",
      price: entry,
      delta: "Base",
      posPct: 25,
      dotCls: "bg-brand w-3 h-3",
      labelCls: "text-brand",
      deltaCls: "text-muted",
    },
    ...targets.map((t, idx) => ({
      key: `${t.r}r`,
      label: `${t.r}R`,
      price: t.price,
      delta: `+${fmtNum(((t.price - entry) / entry) * 100, 1)}%`,
      posPct: 50 + idx * 25,
      dotCls: "bg-pos w-2.5 h-2.5",
      labelCls: "text-pos-strong dark:text-pos",
      deltaCls: "text-pos-strong dark:text-pos font-medium",
    })),
  ];

  return (
    <div className="space-y-2.5 pt-2 border-t border-line">
      <div className="flex items-center justify-between gap-2">
        <span className="kpi-label">Price ladder</span>
        <span className="text-[11px] text-muted tabular-nums">
          STOP → ENTRY → 3R
        </span>
      </div>

      {/* Horizontal segmented track aligned directly above the 5 milestone column centers (10%..90%) */}
      <div className="relative h-5 flex items-center" aria-hidden="true">
        <div className="relative mx-[10%] w-[80%] h-2 flex items-center">
          <div className="flex h-2 w-full overflow-hidden rounded-full bg-card border border-line/60">
            <div className="w-[25%] h-full bg-neg/35" />
            <div className="w-[75%] h-full bg-pos/35" />
          </div>
          {milestones.map((m) => (
            <span
              key={m.key}
              style={{ left: `${m.posPct}%` }}
              className={clsx(
                "absolute top-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-card shadow-sm transition-transform",
                m.dotCls
              )}
            />
          ))}
        </div>
      </div>

      {/* Aligned 5-column price & return readout */}
      <div className="grid grid-cols-5 gap-1 text-center tabular-nums">
        {milestones.map((m) => (
          <div key={m.key} className="min-w-0 flex flex-col items-center gap-0.5">
            <span
              className={clsx(
                "text-[10px] font-semibold uppercase tracking-wide leading-tight",
                m.labelCls
              )}
            >
              {m.label}
            </span>
            <span className="text-xs font-semibold text-fg leading-tight truncate max-w-full">
              {fmtInr(m.price, true)}
            </span>
            <span className={clsx("text-[10px] leading-tight", m.deltaCls)}>
              {m.delta}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── Live Price Progress Track (Stop ↔ Current LTP ↔ Target) ───────────────────

function LivePriceTrack({
  stop,
  price,
  target,
  avgCost,
}: {
  stop: number;
  price: number | null;
  target: number | null;
  avgCost: number | null;
}) {
  const hasRange = target != null && target > stop && price != null;
  const rawPct = hasRange ? ((price - stop) / (target - stop)) * 100 : null;
  const clampedPct =
    rawPct != null ? Math.max(0, Math.min(100, rawPct)) : null;

  const isStopped = price != null && price <= stop;
  const isTargetHit = price != null && target != null && price >= target;

  const avgPct =
    target != null && target > stop && avgCost != null
      ? Math.max(0, Math.min(100, ((avgCost - stop) / (target - stop)) * 100))
      : null;

  const dotCls = isStopped
    ? "bg-neg"
    : isTargetHit
      ? "bg-pos"
      : "bg-brand";

  return (
    <div className="space-y-2.5 pt-2 border-t border-line">
      <div className="flex items-center justify-between gap-2">
        <span className="kpi-label">Live price track</span>
        {price != null ? (
          <span
            className={clsx(
              "text-[11px] font-medium tabular-nums",
              isStopped
                ? "text-neg-strong dark:text-neg"
                : isTargetHit
                  ? "text-pos-strong dark:text-pos"
                  : "text-fg"
            )}
          >
            LTP {fmtInr(price, true)}
            {isStopped ? " · STOP HIT" : isTargetHit ? " · TARGET HIT" : ""}
          </span>
        ) : (
          <span className="text-[11px] text-muted">No live price</span>
        )}
      </div>

      {hasRange && clampedPct != null ? (
        <div
          className="relative h-5 flex items-center"
          role="meter"
          aria-label="Current price between stop loss and target"
          aria-valuemin={stop}
          aria-valuemax={target}
          aria-valuenow={price}
        >
          <div className="relative h-2 w-full rounded-full overflow-hidden bg-card border border-line/60">
            <div className="absolute inset-0 bg-gradient-to-r from-neg/35 via-line/30 to-pos/35" />
            {avgPct != null ? (
              <span
                style={{ left: `${avgPct}%` }}
                title={`Avg cost ${fmtInr(avgCost, true)}`}
                className="absolute top-0 bottom-0 w-[2px] -translate-x-1/2 bg-muted/70"
              />
            ) : null}
          </div>
          {/* Stop & Target endpoint caps */}
          <span className="absolute left-0 top-1/2 -translate-y-1/2 w-2 h-2 rounded-full bg-neg/80 ring-2 ring-card" />
          <span className="absolute right-0 top-1/2 -translate-y-1/2 w-2 h-2 rounded-full bg-pos/80 ring-2 ring-card" />
          {/* Live LTP marker dot */}
          <span
            style={{ left: `${clampedPct}%` }}
            title={`Current LTP ${fmtInr(price, true)}`}
            className={clsx(
              "absolute top-1/2 -translate-x-1/2 -translate-y-1/2 w-3.5 h-3.5 rounded-full ring-2 ring-card shadow-sm transition-all duration-200",
              dotCls
            )}
          />
        </div>
      ) : (
        <div className="h-5 flex items-center">
          <div className="h-2 w-full rounded-full bg-card border border-line/60 overflow-hidden flex items-center">
            <div
              className={clsx(
                "h-full transition-all",
                isStopped ? "w-full bg-neg/40" : "w-1/3 bg-neg/30"
              )}
            />
          </div>
        </div>
      )}

      <div className="grid grid-cols-3 gap-2 text-xs tabular-nums">
        <div className="min-w-0">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-neg-strong dark:text-neg">
            Stop
          </div>
          <div className="font-semibold text-fg truncate">{fmtInr(stop, true)}</div>
        </div>
        <div className="min-w-0 text-center">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-brand">
            Current LTP
          </div>
          <div className="font-semibold text-fg truncate">
            {price != null ? fmtInr(price, true) : "—"}
          </div>
        </div>
        <div className="min-w-0 text-right">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-pos-strong dark:text-pos">
            Target
          </div>
          <div className="font-semibold text-fg truncate">
            {target != null ? fmtInr(target, true) : "Set target"}
          </div>
        </div>
      </div>
    </div>
  );
}

// ── New trade tab ─────────────────────────────────────────────────────────────

const RISK_PRESETS = ["0.5", "1", "1.5", "2"] as const;
const NEW_TRADE_PCT_STOPS = [
  { label: "-5%", factor: 0.95 },
  { label: "-8%", factor: 0.92 },
  { label: "-10%", factor: 0.90 },
] as const;

interface SymbolChoice {
  symbol: string;
  name: string | null;
  held: boolean;
  holdingPrice: number | null;
}

function NewTradeTab({
  portfolioValue,
  holdings,
  initialSymbol,
}: {
  portfolioValue: number | null;
  holdings: HoldingDetail[];
  initialSymbol?: string | null;
}) {
  const qc = useQueryClient();
  const [symbol, setSymbol] = useState(() => initialSymbol?.trim().toUpperCase() ?? "");
  const [activeSymbol, setActiveSymbol] = useState(() => initialSymbol?.trim().toUpperCase() ?? "");
  const [saveTargetR, setSaveTargetR] = useState<1 | 2 | 3>(2);
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [highlightIdx, setHighlightIdx] = useState(0);
  const [menuRect, setMenuRect] = useState<{ top: number; left: number; width: number } | null>(null);
  const inputWrapRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const autoFilledForRef = useRef<string | null>(null);

  const [capital, setCapital] = useState(
    portfolioValue != null ? String(Math.round(portfolioValue)) : ""
  );
  const [capitalTouched, setCapitalTouched] = useState(false);

  useEffect(() => {
    if (!capitalTouched && !capital && portfolioValue != null) {
      setCapital(String(Math.round(portfolioValue)));
    }
  }, [portfolioValue, capital, capitalTouched]);

  const [riskPct, setRiskPct] = useState("1");
  const [entry, setEntry] = useState("");
  const [stop, setStop] = useState("");
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  // Pull all watchlist symbols + merge with holdings for fast local search
  const watchlistQ = useQuery({
    queryKey: ["scanner-watchlist-items"],
    queryFn: () => api.watchlist(),
    staleTime: 5 * 60_000,
  });

  const choices = useMemo<SymbolChoice[]>(() => {
    const map = new Map<string, SymbolChoice>();
    for (const h of holdings) {
      const sym = h.symbol.trim().toUpperCase();
      if (!sym) continue;
      map.set(sym, {
        symbol: sym,
        name: h.long_name ?? null,
        held: true,
        holdingPrice: h.last_price ?? null,
      });
    }
    for (const w of watchlistQ.data ?? []) {
      const sym = w.symbol.trim().toUpperCase();
      if (!sym) continue;
      const existing = map.get(sym);
      if (existing) {
        if (!existing.name && w.company_name) existing.name = w.company_name;
      } else {
        map.set(sym, {
          symbol: sym,
          name: w.company_name ?? null,
          held: false,
          holdingPrice: null,
        });
      }
    }
    return Array.from(map.values()).sort((a, b) => a.symbol.localeCompare(b.symbol));
  }, [holdings, watchlistQ.data]);

  const filteredChoices = useMemo(() => {
    const q = symbol.trim().toUpperCase();
    if (!q) return choices.slice(0, 12);
    return choices
      .filter(
        (c) =>
          c.symbol.includes(q) ||
          (c.name != null && c.name.toUpperCase().includes(q))
      )
      .sort((a, b) => {
        const aExact = a.symbol === q ? 0 : a.symbol.startsWith(q) ? 1 : 2;
        const bExact = b.symbol === q ? 0 : b.symbol.startsWith(q) ? 1 : 2;
        return aExact - bExact || a.symbol.localeCompare(b.symbol);
      })
      .slice(0, 12);
  }, [choices, symbol]);

  // Fetch live quote & technical anchors (LTP, EMA 50, EMA 220, 52W high) for active symbol
  const quoteQ = useWatchlistMetrics(["exit-planner-quote", activeSymbol], [activeSymbol], {
    enabled: activeSymbol.length >= 2,
    staleTime: 60_000,
  });

  const metric: WatchlistMetric | null = quoteQ.data?.[0] ?? null;
  const matchedChoice = useMemo(
    () => choices.find((c) => c.symbol === activeSymbol) ?? null,
    [choices, activeSymbol]
  );
  const liveLtp = metric?.last_price ?? matchedChoice?.holdingPrice ?? null;
  const dayChgPct = metric?.day_change_pct ?? null;
  const ema50 = metric?.ema_50_price ?? null;
  const ema220 = metric?.ema_220_price ?? null;
  const high52 = metric?.prior_52w_high_completed ?? null;

  // Sync external initialSymbol (e.g. "Plan trade" from a Scanner row or ?symbol= deep link)
  useEffect(() => {
    const clean = initialSymbol?.trim().toUpperCase() ?? "";
    if (!clean || clean === activeSymbol) return;
    autoFilledForRef.current = null;
    setSymbol(clean);
    setActiveSymbol(clean);
    setStop("");
    setEntry("");
    setSavedMsg(null);
  }, [initialSymbol, activeSymbol]);

  // Auto-populate Entry price from live LTP when a stock is picked
  useEffect(() => {
    if (!activeSymbol || liveLtp == null) return;
    if (autoFilledForRef.current === activeSymbol) return;
    autoFilledForRef.current = activeSymbol;
    setEntry(fmtInputPrice(liveLtp));
  }, [activeSymbol, liveLtp]);

  // Position & dismiss the portaled autocomplete menu cleanly
  useEffect(() => {
    if (!dropdownOpen) return;
    const reposition = () => {
      const el = inputWrapRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const width = Math.max(260, r.width);
      const left = Math.max(12, Math.min(r.left, window.innerWidth - width - 12));
      setMenuRect({ top: r.bottom + 6, left, width });
    };
    reposition();
    const onDoc = (e: MouseEvent) => {
      const t = e.target as Node;
      if (inputWrapRef.current?.contains(t) || menuRef.current?.contains(t)) return;
      setDropdownOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setDropdownOpen(false);
    };
    window.addEventListener("resize", reposition, { passive: true });
    window.addEventListener("scroll", reposition, { passive: true, capture: true });
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("resize", reposition);
      window.removeEventListener("scroll", reposition, { capture: true });
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [dropdownOpen]);

  function selectStock(sym: string) {
    const clean = sym.trim().toUpperCase();
    setSymbol(clean);
    setDropdownOpen(false);
    setSavedMsg(null);
    if (clean !== activeSymbol) {
      autoFilledForRef.current = null;
      setActiveSymbol(clean);
      setStop("");
      // If we already have holding price synchronously, fill immediately; live metric will refine it
      const hit = choices.find((c) => c.symbol === clean);
      if (hit?.holdingPrice != null) {
        setEntry(fmtInputPrice(hit.holdingPrice));
      } else {
        setEntry("");
      }
    }
  }

  const cap = num(capital);
  const rp = num(riskPct);
  const en = num(entry);
  const st = num(stop);
  const sizing =
    cap != null && rp != null && en != null && st != null
      ? computeSizing(cap, rp, en, st)
      : null;
  const stopAboveEntry = en != null && st != null && st >= en;
  const capPct =
    sizing != null && cap != null && cap > 0
      ? (sizing.positionCost / cap) * 100
      : null;
  const exceedsCapital = capPct != null && capPct > 100;
  const highAllocation = capPct != null && capPct > 25 && capPct <= 100;
  const maxAffordableQty =
    cap != null && en != null && en > 0 ? Math.floor(cap / en) : null;

  // Build smart 1-click stop chips (EMA 50, EMA 220 when below entry, plus -5% / -8% / -10%)
  const stopChips = useMemo(() => {
    if (en == null) return [];
    const list: { label: string; value: string; title: string }[] = [];
    if (ema50 != null && ema50 > 0 && ema50 < en) {
      const pct = ((ema50 - en) / en) * 100;
      list.push({
        label: "EMA 50",
        value: fmtInputPrice(ema50),
        title: `EMA 50 swing stop: ${fmtInr(ema50, true)} (${fmtNum(pct, 1)}%)`,
      });
    }
    if (ema220 != null && ema220 > 0 && ema220 < en) {
      const pct = ((ema220 - en) / en) * 100;
      list.push({
        label: "EMA 220",
        value: fmtInputPrice(ema220),
        title: `EMA 220 trend stop: ${fmtInr(ema220, true)} (${fmtNum(pct, 1)}%)`,
      });
    }
    for (const s of NEW_TRADE_PCT_STOPS) {
      const p = en * s.factor;
      list.push({
        label: s.label,
        value: fmtInputPrice(p),
        title: `${s.label} from entry (${fmtInr(p, true)})`,
      });
    }
    return list;
  }, [en, ema50, ema220]);

  const saveM = useMutation({
    mutationFn: () =>
      api.createTradePlan({
        symbol: symbol.trim().toUpperCase(),
        kind: "new",
        entry_price: en!,
        stop_price: st!,
        target_price: sizing ? sizing.targets[saveTargetR - 1].price : null,
        planned_qty: sizing ? sizing.qty : null,
        risk_pct: rp,
        capital_base: cap,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["trade-plans"] });
      setSavedMsg(`${symbol.trim().toUpperCase()} (${saveTargetR}R) plan saved`);
      window.setTimeout(() => setSavedMsg(null), 3500);
    },
  });

  const inputCls = "input-base w-full min-h-[40px] sm:min-h-0";
  const labelCls = "text-[11px] font-medium text-muted";
  const ltpFormatted = liveLtp != null ? fmtInputPrice(liveLtp) : null;
  const entryDiffersFromLtp =
    ltpFormatted != null && entry.trim() !== "" && entry.trim() !== ltpFormatted;

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)] gap-4">
      {/* Left Column — Crisp Inputs Card */}
      <div className="glass-well p-4 flex flex-col gap-3">
        <div className="grid grid-cols-2 gap-3">
          {/* Watchlist-first searchable Symbol combo-box */}
          <div className="flex flex-col gap-1" ref={inputWrapRef}>
            <span className={labelCls}>Symbol (watchlist search)</span>
            <div className="relative">
              <Search
                size={13}
                aria-hidden
                className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted"
              />
              <input
                role="combobox"
                aria-expanded={dropdownOpen}
                aria-autocomplete="list"
                className={clsx(inputCls, "pl-8 uppercase placeholder:normal-case")}
                value={symbol}
                onFocus={() => {
                  setDropdownOpen(true);
                  setHighlightIdx(0);
                }}
                onChange={(e) => {
                  setSymbol(e.target.value);
                  setDropdownOpen(true);
                  setHighlightIdx(0);
                }}
                onKeyDown={(e) => {
                  if (e.key === "ArrowDown") {
                    e.preventDefault();
                    setDropdownOpen(true);
                    setHighlightIdx((i) =>
                      filteredChoices.length ? (i + 1) % filteredChoices.length : 0
                    );
                  } else if (e.key === "ArrowUp") {
                    e.preventDefault();
                    setHighlightIdx((i) =>
                      filteredChoices.length
                        ? (i - 1 + filteredChoices.length) % filteredChoices.length
                        : 0
                    );
                  } else if (e.key === "Enter") {
                    e.preventDefault();
                    const picked = filteredChoices[highlightIdx];
                    if (dropdownOpen && picked) selectStock(picked.symbol);
                    else if (symbol.trim()) selectStock(symbol);
                  }
                }}
                onBlur={() => {
                  // If user typed an exact custom symbol without clicking an option, fetch its quote on blur
                  const clean = symbol.trim().toUpperCase();
                  if (clean.length >= 2 && clean !== activeSymbol && !dropdownOpen) {
                    selectStock(clean);
                  }
                }}
                placeholder="Search watchlist or type…"
                autoComplete="off"
              />
            </div>
            {dropdownOpen && menuRect
              ? createPortal(
                  <div
                    ref={menuRef}
                    role="listbox"
                    className="glass-menu fixed z-[150] max-h-64 overflow-y-auto p-1.5"
                    style={{
                      top: menuRect.top,
                      left: menuRect.left,
                      width: menuRect.width,
                    }}
                  >
                    {filteredChoices.length > 0 ? (
                      filteredChoices.map((c, idx) => (
                        <button
                          key={c.symbol}
                          type="button"
                          role="option"
                          aria-selected={idx === highlightIdx}
                          onMouseDown={(e) => {
                            e.preventDefault();
                            selectStock(c.symbol);
                          }}
                          onMouseEnter={() => setHighlightIdx(idx)}
                          className={clsx(
                            "w-full flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition-colors",
                            idx === highlightIdx
                              ? "bg-brand/12 text-fg"
                              : "text-fg/90 hover:bg-hover"
                          )}
                        >
                          <div className="min-w-0">
                            <div className="font-semibold text-fg truncate">
                              {c.symbol}
                            </div>
                            {c.name ? (
                              <div className="text-[10px] text-muted truncate">
                                {c.name}
                              </div>
                            ) : null}
                          </div>
                          <span
                            className={clsx(
                              "shrink-0 text-[10px] rounded-full px-2 py-0.5 font-medium",
                              c.held
                                ? "bg-pos/12 text-pos-strong dark:text-pos"
                                : "bg-subtle text-muted"
                            )}
                          >
                            {c.held ? "Held" : "Watchlist"}
                          </span>
                        </button>
                      ))
                    ) : symbol.trim().length >= 2 ? (
                      <button
                        type="button"
                        onMouseDown={(e) => {
                          e.preventDefault();
                          selectStock(symbol);
                        }}
                        className="w-full rounded-lg px-2.5 py-2 text-left text-xs text-brand font-medium hover:bg-hover"
                      >
                        Fetch quote for “{symbol.trim().toUpperCase()}”
                      </button>
                    ) : (
                      <div className="px-2.5 py-2 text-xs text-muted">
                        No watchlist symbols yet — type any NSE symbol.
                      </div>
                    )}
                  </div>,
                  document.body
                )
              : null}
          </div>

          <label className="flex flex-col gap-1">
            <span className={labelCls}>Capital base (₹)</span>
            <input
              className={inputCls}
              value={capital}
              onChange={(e) => {
                setCapitalTouched(true);
                setCapital(e.target.value);
              }}
              inputMode="decimal"
              placeholder="Portfolio value"
            />
          </label>
        </div>

        {/* Live Stock Quote Strip when a symbol is active */}
        {activeSymbol ? (
          <div className="rounded-xl border border-line bg-card/80 px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs tabular-nums">
            {quoteQ.isLoading && liveLtp == null ? (
              <span className="inline-flex items-center gap-1.5 text-muted">
                <Loader2 size={12} className="animate-spin" aria-hidden />
                Fetching {activeSymbol} live price &amp; EMAs…
              </span>
            ) : liveLtp != null ? (
              <>
                <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5">
                  <span className="font-semibold text-fg">{activeSymbol}</span>
                  <span className="font-semibold text-fg">
                    LTP {fmtInr(liveLtp, true)}
                  </span>
                  {dayChgPct != null ? (
                    <span className={clsx("font-medium", signClass(dayChgPct))}>
                      {fmtPct(dayChgPct, 2)}
                    </span>
                  ) : null}
                </div>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-muted">
                  {ema50 != null ? <span>EMA 50 {fmtInr(ema50, true)}</span> : null}
                  {ema220 != null ? <span>EMA 220 {fmtInr(ema220, true)}</span> : null}
                  {high52 != null ? <span>52W H {fmtInr(high52, true)}</span> : null}
                </div>
              </>
            ) : (
              <span className="text-muted">
                No cached quote for {activeSymbol} — enter price manually.
              </span>
            )}
          </div>
        ) : null}

        <div className="grid grid-cols-2 gap-3">
          <div className="flex flex-col gap-1.5">
            <label className="flex flex-col gap-1">
              <div className="flex items-center justify-between gap-1">
                <span className={labelCls}>Entry price (₹)</span>
                {entryDiffersFromLtp && ltpFormatted ? (
                  <button
                    type="button"
                    onClick={() => setEntry(ltpFormatted)}
                    className="text-[10px] font-medium text-brand hover:underline"
                  >
                    Use LTP
                  </button>
                ) : null}
              </div>
              <input
                className={inputCls}
                value={entry}
                onChange={(e) => setEntry(e.target.value)}
                inputMode="decimal"
                placeholder={ltpFormatted ?? "500"}
              />
            </label>
          </div>

          <div className="flex flex-col gap-1.5">
            <label className="flex flex-col gap-1">
              <span className={labelCls}>Stop loss (₹)</span>
              <input
                className={clsx(
                  inputCls,
                  stopAboveEntry && "border-neg focus:border-neg"
                )}
                value={stop}
                onChange={(e) => setStop(e.target.value)}
                inputMode="decimal"
                placeholder={
                  en != null ? fmtInputPrice(en * 0.92) : "460"
                }
              />
            </label>
          </div>
        </div>

        {/* 1-Click Technical & % Stop-Loss Chips */}
        {stopChips.length > 0 ? (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-muted mr-0.5">Quick stop:</span>
            {stopChips.map((chip) => {
              const active = stop.trim() === chip.value;
              return (
                <button
                  key={chip.label}
                  type="button"
                  title={chip.title}
                  onClick={() => setStop(chip.value)}
                  className={clsx(
                    "px-2 py-0.5 rounded-full text-[11px] font-medium tabular-nums transition-colors",
                    active
                      ? "bg-brand text-on-brand shadow-sm"
                      : "bg-card border border-line text-muted hover:text-fg hover:border-line-strong"
                  )}
                >
                  {chip.label}
                </button>
              );
            })}
          </div>
        ) : null}

        {/* Risk % row with quick preset pills + compact numeric input */}
        <div className="flex flex-col gap-1.5">
          <span className={labelCls}>Risk per trade (%)</span>
          <div className="flex flex-wrap items-center gap-1.5">
            {RISK_PRESETS.map((preset) => {
              const active =
                rp != null && Math.abs(rp - parseFloat(preset)) < 1e-6;
              return (
                <button
                  key={preset}
                  type="button"
                  onClick={() => setRiskPct(preset)}
                  className={clsx(
                    "px-2.5 py-1 min-h-[34px] sm:min-h-[28px] rounded-full text-xs font-medium tabular-nums transition-all duration-150",
                    active
                      ? "bg-brand text-on-brand shadow-sm"
                      : "bg-card border border-line text-muted hover:text-fg hover:border-line-strong"
                  )}
                >
                  {preset}%
                </button>
              );
            })}
            <div className="relative ml-auto w-[78px]">
              <input
                aria-label="Risk per trade (%)"
                className="input-base w-full pr-6 text-right tabular-nums min-h-[34px] sm:min-h-[28px] py-1 text-xs"
                value={riskPct}
                onChange={(e) => setRiskPct(e.target.value)}
                inputMode="decimal"
                placeholder="1"
              />
              <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-[11px] text-muted">
                %
              </span>
            </div>
          </div>
        </div>

        {/* Save target R-multiple selector + Save CTA */}
        <div className="mt-auto pt-2.5 border-t border-line/70 flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-1.5">
            <span className="text-[11px] text-muted">Save target:</span>
            <div
              className="inline-flex items-center gap-0.5 rounded-full bg-card border border-line p-0.5"
              role="group"
              aria-label="Target R-multiple to save"
            >
              {([1, 2, 3] as const).map((r) => (
                <button
                  key={r}
                  type="button"
                  aria-pressed={saveTargetR === r}
                  onClick={() => setSaveTargetR(r)}
                  className={clsx(
                    "px-2 py-0.5 rounded-full text-[11px] font-medium tabular-nums transition-colors",
                    saveTargetR === r
                      ? "bg-brand text-on-brand font-semibold"
                      : "text-muted hover:text-fg"
                  )}
                >
                  {r}R
                </button>
              ))}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {savedMsg ? (
              <span className="inline-flex items-center gap-1 text-xs font-medium text-pos-strong dark:text-pos">
                <CheckCircle2 size={13} aria-hidden />
                {savedMsg}
              </span>
            ) : null}
            {saveM.isError ? (
              <span className="text-xs text-neg-strong dark:text-neg">
                {(saveM.error as Error).message}
              </span>
            ) : null}
            <button
              type="button"
              disabled={!sizing || !symbol.trim() || saveM.isPending}
              onClick={() => saveM.mutate()}
              className="btn-primary btn-sm rounded-full min-h-[40px] sm:min-h-[34px]"
            >
              <Save size={13} aria-hidden />
              Save {saveTargetR}R plan
            </button>
          </div>
        </div>
      </div>

      {/* Right Column — Live Visual Trade Readout Card */}
      <div className="glass-well p-4 flex flex-col justify-between gap-4">
        {stopAboveEntry ? (
          <div className="flex-1 flex flex-col items-center justify-center text-center py-6 gap-2">
            <div className="w-9 h-9 rounded-full bg-neg/10 border border-neg/30 flex items-center justify-center text-neg-strong dark:text-neg">
              <AlertTriangle size={16} aria-hidden />
            </div>
            <p className="text-xs font-medium text-neg-strong dark:text-neg max-w-[260px] leading-relaxed">
              Stop loss must be below the entry price (long-only sizing).
            </p>
          </div>
        ) : sizing && en != null && st != null && capPct != null ? (
          <>
            {/* Top summary row */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-xl font-semibold tracking-tight text-fg tabular-nums">
                  Buy {sizing.qty.toLocaleString("en-IN")} shares
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs tabular-nums">
                  <span className="text-muted">
                    Position cost{" "}
                    <span className="font-semibold text-fg">
                      {fmtInr(sizing.positionCost)}
                    </span>
                  </span>
                  <span className="text-neg-strong dark:text-neg font-medium">
                    Risk {fmtInr(sizing.amountAtRisk)} (
                    {fmtInr(sizing.riskPerShare, true)}/sh)
                  </span>
                </div>
              </div>

              <ScoreRing
                value={Math.min(100, capPct)}
                size={56}
                strokeWidth={4.5}
                displayValue={`${fmtNum(capPct, 0)}%`}
                label="Capital"
                tone={exceedsCapital ? "neg" : highAllocation ? "warn" : "brand"}
                ariaLabel={`${fmtNum(capPct, 1)}% of capital allocated`}
              />
            </div>

            {exceedsCapital && cap != null && maxAffordableQty != null ? (
              <div className="flex items-start gap-2 rounded-xl border border-neg/25 bg-neg/10 px-3 py-2 text-xs text-neg-strong dark:text-neg">
                <AlertTriangle size={14} className="mt-0.5 shrink-0" aria-hidden />
                <span>
                  Tight stop sizes to {fmtNum(capPct, 0)}% of capital — max affordable within{" "}
                  {fmtInr(cap)} is{" "}
                  <strong className="tabular-nums">
                    {maxAffordableQty.toLocaleString("en-IN")} shares
                  </strong>
                  . Widen stop or lower risk %.
                </span>
              </div>
            ) : highAllocation ? (
              <div className="flex items-center gap-2 rounded-xl border border-warn/25 bg-warn/10 px-3 py-1.5 text-xs text-warn-strong dark:text-warn">
                <AlertTriangle size={13} className="shrink-0" aria-hidden />
                <span>
                  Large single-stock allocation ({fmtNum(capPct, 1)}% of capital).
                </span>
              </div>
            ) : null}

            {/* Compact 3-tile Reward Summary (click any tile to select Save target) */}
            <div className="grid grid-cols-3 gap-2">
              {sizing.targets.map((t) => {
                const profitInr = (t.price - en) * sizing.qty;
                const gainPct = ((t.price - en) / en) * 100;
                const isSelected = saveTargetR === t.r;
                return (
                  <button
                    key={t.r}
                    type="button"
                    onClick={() => setSaveTargetR(t.r as 1 | 2 | 3)}
                    title={`Use ${t.r}R (${fmtInr(t.price, true)}) as saved plan target`}
                    className={clsx(
                      "rounded-xl border px-3 py-2 text-left transition-colors tabular-nums",
                      isSelected
                        ? "bg-card border-brand/45 ring-1 ring-brand/20"
                        : "bg-card/70 border-line hover:border-line-strong"
                    )}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span
                        className={clsx(
                          "text-[10px] font-semibold uppercase tracking-wider",
                          isSelected ? "text-brand" : "text-muted"
                        )}
                      >
                        {t.r}R profit
                      </span>
                      {isSelected ? (
                        <span className="text-[10px] font-semibold uppercase text-brand">
                          Target
                        </span>
                      ) : null}
                    </div>
                    <div className="mt-0.5 text-sm font-semibold text-pos-strong dark:text-pos truncate">
                      +{fmtInr(profitInr)}
                    </div>
                    <div className="text-[10px] text-muted truncate">
                      {fmtInr(t.price, true)} (+{fmtNum(gainPct, 1)}%)
                    </div>
                  </button>
                );
              })}
            </div>

            {/* Visual Horizontal Price Ladder */}
            <PriceLadder stop={st} entry={en} targets={sizing.targets} />
          </>
        ) : (
          <div className="flex-1 flex flex-col items-center justify-center text-center py-8 gap-2.5">
            <div className="w-9 h-9 rounded-full bg-card border border-line flex items-center justify-center text-muted">
              <Crosshair size={15} aria-hidden />
            </div>
            <p className="text-xs text-muted max-w-[260px] leading-relaxed">
              Pick a stock from your watchlist to auto-fill its live price, then choose a quick stop to preview position size &amp; R-multiples.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

// ── Holdings exit tab ─────────────────────────────────────────────────────────

const STOP_SUGGESTIONS = [
  { label: "-8%", factor: 0.92 },
  { label: "-12%", factor: 0.88 },
] as const;

const TARGET_SUGGESTIONS = [
  { label: "+15%", factor: 1.15 },
  { label: "+25%", factor: 1.25 },
] as const;

function HoldingExitTab({ holdings }: { holdings: HoldingDetail[] }) {
  const qc = useQueryClient();
  const [symbol, setSymbol] = useState("");
  const [stop, setStop] = useState("");
  const [target, setTarget] = useState("");
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  const h = holdings.find((x) => x.symbol === symbol) ?? null;
  const st = num(stop);
  const tg = num(target);
  const entry = h?.avg_price ?? null;
  const price = h?.last_price ?? null;

  const rr =
    entry != null && st != null && tg != null && entry - st > 0
      ? (tg - entry) / (entry - st)
      : null;
  const atRisk =
    h != null && st != null && entry != null && entry - st > 0
      ? (entry - st) * h.quantity
      : null;

  const saveM = useMutation({
    mutationFn: () =>
      api.createTradePlan({
        symbol: symbol,
        kind: "holding",
        entry_price: entry!,
        stop_price: st!,
        target_price: tg,
        planned_qty: h?.quantity ?? null,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["trade-plans"] });
      setSavedMsg(`${symbol} exit plan saved`);
      window.setTimeout(() => setSavedMsg(null), 3500);
    },
  });

  const labelCls = "text-[11px] font-medium text-muted";
  const inputCls = "input-base w-full min-h-[40px] sm:min-h-0";

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)] gap-4">
      {/* Left Column — Holding Selection & Exit Levels */}
      <div className="glass-well p-4 flex flex-col gap-3">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-end">
          <label className="flex flex-col gap-1">
            <span className={labelCls}>Holding</span>
            <select
              className={inputCls}
              value={symbol}
              onChange={(e) => {
                setSymbol(e.target.value);
                setSavedMsg(null);
              }}
            >
              <option value="">Select…</option>
              {holdings.map((x) => (
                <option key={x.symbol} value={x.symbol}>
                  {x.symbol}
                </option>
              ))}
            </select>
          </label>

          {/* Compact Avg cost / LTP readout pills */}
          <div className="flex flex-col gap-1">
            <span className={labelCls}>Avg cost / LTP</span>
            <div className="flex flex-wrap items-center gap-1.5 min-h-[34px]">
              {h ? (
                <>
                  <span className="inline-flex items-center gap-1 rounded-full bg-card border border-line px-2.5 py-1 text-xs tabular-nums">
                    <span className="text-[10px] text-muted">Avg</span>
                    <span className="font-medium text-fg">
                      {fmtInr(h.avg_price, true)}
                    </span>
                  </span>
                  <span className="inline-flex items-center gap-1 rounded-full bg-card border border-line px-2.5 py-1 text-xs tabular-nums">
                    <span className="text-[10px] text-muted">LTP</span>
                    <span className="font-semibold text-fg">
                      {fmtInr(h.last_price, true)}
                    </span>
                  </span>
                </>
              ) : (
                <span className="text-xs text-muted py-1">—</span>
              )}
            </div>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div className="flex flex-col gap-1.5">
            <label className="flex flex-col gap-1">
              <span className={labelCls}>Stop loss (₹)</span>
              <input
                className={inputCls}
                value={stop}
                onChange={(e) => setStop(e.target.value)}
                inputMode="decimal"
                placeholder={h?.avg_price ? fmtNum(h.avg_price * 0.92, 0) : "—"}
              />
            </label>
            {h?.avg_price ? (
              <div className="flex flex-wrap items-center gap-1">
                {STOP_SUGGESTIONS.map((s) => {
                  const val = fmtInputPrice(h.avg_price * s.factor);
                  const active = stop.trim() === val;
                  return (
                    <button
                      key={s.label}
                      type="button"
                      title={`${s.label} from avg cost (${fmtInr(h.avg_price * s.factor, true)})`}
                      onClick={() => setStop(val)}
                      className={clsx(
                        "px-2 py-0.5 rounded-full text-[11px] font-medium tabular-nums transition-colors",
                        active
                          ? "bg-brand text-on-brand shadow-sm"
                          : "bg-card border border-line text-muted hover:text-fg hover:border-line-strong"
                      )}
                    >
                      {s.label}
                    </button>
                  );
                })}
              </div>
            ) : null}
          </div>

          <div className="flex flex-col gap-1.5">
            <label className="flex flex-col gap-1">
              <span className={labelCls}>Target (₹)</span>
              <input
                className={inputCls}
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                inputMode="decimal"
                placeholder={h?.avg_price ? fmtNum(h.avg_price * 1.2, 0) : "—"}
              />
            </label>
            {h?.avg_price ? (
              <div className="flex flex-wrap items-center gap-1">
                {TARGET_SUGGESTIONS.map((s) => {
                  const val = fmtInputPrice(h.avg_price * s.factor);
                  const active = target.trim() === val;
                  return (
                    <button
                      key={s.label}
                      type="button"
                      title={`${s.label} from avg cost (${fmtInr(h.avg_price * s.factor, true)})`}
                      onClick={() => setTarget(val)}
                      className={clsx(
                        "px-2 py-0.5 rounded-full text-[11px] font-medium tabular-nums transition-colors",
                        active
                          ? "bg-brand text-on-brand shadow-sm"
                          : "bg-card border border-line text-muted hover:text-fg hover:border-line-strong"
                      )}
                    >
                      {s.label}
                    </button>
                  );
                })}
              </div>
            ) : null}
          </div>
        </div>

        {/* Save CTA + inline feedback */}
        <div className="mt-auto pt-2 border-t border-line/70 flex flex-wrap items-center gap-3">
          <button
            type="button"
            disabled={!h || st == null || saveM.isPending}
            onClick={() => saveM.mutate()}
            className="btn-primary btn-sm rounded-full min-h-[40px] sm:min-h-[34px]"
          >
            <Save size={13} aria-hidden />
            Save exit plan
          </button>
          {savedMsg ? (
            <span className="inline-flex items-center gap-1 text-xs font-medium text-pos-strong dark:text-pos">
              <CheckCircle2 size={13} aria-hidden />
              {savedMsg}
            </span>
          ) : null}
          {saveM.isError ? (
            <span className="text-xs text-neg-strong dark:text-neg">
              {(saveM.error as Error).message}
            </span>
          ) : null}
        </div>
      </div>

      {/* Right Column — R:R Gauge & Live Stop ↔ LTP ↔ Target Track */}
      <div className="glass-well p-4 flex flex-col justify-between gap-4">
        {h && st != null ? (
          <>
            <div className="flex flex-wrap items-center gap-4">
              <ScoreRing
                value={rr != null ? Math.min(100, (rr / 3) * 100) : null}
                size={56}
                strokeWidth={4.5}
                displayValue={rr != null ? `${fmtNum(rr, 1)}R` : "—"}
                label="R:R"
                tone={
                  rr != null && rr >= 2
                    ? "pos"
                    : rr != null && rr < 1
                      ? "neg"
                      : "warn"
                }
                ariaLabel={
                  rr != null
                    ? `Risk to reward ratio 1 to ${fmtNum(rr, 2)}`
                    : "Risk to reward ratio"
                }
              />

              <div className="grid grid-cols-3 gap-3 flex-1 min-w-[200px]">
                <div className="min-w-0">
                  <div className="kpi-label">Amount at risk</div>
                  <div className="mt-1 text-sm sm:text-base font-semibold text-neg-strong dark:text-neg tabular-nums truncate">
                    {atRisk != null ? fmtInr(atRisk) : "—"}
                  </div>
                  <div className="text-[11px] text-muted tabular-nums truncate">
                    {h.quantity.toLocaleString("en-IN")} sh
                  </div>
                </div>
                <div className="min-w-0">
                  <div className="kpi-label">Price → stop</div>
                  <div
                    className={clsx(
                      "mt-1 text-sm sm:text-base font-semibold tabular-nums",
                      price != null && st >= price
                        ? "text-neg-strong dark:text-neg"
                        : "text-fg"
                    )}
                  >
                    {price != null ? fmtPct(((st - price) / price) * 100, 1) : "—"}
                  </div>
                  <div className="text-[11px] text-muted tabular-nums">
                    Cushion
                  </div>
                </div>
                <div className="min-w-0">
                  <div className="kpi-label">Price → target</div>
                  <div
                    className={clsx(
                      "mt-1 text-sm sm:text-base font-semibold tabular-nums",
                      price != null && tg != null && tg > price
                        ? "text-pos-strong dark:text-pos"
                        : "text-fg"
                    )}
                  >
                    {price != null && tg != null
                      ? fmtPct(((tg - price) / price) * 100, 1)
                      : "—"}
                  </div>
                  <div className="text-[11px] text-muted tabular-nums">
                    Upside
                  </div>
                </div>
              </div>
            </div>

            <LivePriceTrack
              stop={st}
              price={price}
              target={tg}
              avgCost={entry}
            />
          </>
        ) : (
          <div className="flex-1 flex flex-col items-center justify-center text-center py-8 gap-2.5">
            <div className="w-9 h-9 rounded-full bg-card border border-line flex items-center justify-center text-muted">
              <Crosshair size={15} aria-hidden />
            </div>
            <p className="text-xs text-muted max-w-[260px] leading-relaxed">
              Select a holding &amp; enter a stop loss to preview Risk:Reward and live price distance
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

// ── Saved plans table ─────────────────────────────────────────────────────────

function planStatus(
  plan: TradePlan,
  price: number | null
): { label: string; chipCls: string } {
  if (price == null) return { label: "no live price", chipCls: "chip chip-neutral" };
  if (price <= plan.stop_price)
    return { label: "STOP HIT", chipCls: "chip chip-neg font-semibold" };
  if (plan.target_price != null && price >= plan.target_price)
    return { label: "TARGET HIT", chipCls: "chip chip-pos font-semibold" };
  const toStop = ((price - plan.stop_price) / price) * 100;
  if (toStop < 3)
    return { label: `${fmtNum(toStop, 1)}% above stop`, chipCls: "chip chip-warn" };
  return { label: "on plan", chipCls: "chip chip-neutral" };
}

function PlanRangeBar({
  stop,
  target,
  price,
}: {
  stop: number;
  target: number | null;
  price: number | null;
}) {
  if (price == null || target == null || target <= stop) {
    return <span className="text-xs text-muted tabular-nums">—</span>;
  }

  const pct = Math.max(0, Math.min(100, ((price - stop) / (target - stop)) * 100));
  const isStopped = price <= stop;
  const isTargetHit = price >= target;
  const dotCls = isStopped
    ? "bg-neg"
    : isTargetHit
      ? "bg-pos"
      : "bg-brand";

  return (
    <div
      className="w-24 py-1"
      title={`Stop ${fmtInr(stop, true)} · Live ${fmtInr(price, true)} · Target ${fmtInr(target, true)}`}
      aria-label={`Live price ${Math.round(pct)}% from stop to target`}
    >
      <div className="relative h-1.5 w-full rounded-full bg-gradient-to-r from-neg/35 via-line/50 to-pos/35">
        <span
          style={{ left: `${pct}%` }}
          className={clsx(
            "absolute top-1/2 -translate-x-1/2 -translate-y-1/2 w-2.5 h-2.5 rounded-full ring-2 ring-card shadow-sm",
            dotCls
          )}
        />
      </div>
    </div>
  );
}

function SavedPlans({ holdings }: { holdings: HoldingDetail[] }) {
  const qc = useQueryClient();
  const plansQ = useQuery({
    queryKey: ["trade-plans"],
    queryFn: () => api.listTradePlans(),
  });
  const deleteM = useMutation({
    mutationFn: (id: number) => api.deleteTradePlan(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["trade-plans"] }),
  });
  const closeM = useMutation({
    mutationFn: (id: number) => api.updateTradePlan(id, { status: "closed" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["trade-plans"] }),
  });

  const plans = plansQ.data ?? [];

  const holdingPrices = useMemo(() => {
    const m = new Map<string, number | null>();
    for (const h of holdings) m.set(h.symbol.toUpperCase(), h.last_price);
    return m;
  }, [holdings]);

  const nonHeldPlanSymbols = useMemo(() => {
    const uniq = new Set<string>();
    for (const p of plans) {
      const sym = p.symbol.toUpperCase();
      if (!holdingPrices.has(sym)) uniq.add(sym);
    }
    return Array.from(uniq).sort();
  }, [plans, holdingPrices]);

  const planMetricsQ = useWatchlistMetrics(["trade-plan-live-metrics", nonHeldPlanSymbols.join(",")], nonHeldPlanSymbols, {
    enabled: nonHeldPlanSymbols.length > 0,
    staleTime: 60_000,
  });

  const priceOf = useMemo(() => {
    const extra = new Map<string, number | null>();
    for (const m of planMetricsQ.data ?? []) {
      extra.set(m.symbol.toUpperCase(), m.last_price);
    }
    return (sym: string) => {
      const key = sym.toUpperCase();
      return holdingPrices.get(key) ?? extra.get(key) ?? null;
    };
  }, [holdingPrices, planMetricsQ.data]);
  if (plansQ.isLoading)
    return <div className="text-xs text-muted py-2">Loading saved plans…</div>;
  if (plans.length === 0)
    return (
      <div className="glass-well p-4 text-xs text-muted">
        No saved plans yet — plans you save above appear here with live status.
      </div>
    );

  return (
    <div className="card-data overflow-hidden">
      <div className="overflow-x-auto max-h-[420px] overflow-y-auto">
        <table className="w-full text-sm min-w-[820px]">
          <thead className="sticky top-0 z-10 bg-table-sticky shadow-sticky">
            <tr className="text-[11px] uppercase tracking-wide text-muted border-b border-line">
              <th className="py-2.5 pl-4 pr-2.5 text-left font-medium bg-table-sticky">Symbol</th>
              <th className="py-2.5 px-2.5 text-left font-medium bg-table-sticky">Type</th>
              <th className="py-2.5 px-2.5 text-right font-medium bg-table-sticky">Entry</th>
              <th className="py-2.5 px-2.5 text-right font-medium bg-table-sticky">Stop</th>
              <th className="py-2.5 px-2.5 text-right font-medium bg-table-sticky">Target</th>
              <th className="py-2.5 px-2.5 text-right font-medium bg-table-sticky">Qty</th>
              <th className="py-2.5 px-2.5 text-right font-medium bg-table-sticky">Live</th>
              <th className="py-2.5 px-2.5 text-left font-medium bg-table-sticky w-28">Live Range</th>
              <th className="py-2.5 px-2.5 text-left font-medium bg-table-sticky">Status</th>
              <th className="py-2.5 pl-2.5 pr-4 bg-table-sticky" />
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {plans.map((p) => {
              const price = priceOf(p.symbol);
              const s = planStatus(p, price);
              return (
                <tr key={p.id} className="tr-hover">
                  <td className="py-2.5 pl-4 pr-2.5 font-semibold text-fg">{p.symbol}</td>
                  <td className="py-2.5 px-2.5 text-xs text-muted">
                    {p.kind === "holding" ? "exit plan" : "new trade"}
                  </td>
                  <td className="py-2.5 px-2.5 text-right tabular-nums text-fg">
                    {fmtInr(p.entry_price, true)}
                  </td>
                  <td className="py-2.5 px-2.5 text-right tabular-nums text-fg">
                    {fmtInr(p.stop_price, true)}
                  </td>
                  <td className="py-2.5 px-2.5 text-right tabular-nums text-fg">
                    {p.target_price != null ? fmtInr(p.target_price, true) : "—"}
                  </td>
                  <td className="py-2.5 px-2.5 text-right tabular-nums text-fg">
                    {p.planned_qty != null
                      ? Math.round(p.planned_qty).toLocaleString("en-IN")
                      : "—"}
                  </td>
                  <td className="py-2.5 px-2.5 text-right tabular-nums text-fg">
                    {price != null ? fmtInr(price, true) : "—"}
                  </td>
                  <td className="py-2.5 px-2.5 w-28">
                    <PlanRangeBar
                      stop={p.stop_price}
                      target={p.target_price}
                      price={price}
                    />
                  </td>
                  <td className="py-2.5 px-2.5">
                    <span className={s.chipCls}>{s.label}</span>
                  </td>
                  <td className="py-2.5 pl-2.5 pr-4 text-right whitespace-nowrap">
                    <div className="inline-flex items-center gap-0.5">
                      <button
                        type="button"
                        title="Mark closed"
                        aria-label={`Mark ${p.symbol} plan closed`}
                        onClick={() => closeM.mutate(p.id)}
                        className="text-muted hover:text-pos-strong dark:hover:text-pos hover:bg-hover p-2 sm:p-1.5 rounded-md transition-colors"
                      >
                        <CheckCircle2 size={14} aria-hidden />
                      </button>
                      <button
                        type="button"
                        title="Delete plan"
                        aria-label={`Delete ${p.symbol} plan`}
                        onClick={() => deleteM.mutate(p.id)}
                        className="text-muted hover:text-neg-strong dark:hover:text-neg hover:bg-hover p-2 sm:p-1.5 rounded-md transition-colors"
                      >
                        <Trash2 size={14} aria-hidden />
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ── Card ──────────────────────────────────────────────────────────────────────

export function PositionExitPlanner({
  alwaysOpen = false,
  initialSymbol = null,
}: {
  alwaysOpen?: boolean;
  initialSymbol?: string | null;
}) {
  const [expanded, setExpanded] = useState(alwaysOpen);
  const [tab, setTab] = useState<"new" | "holding">("new");

  useEffect(() => {
    if (initialSymbol?.trim()) {
      setTab("new");
      setExpanded(true);
    }
  }, [initialSymbol]);

  const summaryQ = useQuery({
    queryKey: ["summary", "all"],
    queryFn: () => api.summary("all"),
    enabled: expanded || alwaysOpen,
    staleTime: 60_000,
  });
  const holdings = summaryQ.data?.holdings ?? [];
  const portfolioValue = summaryQ.data?.current_value ?? null;

  const content = (
    <>
      <SegmentedControl<"new" | "holding">
        value={tab}
        onChange={setTab}
        size="sm"
        aria-label="Exit planner mode"
        options={[
          { value: "new", label: "New trade" },
          { value: "holding", label: "Holding exits" },
        ]}
      />

      <div key={tab} className="glass-tab-enter">
      {tab === "new" ? (
        <NewTradeTab
          portfolioValue={portfolioValue}
          holdings={holdings}
          initialSymbol={initialSymbol}
        />
      ) : (
        <HoldingExitTab holdings={holdings} />
      )}
      </div>

      <div className="space-y-2">
        <h3 className="kpi-label font-semibold">Saved plans</h3>
        <SavedPlans holdings={holdings} />
      </div>
    </>
  );

  if (alwaysOpen) {
    return (
      <section className="card-data p-4 sm:p-5 flex flex-col gap-5 min-w-0">
        <div className="flex items-start gap-3 border-b border-line pb-4">
          <div className="glass-well w-9 h-9 rounded-xl flex items-center justify-center text-fg shrink-0">
            <Crosshair size={16} aria-hidden />
          </div>
          <div className="min-w-0">
            <h2 className="text-sm font-semibold text-fg tracking-tight flex items-center gap-2">
              Position &amp; Exit Planner
              <PlannerInfo />
            </h2>
            <p className="mt-0.5 text-xs text-muted leading-relaxed">
              Size new trades from your risk budget and track stop/target plans on existing holdings.
            </p>
          </div>
        </div>
        {content}
      </section>
    );
  }

  return (
    <div className="card flex flex-col gap-0 overflow-hidden">
      <button
        type="button"
        className="p-5 text-left w-full hover:bg-hover/30 transition-colors"
        onClick={() => setExpanded((v) => !v)}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-3 min-w-0">
            <div className="glass-well w-9 h-9 rounded-xl flex items-center justify-center text-fg shrink-0">
              <Crosshair size={16} aria-hidden />
            </div>
            <div className="min-w-0">
              <h2 className="text-sm font-semibold text-fg tracking-tight flex items-center gap-2">
                Position &amp; Exit Planner
                <span onClick={(e) => e.stopPropagation()}>
                  <PlannerInfo />
                </span>
              </h2>
              <p className="mt-0.5 text-xs text-muted leading-relaxed">
                Size new trades from your risk budget and set stop/target plans on
                existing holdings — saved plans track live prices.
              </p>
            </div>
          </div>
          <span className="text-xs text-muted shrink-0">
            {expanded ? "Hide" : "Open"}
          </span>
        </div>
      </button>

      {expanded ? (
        <div className="border-t border-line p-5 flex flex-col gap-5">
          {content}
        </div>
      ) : null}
    </div>
  );
}
