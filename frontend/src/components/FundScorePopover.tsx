import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { WatchlistMetric } from "@/types/api";
import { fmtNum } from "@/lib/format";
import { glassPopoverTheme, isDarkTheme } from "@/lib/glassPopoverTheme";

// ─── band helpers ────────────────────────────────────────────────────────────

function bandLabel(score: number | null | undefined): string {
  if (score == null || Number.isNaN(score)) return "No Data";
  if (score >= 72) return "Strong";
  if (score >= 56) return "Good";
  if (score >= 40) return "Fair";
  return "Weak";
}

type BandColors = { pill: { bg: string; color: string; border: string }; score: { light: string; dark: string } };

function bandColors(label: string, dark: boolean): BandColors {
  if (label === "Strong") return {
    pill:  { bg: "rgba(16,185,129,0.14)", color: dark ? "#34d399" : "#059669", border: "1px solid rgba(16,185,129,0.34)" },
    score: { light: "#059669", dark: "#34d399" },
  };
  if (label === "Good") return {
    pill:  { bg: "rgba(132,204,22,0.14)", color: dark ? "#a3e635" : "#65a30d", border: "1px solid rgba(132,204,22,0.34)" },
    score: { light: "#65a30d", dark: "#a3e635" },
  };
  if (label === "Fair") return {
    pill:  { bg: "rgba(234,179,8,0.14)", color: dark ? "#fbbf24" : "#b45309", border: "1px solid rgba(234,179,8,0.34)" },
    score: { light: "#b45309", dark: "#fbbf24" },
  };
  return {
    pill:  { bg: "rgba(249,115,22,0.14)", color: dark ? "#fb923c" : "#c2410c", border: "1px solid rgba(249,115,22,0.34)" },
    score: { light: "#c2410c", dark: "#fb923c" },
  };
}

function pillarBarColor(score: number | null | undefined): string {
  if (score == null) return "#d1d5db";
  if (score >= 72) return "#10b981";
  if (score >= 56) return "#84cc16";
  if (score >= 40) return "#eab308";
  return "#f97316";
}

function pillarScoreColor(score: number | null | undefined, dark: boolean): string {
  if (score == null) return dark ? "rgba(255,255,255,0.30)" : "#9ca3af";
  if (score >= 72) return dark ? "#34d399" : "#059669";
  if (score >= 56) return dark ? "#a3e635" : "#65a30d";
  if (score >= 40) return dark ? "#fbbf24" : "#b45309";
  return dark ? "#fb923c" : "#c2410c";
}

// ─── types ───────────────────────────────────────────────────────────────────

interface Pillar {
  label: string;
  weight: string;
  score: number | null | undefined;
  note: string;
}

interface Props {
  m: WatchlistMetric | null;
  children: React.ReactNode;
}

// ─── component ───────────────────────────────────────────────────────────────

/**
 * Positioning rules
 * ─────────────────
 * When placing ABOVE the anchor we pin the popover's **bottom** edge to
 * `r.top - GAP` via `position: fixed; bottom: ...`.  This is the key fix:
 * the old code used a hardcoded POPOVER_H estimate for `top`, which placed
 * the container too high — the caret (bottom: -5) ended up visually pointing
 * at the row *below* the one that was hovered.
 *
 * When placing BELOW we still use `top: r.bottom + GAP` as normal.
 *
 * We also compute a `caretLeft` offset so the caret always points at the
 * horizontal centre of the anchor cell even when the popover is edge-clamped.
 */

const POPOVER_W = 300;
const GAP       = 8;

export function FundScorePopover({ m, children }: Props) {
  const anchorRef = useRef<HTMLDivElement>(null);
  const popRef = useRef<HTMLDivElement>(null);
  const closeTimerRef = useRef<number | null>(null);
  const [visible, setVisible] = useState(false);
  const [pos, setPos] = useState<{
    placement: "above" | "below";
    top?: number;
    bottom?: number;
    left: number;
    caretLeft: number;          // px from left edge of popover to caret centre
    maxH: number;
  }>({ placement: "above", top: 0, left: 0, caretLeft: POPOVER_W / 2, maxH: 420 });
  const [dark, setDark] = useState(false);

  const T = glassPopoverTheme(dark);
  const weightTagStyle = dark
    ? { background: "rgba(255, 255, 255, 0.08)", color: T.muted }
    : { background: "rgba(15, 23, 42, 0.06)", color: T.muted };
  const score = m?.fundamental_score;
  const coverage = m?.data_coverage ?? 0;
  const isPartial = score != null && coverage < 0.75;
  const label = bandLabel(score);
  const colors = bandColors(label, dark);

  const pillars: Pillar[] = [
    { label: "Quality",           weight: "35%", score: m?.quality_score,    note: "ROE · ROCE · OPM · D/E" },
    { label: "Governance",        weight: "22%", score: m?.governance_score, note: "Promoter trend · pledge level · pledge change" },
    { label: "Growth",            weight: "18%", score: m?.growth_score,     note: "Sales growth · Profit growth" },
    { label: "Valuation",         weight: "15%", score: m?.valuation_score,  note: "P/E · PEG · P/B (inverted)" },
    { label: "Business Delivery", weight: "10%", score: m?.delivery_score,   note: "1Y return vs sector peers — value-trap filter" },
  ];

  function reposition() {
    if (!anchorRef.current) return;
    const r   = anchorRef.current.getBoundingClientRect();
    const vw  = window.innerWidth;
    const vh  = window.innerHeight;

    // Prefer placing above; fall back to below only when there's more room below.
    const spaceAbove = r.top;
    const spaceBelow = vh - r.bottom;
    const placement  = spaceAbove >= spaceBelow ? "above" : "below";

    // Horizontal: centre over the anchor, then clamp to viewport edges.
    const anchorCentreX = r.left + r.width / 2;
    const rawLeft       = anchorCentreX - POPOVER_W / 2;
    const left          = Math.max(12, Math.min(rawLeft, vw - POPOVER_W - 12));

    // Caret should always point at the anchor centre, not the popover centre.
    const caretLeft = Math.min(
      Math.max(16, anchorCentreX - left),
      POPOVER_W - 16,
    );

    if (placement === "above") {
      // Pin the BOTTOM of the popover container to just above the anchor.
      // `bottom` in fixed positioning = distance from viewport bottom.
      const bottom = vh - r.top + GAP;
      const maxH = Math.max(160, r.top - GAP - 12);
      setPos({ placement, bottom, left, caretLeft, maxH });
    } else {
      const maxH = Math.max(160, vh - r.bottom - GAP - 12);
      setPos({ placement, top: r.bottom + GAP, left, caretLeft, maxH });
    }
  }

  function cancelClose() {
    if (closeTimerRef.current != null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }

  function show() {
    cancelClose();
    setDark(isDarkTheme());
    reposition();
    setVisible(true);
  }
  function hide() {
    cancelClose();
    closeTimerRef.current = window.setTimeout(() => setVisible(false), 110);
  }

  useEffect(() => () => cancelClose(), []);

  useEffect(() => {
    if (!visible) return;
    const onScroll = (e: Event) => {
      if (popRef.current && e.target instanceof Node && popRef.current.contains(e.target)) return;
      setVisible(false);
    };
    const dismiss = () => setVisible(false);
    window.addEventListener("scroll",  onScroll, { passive: true, capture: true });
    window.addEventListener("resize",  dismiss, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll, { capture: true });
      window.removeEventListener("resize", dismiss);
    };
  }, [visible]);

  /* Mount portal only while open so closed table cells never keep idle
     backdrop-filter GPU layers alive in document.body. */
  const popover = visible
    ? createPortal(
        <div
          ref={popRef}
          role="tooltip"
          onMouseEnter={cancelClose}
          onMouseLeave={hide}
          style={{
            position:  "fixed",
            top:       pos.top,
            bottom:    pos.bottom,
            left:      pos.left,
            width:     POPOVER_W,
            zIndex:    9999,
            pointerEvents: "auto",
          }}
        >
          {/* ── Card shell (non-scrolling backdrop-filter wrapper + inner scroll container) ── */}
          <div
            className="glass-popover"
            style={{
              borderRadius: 16,
              overflow: "hidden",
            }}
          >
            <div
              style={{
                overflowX: "hidden",
                overflowY: "auto",
                maxHeight: `min(calc(100dvh - 24px), ${pos.maxH}px)`,
              }}
            >
        {/* ── Header ── */}
        <div style={{ padding: "16px 16px 12px", borderBottom: `1px solid ${T.divider}` }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
            <span style={{ fontSize: 10, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.14em", color: T.label }}>
              Fundamental Score
            </span>
            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
              {isPartial && (
                <span style={{
                  borderRadius: 999, padding: "2px 8px", fontSize: 10, fontWeight: 600,
                  background: "rgba(245,158,11,0.12)", color: dark ? "#fbbf24" : "#b45309",
                  border: "1px solid rgba(245,158,11,0.30)",
                }}>
                  Partial data
                </span>
              )}
              <span style={{
                borderRadius: 999, padding: "2px 10px", fontSize: 11, fontWeight: 600,
                background: colors.pill.bg, color: colors.pill.color, border: colors.pill.border,
              }}>
                {label}
              </span>
            </div>
          </div>
          <div style={{ marginTop: 8, display: "flex", alignItems: "baseline", gap: 8 }}>
            <span style={{
              fontSize: 40, lineHeight: 1, fontWeight: 700, fontVariantNumeric: "tabular-nums",
              color: score != null ? (dark ? colors.score.dark : colors.score.light) : T.muted,
            }}>
              {score != null ? fmtNum(score, 1) : "—"}
            </span>
            <span style={{ fontSize: 13, fontWeight: 500, paddingBottom: 2, color: T.muted }}>/ 100</span>
          </div>
        </div>

        {/* ── Pillars ── */}
        <div style={{ padding: "14px 16px", display: "flex", flexDirection: "column", gap: 14 }}>
          {pillars.map((p) => (
            <div key={p.label}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 6 }}>
                <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
                  <span style={{ fontSize: 13, fontWeight: 600, color: T.heading }}>{p.label}</span>
                  <span style={{
                    fontSize: 10, fontWeight: 500, borderRadius: 4, padding: "1px 6px",
                    ...weightTagStyle,
                  }}>
                    {p.weight}
                  </span>
                </div>
                <span style={{ fontSize: 13, fontWeight: 700, fontVariantNumeric: "tabular-nums", color: pillarScoreColor(p.score, dark) }}>
                  {p.score != null ? fmtNum(p.score, 0) : "—"}
                </span>
              </div>
              <div style={{ height: 6, borderRadius: 999, overflow: "hidden", background: "var(--track-bg)" }}>
                <div style={{
                  height: "100%", borderRadius: 999,
                  width: p.score != null ? `${Math.max(2, p.score)}%` : "0%",
                  background: pillarBarColor(p.score),
                  transition: "width 0.65s cubic-bezier(0.34,1.56,0.64,1)",
                }} />
              </div>
              <p style={{ marginTop: 4, fontSize: 10.5, lineHeight: 1.4, color: T.muted }}>{p.note}</p>
            </div>
          ))}
        </div>

        {/* ── Footer ── */}
        <div style={{ padding: "8px 16px 14px", borderTop: `1px solid ${T.divider}` }}>
          <p style={{ fontSize: 10.5, lineHeight: 1.4, color: T.muted }}>
            Sector-relative percentile ranks · universe fallback when &lt;5 peers · §12.12
          </p>
        </div>
            </div>
      </div>

      {/* ── Caret — points exactly at the anchor cell centre ── */}
      <div
        aria-hidden
        style={{
          position:  "absolute",
          left:      pos.caretLeft,
          transform: "translateX(-50%) rotate(45deg)",
          width: 10, height: 10,
          background: T.caretBg,
          backdropFilter: "blur(var(--glass-popover-blur)) saturate(1.85)",
          WebkitBackdropFilter: "blur(var(--glass-popover-blur)) saturate(1.85)",
          ...(pos.placement === "above"
            ? { bottom: -5, borderBottom: `1px solid ${T.caretBorder}`, borderRight: `1px solid ${T.caretBorder}` }
            : { top:    -5, borderTop:    `1px solid ${T.caretBorder}`, borderLeft:  `1px solid ${T.caretBorder}`, boxShadow: "inset 1px 1px 0 var(--glass-popover-shine)" }),
        }}
      />
    </div>,
    document.body
  ) : null;

  return (
    <div
      ref={anchorRef}
      className="inline-flex w-full h-full items-center justify-center"
      onMouseEnter={show}
      onMouseLeave={hide}
    >
      {children}
      {popover}
    </div>
  );
}
