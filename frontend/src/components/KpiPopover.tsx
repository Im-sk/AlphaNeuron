/**
 * Rich KPI popovers — Trend Score · Decision Signal · Upside Potential
 *
 * Uses the same positioning engine as FundScorePopover (bottom-pin for "above"
 * placement so the caret always points to the correct row).
 * All three are compact by design: two-column factor grids, 10-11 px body
 * text so a lot of data fits without covering huge screen area.
 */

import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { WatchlistMetric, DeliveryMetric } from "@/types/api";
import type { TrendScoreBreakdown, UpsidePotentialResult } from "@/lib/momentumModes";
import { fmtNum } from "@/lib/format";
import { isTouchNow, shouldUseSheetNow } from "@/lib/useIsTouch";
import { BottomSheet } from "@/components/BottomSheet";
import {
  glassPopoverTheme,
  isDarkTheme,
  type GlassPopoverTheme,
} from "@/lib/glassPopoverTheme";

type MomentumTab = "overview" | "holdings" | "factors";

// ─── theme ───────────────────────────────────────────────────────────────────

type KpiTheme = GlassPopoverTheme & {
  trackBg: string;
  row: string;
};

function kpiTheme(dark: boolean): KpiTheme {
  return {
    ...glassPopoverTheme(dark),
    trackBg: "var(--track-bg)",
    row: dark ? "rgba(255, 255, 255, 0.045)" : "rgba(15, 23, 42, 0.035)",
  };
}

// ─── shared positioning hook ─────────────────────────────────────────────────

const POP_W = 316;
const GAP   = 8;
const EDGE  = 12;

/** Effective width clamped so the card never overflows narrow phones. */
function clampW(w: number) {
  return Math.max(200, Math.min(w, window.innerWidth - EDGE * 2));
}

type PopPos = {
  placement: "above" | "below";
  top?: number; bottom?: number;
  left: number; caretLeft: number;
  w: number; maxH: number;
};

function computePos(anchor: DOMRect, baseW: number): PopPos {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const w  = clampW(baseW);
  const placement = anchor.top >= (vh - anchor.bottom) ? "above" : "below";
  const cx   = anchor.left + anchor.width / 2;
  const left = Math.max(EDGE, Math.min(cx - w / 2, vw - w - EDGE));
  const caretLeft = Math.min(Math.max(16, cx - left), w - 16);
  if (placement === "above") {
    return { placement, bottom: vh - anchor.top + GAP, left, caretLeft, w, maxH: Math.max(160, anchor.top - GAP - EDGE) };
  }
  return { placement, top: anchor.bottom + GAP, left, caretLeft, w, maxH: Math.max(160, vh - anchor.bottom - GAP - EDGE) };
}

/**
 * Shared popover state.
 * - Desktop (hover capable): hover shows/hides, unchanged.
 * - Touch (hover: none): tap toggles a pinned popover; outside tap / Escape dismiss.
 * - `sheet: true` (large popovers): on touch or <640px, tap opens a bottom sheet instead.
 */
function useKpiPopover(opts: { sheet?: boolean; width?: number; interactive?: boolean } = {}) {
  const baseW = opts.width ?? POP_W;
  const anchorRef = useRef<HTMLDivElement>(null);
  const popRef    = useRef<HTMLDivElement>(null);
  const [hovered, setHovered] = useState(false);
  const [pinned,  setPinned]  = useState(false);
  const [sheet,   setSheet]   = useState(false);
  const [dark,    setDark]    = useState(false);
  const [pos, setPos] = useState<PopPos>({ placement: "above", bottom: 0, left: 0, caretLeft: baseW / 2, w: baseW, maxH: 400 });

  const visible = hovered || pinned;

  function reposition() {
    const el = anchorRef.current;
    if (!el) return;
    setPos(computePos(el.getBoundingClientRect(), baseW));
  }

  const tapMode = () => isTouchNow() || (!!opts.sheet && shouldUseSheetNow());

  const hideTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const cancelHide = () => { if (hideTimer.current !== null) { clearTimeout(hideTimer.current); hideTimer.current = null; } };
  const show = () => { if (tapMode()) return; cancelHide(); setSheet(false); setDark(isDarkTheme()); reposition(); setHovered(true); };
  const hide = () => {
    if (tapMode()) return;
    if (opts.interactive) { cancelHide(); hideTimer.current = setTimeout(() => setHovered(false), 150); }
    else setHovered(false);
  };
  const close = () => { setHovered(false); setPinned(false); };
  const toggle = (e: React.MouseEvent) => {
    // Clicks inside the portaled popover/sheet bubble through React; ignore them.
    if (!anchorRef.current?.contains(e.target as Node)) return;
    if (!tapMode()) return;
    if (pinned) { close(); return; }
    setDark(isDarkTheme());
    setSheet(!!opts.sheet && shouldUseSheetNow());
    reposition();
    setPinned(true);
  };

  // Hover mode: dismiss on scroll / resize
  useEffect(() => {
    if (!hovered || pinned) return;
    const d = () => setHovered(false);
    window.addEventListener("scroll", d, { passive: true, capture: true });
    window.addEventListener("resize", d, { passive: true });
    return () => {
      window.removeEventListener("scroll", d, { capture: true });
      window.removeEventListener("resize", d);
    };
  }, [hovered, pinned]);

  // Pinned: outside tap, Escape, page scroll (floating only; ignore scroll inside the card)
  useEffect(() => {
    if (!pinned) return;
    const onDown = (e: PointerEvent) => {
      const t = e.target as Node;
      if (anchorRef.current?.contains(t) || popRef.current?.contains(t)) return;
      // Sheet content lives in a portal with its own backdrop/close handling.
      if (sheet) return;
      close();
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    const onScroll = (e: Event) => {
      if (sheet) return;
      if (popRef.current && e.target instanceof Node && popRef.current.contains(e.target)) return;
      close();
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", onScroll, { passive: true, capture: true });
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", onScroll, { capture: true });
    };
  }, [pinned, sheet]);

  useEffect(() => cancelHide, []);

  const anchorProps = { onMouseEnter: show, onMouseLeave: hide, onClick: toggle };
  // Hover-intent bridge so the pointer can travel from anchor into an interactive popover.
  const popHandlers = opts.interactive && !sheet
    ? { onMouseEnter: () => { if (!tapMode()) cancelHide(); }, onMouseLeave: hide }
    : {};
  return { anchorRef, popRef, visible, pinned, sheet, dark, pos, anchorProps, popHandlers, close };
}

// ─── shared portal wrapper ───────────────────────────────────────────────────

function PopoverPortal({
  visible, pinned, sheet, dark, pos, popRef, onClose, interactive = false, popHandlers, children,
}: {
  visible: boolean;
  pinned: boolean;
  sheet: boolean;
  dark: boolean;
  pos: PopPos;
  popRef: React.RefObject<HTMLDivElement>;
  onClose: () => void;
  interactive?: boolean;
  popHandlers?: { onMouseEnter?: () => void; onMouseLeave?: () => void };
  children: ReactNode;
}) {
  const T = kpiTheme(dark);

  if (sheet) {
    return (
      <BottomSheet open={visible} onClose={onClose} handleColor={T.muted}>
        <div ref={popRef}>{children}</div>
      </BottomSheet>
    );
  }

  /* Mount portal only while open so closed table cells never keep idle
     backdrop-filter GPU layers alive in document.body. */
  if (!visible) return null;

  return createPortal(
    <div
      ref={popRef}
      role="tooltip"
      {...popHandlers}
      style={{
        position: "fixed",
        top: pos.top, bottom: pos.bottom, left: pos.left,
        width: pos.w, zIndex: 9999,
        pointerEvents: pinned || interactive ? "auto" : "none",
      }}
    >
      {/* Non-scrolling glass shell + inner scroll container keeps WebKit/Chromium backdrop-filter crisp */}
      <div
        className="glass-popover"
        style={{ borderRadius: 16, overflow: "hidden" }}
      >
        <div
          style={{
            overflowX: "hidden",
            overflowY: "auto",
            maxHeight: `min(calc(100dvh - 24px), ${pos.maxH}px)`,
          }}
        >
          {children}
        </div>
      </div>
      {/* Caret */}
      <div aria-hidden style={{
        position: "absolute", left: pos.caretLeft,
        transform: "translateX(-50%) rotate(45deg)",
        width: 10, height: 10,
        background: T.caretBg,
        backdropFilter: "blur(var(--glass-popover-blur)) saturate(1.85)",
        WebkitBackdropFilter: "blur(var(--glass-popover-blur)) saturate(1.85)",
        ...(pos.placement === "above"
          ? { bottom: -5, borderBottom: `1px solid ${T.caretBorder}`, borderRight: `1px solid ${T.caretBorder}` }
          : { top:    -5, borderTop:    `1px solid ${T.caretBorder}`, borderLeft:  `1px solid ${T.caretBorder}`, boxShadow: "inset 1px 1px 0 var(--glass-popover-shine)" }),
      }} />
    </div>,
    document.body
  );
}

// ─── mini bar ────────────────────────────────────────────────────────────────

function MiniBar({ value, color, trackBg }: { value: number | null | undefined; color: string; trackBg: string }) {
  return (
    <div style={{ height: 4, borderRadius: 999, overflow: "hidden", background: trackBg, width: 52, flexShrink: 0 }}>
      <div style={{
        height: "100%", borderRadius: 999,
        width: value != null ? `${Math.max(2, value)}%` : "0%",
        background: color,
        transition: "width 0.55s cubic-bezier(0.34,1.56,0.64,1)",
      }} />
    </div>
  );
}

function rankColor(v: number | null | undefined) {
  if (v == null) return "#9ca3af";
  if (v >= 72) return "#10b981";
  if (v >= 50) return "#84cc16";
  if (v >= 30) return "#eab308";
  return "#f97316";
}

// ─── section label ───────────────────────────────────────────────────────────

function SectionLabel({ text, dark }: { text: string; dark: boolean }) {
  return (
    <div style={{ fontSize: 9.5, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.12em", color: kpiTheme(dark).label, marginBottom: 5 }}>
      {text}
    </div>
  );
}

// ─── ① Trend Score Popover ───────────────────────────────────────────────────

const TREND_FACTORS: Array<{ key: string; label: string; weight: string }> = [
  { key: "rank_3m",        label: "3M",        weight: "22%" },
  { key: "rank_6m",        label: "6M",        weight: "22%" },
  { key: "rank_1y",        label: "1Y",        weight: "16%" },
  { key: "rank_1m",        label: "1M",        weight: "12%" },
  { key: "rank_benchmark", label: "Benchmark", weight: "8%"  },
  { key: "rank_rvol",      label: "RVOL",      weight: "5%"  },
  { key: "rank_52w",       label: "52W High",  weight: "5%"  },
  { key: "rank_ema",       label: "EMA",       weight: "5%"  },
  { key: "rank_sector",    label: "Sector",    weight: "5%"  },
];

function classifyTrend(score: number | null, dark: boolean) {
  if (score == null) return { label: "No Data", pill: { bg: "rgba(156,163,175,0.15)", color: dark ? "#cbd5e1" : "#64748b", border: "1px solid rgba(156,163,175,0.3)" } };
  if (score >= 80) return { label: "Strong Bullish", pill: { bg: "rgba(16,185,129,0.14)", color: dark ? "#34d399" : "#059669", border: "1px solid rgba(16,185,129,0.34)" } };
  if (score >= 65) return { label: "Bullish",        pill: { bg: "rgba(132,204,22,0.14)", color: dark ? "#a3e635" : "#65a30d", border: "1px solid rgba(132,204,22,0.34)" } };
  if (score >= 50) return { label: "Neutral",        pill: { bg: "rgba(234,179,8,0.14)",  color: dark ? "#fbbf24" : "#b45309", border: "1px solid rgba(234,179,8,0.34)"  } };
  if (score >= 35) return { label: "Weak",           pill: { bg: "rgba(249,115,22,0.14)", color: dark ? "#fb923c" : "#c2410c", border: "1px solid rgba(249,115,22,0.34)" } };
  return                 { label: "Bearish",         pill: { bg: "rgba(239,68,68,0.14)",  color: dark ? "#f87171" : "#b91c1c", border: "1px solid rgba(239,68,68,0.34)"  } };
}

interface TrendScorePopoverProps {
  m: WatchlistMetric | null;
  ts: TrendScoreBreakdown | null;
  children: ReactNode;
}

export function TrendScorePopover({ m, ts, children }: TrendScorePopoverProps) {
  const { anchorRef, popRef, visible, pinned, sheet, dark, pos, anchorProps, close } = useKpiPopover({ sheet: true });
  const T = kpiTheme(dark);
  const score = ts?.score;
  const { label: clsLabel, pill } = classifyTrend(score ?? null, dark);

  const scoreColor = dark
    ? (score == null ? T.muted : score >= 65 ? "#34d399" : score >= 50 ? "#a3e635" : score >= 35 ? "#fbbf24" : "#fb923c")
    : (score == null ? T.muted : score >= 65 ? "#059669" : score >= 50 ? "#65a30d" : score >= 35 ? "#b45309" : "#c2410c");

  return (
    <div ref={anchorRef} className="inline-flex w-full h-full items-center justify-center"
      {...anchorProps}>
      {children}
      <PopoverPortal visible={visible} pinned={pinned} sheet={sheet} dark={dark} pos={pos} popRef={popRef} onClose={close}>

        {/* Header */}
        <div style={{ padding: "13px 14px 10px", borderBottom: `1px solid ${T.divider}` }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6, marginBottom: 6 }}>
            <span style={{ fontSize: 9.5, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.13em", color: T.label }}>
              Trend Score
            </span>
            <span style={{ fontSize: 10.5, fontWeight: 600, borderRadius: 999, padding: "2px 9px", ...pill }}>
              {clsLabel}
            </span>
          </div>
          <div style={{ display: "flex", alignItems: "baseline", gap: 6 }}>
            <span style={{ fontSize: 36, lineHeight: 1, fontWeight: 700, fontVariantNumeric: "tabular-nums", color: scoreColor }}>
              {score != null ? fmtNum(score, 1) : "—"}
            </span>
            <span style={{ fontSize: 12, fontWeight: 500, paddingBottom: 2, color: T.muted }}>/100</span>
            <span style={{ fontSize: 10, color: T.muted, marginLeft: 4, paddingBottom: 2 }}>pure price · no institutional</span>
          </div>
        </div>

        {/* Rank factors — single-column so the flex bar fills all available width */}
        <div style={{ padding: "10px 14px" }}>
          <SectionLabel text="Percentile Ranks — universe wide" dark={dark} />
          <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
            {TREND_FACTORS.map(({ key, label, weight }) => {
              const v = ts?.factors[key] ?? null;
              return (
                <div key={key} style={{ display: "flex", alignItems: "center", gap: 7 }}>
                  {/* fixed-width label so the bar always starts at the same x */}
                  <span style={{ fontSize: 10, color: T.muted, width: 88, flexShrink: 0, whiteSpace: "nowrap" }}>
                    {label}
                    <span style={{ fontSize: 9, opacity: 0.6, marginLeft: 2 }}>·{weight}</span>
                  </span>
                  {/* flex bar fills all remaining space */}
                  <div style={{ flex: 1, height: 4, borderRadius: 999, background: T.trackBg, overflow: "hidden" }}>
                    <div style={{
                      height: "100%", borderRadius: 999,
                      width: v != null ? `${Math.max(2, v)}%` : "0%",
                      background: rankColor(v),
                      transition: "width 0.55s cubic-bezier(0.34,1.56,0.64,1)",
                    }} />
                  </div>
                  {/* fixed-width value on the right */}
                  <span style={{ fontSize: 10.5, fontWeight: 700, fontVariantNumeric: "tabular-nums", color: rankColor(v), width: 26, textAlign: "right", flexShrink: 0 }}>
                    {v != null ? Math.round(v) : "—"}
                  </span>
                </div>
              );
            })}
          </div>
        </div>

        {/* Raw returns */}
        <div style={{ padding: "8px 14px 10px", borderTop: `1px solid ${T.divider}` }}>
          <SectionLabel text="Raw Returns" dark={dark} />
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr 1fr", gap: 4 }}>
            {([["1M", m?.return_1m_pct], ["3M", m?.return_3m_pct], ["6M", m?.return_6m_pct], ["1Y", m?.return_1y_pct]] as [string, number | null | undefined][]).map(([lbl, val]) => (
              <div key={lbl} style={{ textAlign: "center" }}>
                <div style={{ fontSize: 9, color: T.muted, marginBottom: 1 }}>{lbl}</div>
                <div style={{ fontSize: 11, fontWeight: 600, fontVariantNumeric: "tabular-nums",
                  color: val == null ? T.muted : val >= 0 ? (dark ? "#34d399" : "#059669") : (dark ? "#fb923c" : "#c2410c") }}>
                  {val != null ? (val >= 0 ? "+" : "") + fmtNum(val, 1) + "%" : "—"}
                </div>
              </div>
            ))}
          </div>
        </div>

      </PopoverPortal>
    </div>
  );
}

// ─── ② Decision Signal Popover ───────────────────────────────────────────────

interface DecisionSignalPopoverProps {
  m: WatchlistMetric | null;
  d: DeliveryMetric | null;
  signal: { label: string; tone: string; reason: string };
  children: ReactNode;
}

function signalHeaderColor(tone: string, dark: boolean): { bg: string; text: string; border: string } {
  if (tone.includes("emerald")) return { bg: dark ? "rgba(16,185,129,0.14)" : "rgba(16,185,129,0.10)", text: dark ? "#34d399" : "#059669", border: dark ? "rgba(16,185,129,0.25)" : "rgba(16,185,129,0.20)" };
  if (tone.includes("lime"))    return { bg: dark ? "rgba(132,204,22,0.14)" : "rgba(132,204,22,0.10)", text: dark ? "#a3e635" : "#65a30d", border: dark ? "rgba(132,204,22,0.25)" : "rgba(132,204,22,0.20)" };
  if (tone.includes("amber"))   return { bg: dark ? "rgba(245,158,11,0.14)" : "rgba(245,158,11,0.10)", text: dark ? "#fbbf24" : "#b45309", border: dark ? "rgba(245,158,11,0.25)" : "rgba(245,158,11,0.20)" };
  if (tone.includes("red"))     return { bg: dark ? "rgba(239,68,68,0.14)"  : "rgba(239,68,68,0.10)",  text: dark ? "#f87171" : "#b91c1c", border: dark ? "rgba(239,68,68,0.25)"  : "rgba(239,68,68,0.20)"  };
  if (tone.includes("muted"))   return { bg: dark ? "rgba(100,116,139,0.12)": "rgba(100,116,139,0.08)", text: dark ? "#94a3b8" : "#64748b", border: dark ? "rgba(100,116,139,0.22)": "rgba(100,116,139,0.16)" };
  return { bg: "rgba(100,116,139,0.10)", text: dark ? "#94a3b8" : "#64748b", border: "rgba(100,116,139,0.18)" };
}

function contextRow(label: string, value: string | null | undefined, T: KpiTheme, rowBg: string) {
  return (
    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "3.5px 6px", borderRadius: 6, background: rowBg }}>
      <span style={{ fontSize: 10, color: T.muted }}>{label}</span>
      <span style={{ fontSize: 10.5, fontWeight: 600, color: T.heading, textAlign: "right", maxWidth: 130, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
        {value ?? "—"}
      </span>
    </div>
  );
}

export function DecisionSignalPopover({ m, d, signal, children }: DecisionSignalPopoverProps) {
  const { anchorRef, popRef, visible, pinned, sheet, dark, pos, anchorProps, close } = useKpiPopover();
  const T = kpiTheme(dark);
  const hc = signalHeaderColor(signal.tone, dark);
  const avgDelivery = d?.avg_delivery_1m ?? d?.avg_delivery_1w ?? null;

  return (
    <div ref={anchorRef} className="inline-flex w-full h-full items-center justify-center"
      {...anchorProps}>
      {children}
      <PopoverPortal visible={visible} pinned={pinned} sheet={sheet} dark={dark} pos={pos} popRef={popRef} onClose={close}>

        {/* Signal header */}
        <div style={{ padding: "12px 14px 11px", background: hc.bg, borderBottom: `1px solid ${T.divider}` }}>
          <div style={{ fontSize: 9.5, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.13em", color: T.label, marginBottom: 5 }}>
            Decision Signal
          </div>
          <div style={{ fontSize: 16, fontWeight: 700, color: hc.text, letterSpacing: "-0.02em", marginBottom: 6 }}>
            {signal.label}
          </div>
          <p style={{ fontSize: 11, lineHeight: 1.5, color: T.heading, margin: 0 }}>
            {signal.reason}
          </p>
        </div>

        {/* Context rows */}
        <div style={{ padding: "10px 14px", display: "flex", flexDirection: "column", gap: 3 }}>
          <SectionLabel text="Supporting context" dark={dark} />
          {contextRow("Phase",             m?.phase_label,              T, "transparent")}
          {contextRow("NMS",               m?.nms != null ? `${fmtNum(m.nms, 0)}${m.nms_band ? ` · ${m.nms_band}` : ""}` : null, T, T.row)}
          {contextRow("Momentum",          m?.classification,           T, "transparent")}
          {contextRow("Delivery signal",   d?.ai_delivery_signal,       T, T.row)}
          {contextRow("Delivery strength", d?.delivery_strength,        T, "transparent")}
          {contextRow("Avg delivery 1M",   avgDelivery != null ? fmtNum(avgDelivery, 1) + "%" : null, T, T.row)}
          {contextRow("RSI(14)",           m?.rsi != null ? fmtNum(m.rsi, 0) : null, T, "transparent")}
          {contextRow("1M return",         m?.return_1m_pct != null ? (m.return_1m_pct >= 0 ? "+" : "") + fmtNum(m.return_1m_pct, 1) + "%" : null, T, T.row)}
        </div>

      </PopoverPortal>
    </div>
  );
}

// ─── ③ Upside Potential Popover ──────────────────────────────────────────────

interface UpsidePopoverProps {
  upside: UpsidePotentialResult | null;
  m: WatchlistMetric | null;
  children: ReactNode;
}

const UPSIDE_FACTOR_META: Array<{ key: string; label: string; weight: string; inverted: boolean; note: string }> = [
  { key: "deceleration", label: "Momentum decel",  weight: "35%", inverted: true,  note: "Slowing = less upside" },
  { key: "ret_3m",       label: "3M return",        weight: "20%", inverted: true,  note: "Recent stretch proxy" },
  { key: "dist_52w",     label: "52W proximity",    weight: "15%", inverted: false, note: "Near high = anchoring" },
  { key: "momentum_age", label: "Trend age",        weight: "15%", inverted: true,  note: "Longer = higher rev prob" },
  { key: "ret_1y",       label: "1Y return",        weight: "10%", inverted: true,  note: "Bigger rally = less room" },
];

function upsideScoreColor(label: string, dark: boolean) {
  if (label === "High")     return dark ? "#34d399" : "#059669";
  if (label === "Moderate") return dark ? "#fbbf24" : "#b45309";
  if (label === "Limited")  return dark ? "#fb923c" : "#c2410c";
  return dark ? "rgba(255,255,255,0.35)" : "#9ca3af";
}

function upsidePill(label: string, dark: boolean): { bg: string; color: string; border: string } {
  if (label === "High")     return { bg: "rgba(16,185,129,0.14)",  color: dark ? "#34d399" : "#059669", border: "1px solid rgba(16,185,129,0.34)"  };
  if (label === "Moderate") return { bg: "rgba(234,179,8,0.14)",   color: dark ? "#fbbf24" : "#b45309", border: "1px solid rgba(234,179,8,0.34)"   };
  if (label === "Limited")  return { bg: "rgba(249,115,22,0.14)",  color: dark ? "#fb923c" : "#c2410c", border: "1px solid rgba(249,115,22,0.34)"  };
  return                           { bg: "rgba(156,163,175,0.14)", color: dark ? "#cbd5e1" : "#64748b", border: "1px solid rgba(156,163,175,0.34)" };
}

export function UpsidePopover({ upside, m, children }: UpsidePopoverProps) {
  const { anchorRef, popRef, visible, pinned, sheet, dark, pos, anchorProps, close } = useKpiPopover();
  const T = kpiTheme(dark);
  const score = upside?.score ?? null;
  const label = upside?.label ?? "—";
  const pill = upsidePill(label, dark);
  const scoreColor = upsideScoreColor(label, dark);
  const isAccel = (upside?.factors.deceleration ?? null) != null && (upside?.factors.deceleration ?? 0) > 0;

  return (
    <div ref={anchorRef} className="inline-flex w-full h-full items-center justify-center"
      {...anchorProps}>
      {children}
      <PopoverPortal visible={visible} pinned={pinned} sheet={sheet} dark={dark} pos={pos} popRef={popRef} onClose={close}>

        {/* Header */}
        <div style={{ padding: "12px 14px 10px", borderBottom: `1px solid ${T.divider}` }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6, marginBottom: 5 }}>
            <span style={{ fontSize: 9.5, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.13em", color: T.label }}>
              Upside Potential
            </span>
            <span style={{ fontSize: 10.5, fontWeight: 600, borderRadius: 999, padding: "2px 9px", ...pill }}>
              {label}
            </span>
          </div>
          <div style={{ display: "flex", alignItems: "baseline", gap: 6 }}>
            <span style={{ fontSize: 36, lineHeight: 1, fontWeight: 700, fontVariantNumeric: "tabular-nums", color: scoreColor }}>
              {score != null ? fmtNum(score, 0) : "—"}
            </span>
            <span style={{ fontSize: 12, color: T.muted, paddingBottom: 2 }}>/100</span>
            {isAccel && (
              <span style={{ fontSize: 10, marginLeft: 4, paddingBottom: 2, color: dark ? "#34d399" : "#059669", fontWeight: 600 }}>
                ↑ Accelerating
              </span>
            )}
          </div>
        </div>

        {/* Factors */}
        <div style={{ padding: "10px 14px" }}>
          <SectionLabel text={`Factors · percentile-ranked within watchlist`} dark={dark} />
          <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
            {UPSIDE_FACTOR_META.map(({ key, label: flabel, weight, inverted, note }) => {
              const rawVal = upside?.factors[key] ?? null;
              // For display purposes show the raw factor value, not its rank
              let displayVal: string;
              if (rawVal == null) {
                displayVal = "—";
              } else if (key === "deceleration") {
                displayVal = (rawVal >= 0 ? "+" : "") + fmtNum(rawVal * 100, 1) + "%";
              } else if (key === "momentum_age") {
                displayVal = fmtNum(rawVal, 0) + " pts";
              } else if (key === "dist_52w") {
                displayVal = fmtNum(rawVal * 100, 1) + "%";
              } else if (key === "ret_1y" || key === "ret_3m") {
                displayVal = (rawVal >= 0 ? "+" : "") + fmtNum(rawVal * 100, 1) + "%";
              } else {
                displayVal = fmtNum(rawVal, 1);
              }

              return (
                <div key={key} style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 8 }}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 5 }}>
                      <span style={{ fontSize: 10.5, fontWeight: 600, color: T.heading }}>{flabel}</span>
                      <span style={{ fontSize: 9, color: T.muted }}>{weight}</span>
                      {inverted && <span style={{ fontSize: 9, color: T.muted, fontStyle: "italic" }}>inv</span>}
                    </div>
                    <span style={{ fontSize: 9.5, color: T.muted }}>{note}</span>
                  </div>
                  <span style={{ fontSize: 11, fontWeight: 700, fontVariantNumeric: "tabular-nums", flexShrink: 0,
                    color: rawVal == null ? T.muted
                      : key === "deceleration" ? (rawVal > 0 ? (dark ? "#34d399" : "#059669") : (dark ? "#fb923c" : "#c2410c"))
                      : T.heading }}>
                    {displayVal}
                  </span>
                </div>
              );
            })}
          </div>
        </div>

        {/* Backtest footer */}
        <div style={{ padding: "7px 14px 10px", borderTop: `1px solid ${T.divider}` }}>
          <p style={{ fontSize: 9.5, lineHeight: 1.5, color: T.muted, margin: 0 }}>
            Fwd-3M backtest · 240 stocks: +1.21% spread · 70.3% hit · IR 0.48
            <br />48 mid/small: +4.40% spread · 70.3% hit · IR 1.08
          </p>
        </div>

      </PopoverPortal>
    </div>
  );
}

// ─── ④ Momentum Score Popover ────────────────────────────────────────────────

const MOM_W = 380;

function momPill(label: string | null | undefined, dark: boolean): { bg: string; color: string; border: string } {
  if (label === "Strong Bullish") return { bg: "rgba(16,185,129,0.12)", color: dark ? "#34d399" : "#059669", border: "1px solid rgba(16,185,129,0.3)" };
  if (label === "Bullish")        return { bg: "rgba(132,204,22,0.12)", color: dark ? "#a3e635" : "#65a30d", border: "1px solid rgba(132,204,22,0.3)" };
  if (label === "Neutral")        return { bg: "rgba(234,179,8,0.12)",  color: dark ? "#fbbf24" : "#b45309", border: "1px solid rgba(234,179,8,0.3)"  };
  if (label === "Weak")           return { bg: "rgba(249,115,22,0.12)", color: dark ? "#fb923c" : "#c2410c", border: "1px solid rgba(249,115,22,0.3)" };
  if (label === "Bearish")        return { bg: "rgba(239,68,68,0.12)",  color: dark ? "#f87171" : "#b91c1c", border: "1px solid rgba(239,68,68,0.3)"  };
  return { bg: "rgba(156,163,175,0.12)", color: "#9ca3af", border: "1px solid rgba(156,163,175,0.3)" };
}

function momScoreColor(label: string | null | undefined, dark: boolean): string {
  if (label === "Strong Bullish") return dark ? "#34d399" : "#059669";
  if (label === "Bullish")        return dark ? "#a3e635" : "#65a30d";
  if (label === "Neutral")        return dark ? "#fbbf24" : "#b45309";
  if (label === "Weak")           return dark ? "#fb923c" : "#c2410c";
  if (label === "Bearish")        return dark ? "#f87171" : "#b91c1c";
  return dark ? "rgba(255,255,255,0.3)" : "#9ca3af";
}

function ppColor(v: number | null | undefined, dark: boolean): string {
  if (v == null) return dark ? "rgba(255,255,255,0.3)" : "#9ca3af";
  if (v > 0.01) return dark ? "#34d399" : "#059669";
  if (v < -0.01) return dark ? "#fb923c" : "#c2410c";
  return dark ? "rgba(255,255,255,0.55)" : "#6b7280";
}

function fmtPp(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v as number)) return "—";
  return (v > 0 ? "+" : "") + fmtNum(v, 2) + " pp";
}

function fmtRetSign(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v as number)) return "—";
  return (v > 0 ? "+" : "") + fmtNum(v, 1) + "%";
}

function fmtVal(v: number | null | undefined, decimals = 2, suffix = ""): string {
  if (v == null || Number.isNaN(v as number)) return "—";
  return fmtNum(v, decimals) + suffix;
}

const MOM_TABS: { id: MomentumTab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "holdings", label: "Holdings" },
  { id: "factors",  label: "Factors"  },
];

const WEIGHTS: [string, number, string][] = [
  ["Price", 35, "#3b82f6"],
  ["Inst",  40, "#8b5cf6"],
  ["Deliv", 15, "#f97316"],
  ["Trend", 10, "#10b981"],
];

interface MomentumScorePopoverProps {
  m: WatchlistMetric | null;
  children: ReactNode;
}

export function MomentumScorePopover({ m, children }: MomentumScorePopoverProps) {
  const { anchorRef, popRef, visible, pinned, sheet, dark, pos, anchorProps, popHandlers, close } =
    useKpiPopover({ sheet: true, width: MOM_W, interactive: true });
  const [tab, setTab] = useState<MomentumTab>("overview");

  const T = kpiTheme(dark);
  const score = m?.momentum_score ?? null;
  const cls   = m?.classification ?? null;
  const pill  = momPill(cls, dark);
  const scoreCol = momScoreColor(cls, dark);
  return (
    <div
      ref={anchorRef}
      className="inline-flex w-full h-full items-center justify-center"
      {...anchorProps}
    >
      {children}
      <PopoverPortal
        visible={visible} pinned={pinned} sheet={sheet} dark={dark} pos={pos}
        popRef={popRef} onClose={close} interactive popHandlers={popHandlers}
      >

            {/* ── Header: score + tab strip ── */}
            <div style={{ padding: "13px 14px 10px", borderBottom: `1px solid ${T.divider}` }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 6 }}>
                <span style={{ fontSize: 9.5, fontWeight: 600, textTransform: "uppercase" as const, letterSpacing: "0.13em", color: T.label }}>
                  Momentum Score
                </span>
                <span style={{ fontSize: 10.5, fontWeight: 600, borderRadius: 999, padding: "2px 9px", ...pill }}>
                  {cls ?? "No Data"}
                </span>
              </div>
              <div style={{ display: "flex", alignItems: "baseline", gap: 6, marginBottom: 6 }}>
                <span style={{ fontSize: 34, lineHeight: 1, fontWeight: 700, fontVariantNumeric: "tabular-nums" as const, color: scoreCol }}>
                  {score != null ? fmtNum(score, 1) : "—"}
                </span>
                <span style={{ fontSize: 11, fontWeight: 500, paddingBottom: 2, color: T.muted }}>/100</span>
              </div>
              {/* Meta: Raw / Prev / Confidence */}
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 4, marginBottom: 10 }}>
                {([
                  ["Raw",        fmtVal(m?.raw_momentum_score, 1)],
                  ["Prev",       fmtVal(m?.previous_momentum_score, 1)],
                  ["Confidence", m?.momentum_confidence != null ? fmtNum(m.momentum_confidence * 100, 0) + "%" : "—"],
                ] as [string, string][]).map(([lbl, val]) => (
                  <div key={lbl} style={{ background: T.row, borderRadius: 6, padding: "4px 6px" }}>
                    <div style={{ fontSize: 9, color: T.muted, marginBottom: 1 }}>{lbl}</div>
                    <div style={{ fontSize: 11, fontWeight: 600, fontVariantNumeric: "tabular-nums" as const, color: T.heading }}>{val}</div>
                  </div>
                ))}
              </div>
              {/* Tab strip */}
              <div style={{ display: "flex", gap: 3, background: T.row, borderRadius: 8, padding: 3 }}>
                {MOM_TABS.map(({ id, label }) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setTab(id)}
                    style={{
                      flex: 1, padding: "4px 0", borderRadius: 6, border: "none",
                      fontSize: 11, fontWeight: tab === id ? 600 : 500, cursor: "pointer",
                      background: tab === id ? (dark ? "rgba(255,255,255,0.10)" : "rgba(255,255,255,0.80)") : "transparent",
                      color: tab === id ? T.heading : T.muted,
                      boxShadow: tab === id ? "0 1px 3px rgba(0,0,0,0.12)" : "none",
                      transition: "all 140ms",
                    }}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            {/* ── Tab: Overview ── */}
            {tab === "overview" && (
              <>
                {/* Composite weights */}
                <div style={{ padding: "10px 14px 8px", borderBottom: `1px solid ${T.divider}` }}>
                  <SectionLabel text="Composite Weights" dark={dark} />
                  <div style={{ display: "flex", gap: 3 }}>
                    {WEIGHTS.map(([lbl, pct, col]) => (
                      <div key={lbl} style={{ flex: pct, minWidth: 0 }}>
                        <div style={{ height: 6, borderRadius: 3, background: col, opacity: 0.75, marginBottom: 3 }} />
                        <div style={{ fontSize: 9, color: T.muted, textAlign: "center" as const, lineHeight: 1.3 }}>
                          {lbl}<br />{pct}%
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Institutional */}
                <div style={{ padding: "10px 14px 8px", borderBottom: `1px solid ${T.divider}` }}>
                  <SectionLabel text="Institutional" dark={dark} />
                  <div style={{ display: "flex", flexDirection: "column" as const, gap: 4 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <span style={{ fontSize: 10, color: T.muted }}>Quarter</span>
                      <span style={{ fontSize: 10.5, fontWeight: 600, color: T.heading }}>
                        {m?.institutional_quarter ?? "—"}
                        {m?.institutional_previous_quarter ? ` vs ${m.institutional_previous_quarter}` : ""}
                      </span>
                    </div>
                    {m?.institutional_signal ? (
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                        <span style={{ fontSize: 10, color: T.muted, flexShrink: 0 }}>Signal</span>
                        <span style={{ fontSize: 10.5, fontWeight: 600, color: T.heading, textAlign: "right" as const, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" as const, maxWidth: 200 }}>
                          {m.institutional_signal}
                        </span>
                      </div>
                    ) : null}
                    {m?.institutional_signal_tags?.length ? (
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                        <span style={{ fontSize: 10, color: T.muted, flexShrink: 0, paddingTop: 1 }}>Tags</span>
                        <span style={{ fontSize: 10, color: dark ? "#fbbf24" : "#b45309", fontWeight: 500, textAlign: "right" as const }}>
                          {m.institutional_signal_tags.join(" · ")}
                        </span>
                      </div>
                    ) : null}
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 4 }}>
                      <div style={{ background: T.row, borderRadius: 6, padding: "4px 6px" }}>
                        <div style={{ fontSize: 9, color: T.muted, marginBottom: 1 }}>Inst. Score</div>
                        <div style={{ fontSize: 11, fontWeight: 600, fontVariantNumeric: "tabular-nums" as const, color: T.heading }}>{fmtVal(m?.institutional_score, 1)}</div>
                      </div>
                      <div style={{ background: T.row, borderRadius: 6, padding: "4px 6px" }}>
                        <div style={{ fontSize: 9, color: T.muted, marginBottom: 1 }}>Smoothed</div>
                        <div style={{ fontSize: 11, fontWeight: 600, fontVariantNumeric: "tabular-nums" as const, color: T.heading }}>{fmtVal(m?.institutional_smoothed_score, 1)}</div>
                      </div>
                    </div>
                  </div>
                </div>

                {/* Penalty + smoothing */}
                <div style={{ padding: "8px 14px 10px" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 4 }}>
                    <span style={{ fontSize: 10, color: T.muted }}>Penalty total</span>
                    <span style={{ fontSize: 10.5, fontWeight: 600, color: m?.penalty_total ? (dark ? "#fb923c" : "#c2410c") : T.muted }}>
                      {m?.penalty_total ? fmtNum(m.penalty_total, 1) : "0"}
                      {m?.penalties?.length ? (
                        <span style={{ fontWeight: 400, marginLeft: 5, fontSize: 9.5 }}>
                          · {m.penalties.join(", ")}
                        </span>
                      ) : null}
                    </span>
                  </div>
                  <div style={{ fontSize: 9.5, color: T.muted }}>Smoothing: prev × 70% + new × 30%</div>
                </div>
              </>
            )}

            {/* ── Tab: Holdings ── */}
            {tab === "holdings" && (
              <div style={{ padding: "10px 14px 10px" }}>
                <SectionLabel text="Holdings — QoQ Δ + 4Q Trailing" dark={dark} />
                <div style={{ display: "grid", gridTemplateColumns: "58px 52px 68px 68px 1fr", gap: 3, marginBottom: 5, paddingBottom: 4, borderBottom: `1px solid ${T.divider}` }}>
                  {(["Entity", "Hold", "Δ pp", "4Q cum", "Trend"] as string[]).map((h, i) => (
                    <span key={h} style={{ fontSize: 9, fontWeight: 600, textTransform: "uppercase" as const, letterSpacing: "0.08em", color: T.muted, textAlign: (i === 0 ? "left" : "right") as "left" | "right" }}>
                      {h}
                    </span>
                  ))}
                </div>
                {([
                  { lbl: "FII",      hold: m?.fii_holding,         chg: m?.fii_change,         cum: m?.fii_cumulative_4q,      streak: m?.fii_pos_streak,    dir: m?.fii_trend_direction,       posDir: true  },
                  { lbl: "DII",      hold: m?.dii_holding,         chg: m?.dii_change,         cum: m?.dii_cumulative_4q,      streak: m?.dii_pos_streak,    dir: m?.dii_trend_direction,       posDir: true  },
                  { lbl: "Promoter", hold: m?.promoter_holding,    chg: m?.promoter_change,    cum: m?.promoter_cumulative_4q, streak: null,                 dir: m?.promoter_trend_direction,  posDir: false },
                  { lbl: "MF",       hold: m?.mutual_fund_holding, chg: m?.mutual_fund_change, cum: null,                     streak: null,                 dir: null,                         posDir: false },
                  { lbl: "Retail",   hold: m?.retail_holding,      chg: m?.retail_change,      cum: m?.retail_cumulative_4q,  streak: m?.retail_neg_streak, dir: m?.retail_trend_direction,    posDir: false },
                ] as { lbl: string; hold: number | null | undefined; chg: number | null | undefined; cum: number | null | undefined; streak: number | null | undefined; dir: string | null | undefined; posDir: boolean }[]).map((row, i) => (
                  <div key={row.lbl} style={{ display: "grid", gridTemplateColumns: "58px 52px 68px 68px 1fr", gap: 3, padding: "3.5px 3px", borderRadius: 4, background: i % 2 === 1 ? T.row : "transparent" }}>
                    <span style={{ fontSize: 10.5, fontWeight: 600, color: T.heading }}>{row.lbl}</span>
                    <span style={{ fontSize: 10.5, fontVariantNumeric: "tabular-nums" as const, color: T.heading, textAlign: "right" as const }}>
                      {fmtVal(row.hold, 2, "%")}
                    </span>
                    <span style={{ fontSize: 10.5, fontVariantNumeric: "tabular-nums" as const, color: ppColor(row.chg, dark), textAlign: "right" as const }}>
                      {fmtPp(row.chg)}
                    </span>
                    <span style={{ fontSize: 10.5, fontVariantNumeric: "tabular-nums" as const, color: ppColor(row.cum, dark), textAlign: "right" as const }}>
                      {row.cum != null ? fmtPp(row.cum) : "—"}
                    </span>
                    <span style={{ fontSize: 9.5, color: T.muted, textAlign: "right" as const, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" as const }}>
                      {[
                        row.dir,
                        row.streak != null ? `${Math.abs(row.streak)}Q${row.posDir ? "↑" : "↓"}` : null,
                      ].filter(Boolean).join(" · ") || "—"}
                    </span>
                  </div>
                ))}
                {m?.institutional_source ? (
                  <div style={{ marginTop: 8, paddingTop: 6, borderTop: `1px solid ${T.divider}`, fontSize: 9.5, color: T.muted }}>
                    Source: {m.institutional_source}
                    {m.institutional_confidence != null ? ` · confidence ${fmtNum(m.institutional_confidence * 100, 0)}%` : ""}
                  </div>
                ) : null}
              </div>
            )}

            {/* ── Tab: Factors ── */}
            {tab === "factors" && (
              <div style={{ padding: "10px 14px 10px" }}>
                <SectionLabel text="Percentile Ranks" dark={dark} />
                <div style={{ display: "flex", flexDirection: "column" as const, gap: 5, marginBottom: 10 }}>
                  {([
                    ["1M",     m?.rank_1m],
                    ["3M",     m?.rank_3m],
                    ["6M",     m?.rank_6m],
                    ["1Y",     m?.rank_1y],
                    ["RVOL",   m?.rank_rvol],
                    ["52W Hi", m?.rank_52w],
                    ["EMA",    m?.rank_ema],
                  ] as [string, number | null | undefined][]).map(([lbl, v]) => (
                    <div key={lbl} style={{ display: "flex", alignItems: "center", gap: 7 }}>
                      <span style={{ fontSize: 10, color: T.muted, width: 52, flexShrink: 0 }}>{lbl}</span>
                      <div style={{ flex: 1, height: 4, borderRadius: 999, background: T.trackBg, overflow: "hidden" }}>
                        <div style={{
                          height: "100%", borderRadius: 999,
                          width: v != null ? `${Math.max(2, v)}%` : "0%",
                          background: rankColor(v),
                          transition: "width 0.55s cubic-bezier(0.34,1.56,0.64,1)",
                        }} />
                      </div>
                      <span style={{ fontSize: 10.5, fontWeight: 700, fontVariantNumeric: "tabular-nums" as const, color: rankColor(v), width: 26, textAlign: "right" as const, flexShrink: 0 }}>
                        {v != null ? Math.round(v) : "—"}
                      </span>
                    </div>
                  ))}
                </div>
                <div style={{ height: 1, background: T.divider, marginBottom: 8 }} />
                <SectionLabel text="Raw Factors" dark={dark} />
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "4px 12px" }}>
                  {([
                    ["1M Return",  fmtRetSign(m?.return_1m_pct)],
                    ["3M Return",  fmtRetSign(m?.return_3m_pct)],
                    ["6M Return",  fmtRetSign(m?.return_6m_pct)],
                    ["Rel Volume", m?.relative_volume != null ? fmtNum(m.relative_volume, 2) + "x" : "—"],
                    ["52W Dist",   m?.distance_from_52w_high != null ? fmtNum(m.distance_from_52w_high * 100, 1) + "%" : "—"],
                    ["EMA Align",  fmtVal(m?.ema_alignment, 1)],
                    ["Breakout",   fmtVal(m?.breakout_strength, 1)],
                  ] as [string, string][]).map(([lbl, val]) => (
                    <div key={lbl} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "2px 0" }}>
                      <span style={{ fontSize: 10, color: T.muted }}>{lbl}</span>
                      <span style={{ fontSize: 10.5, fontWeight: 600, fontVariantNumeric: "tabular-nums" as const, color: T.heading }}>{val}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

      </PopoverPortal>
    </div>
  );
}
