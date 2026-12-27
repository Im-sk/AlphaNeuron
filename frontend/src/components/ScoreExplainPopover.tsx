/**
 * ScoreExplainPopover — hover/click explainability for any major score.
 *
 * Lazy-fetches `/api/explain/{symbol}/{scoreType}` on first open (react-query).
 * Light/dark aware via glassPopoverTheme (same language as KpiPopover / GlassPopover).
 */

import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import {
  GLASS_POPOVER_GAP,
  glassPopoverTheme,
  isDarkTheme,
  type GlassPopoverTheme,
} from "@/lib/glassPopoverTheme";
import { fetchScoreExplain } from "@/api/explainApi";
import type { ScoreExplainPayload } from "@/types/explain";

const POP_W = 320;

type Props = {
  symbol: string;
  scoreType: string;
  children: ReactNode;
};

function fmtUpdated(iso: string | null | undefined): string {
  if (!iso) return "Updated —";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "Updated —";
  return `Updated ${d.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
  })}`;
}

function confChip(level: string, T: GlassPopoverTheme): { bg: string; fg: string } {
  const l = level.toLowerCase();
  if (l === "high") return { bg: "rgba(16,185,129,0.18)", fg: "#059669" };
  if (l === "medium") return { bg: "rgba(245,158,11,0.18)", fg: "#d97706" };
  return { bg: "rgba(239,68,68,0.15)", fg: "#dc2626" };
}

function freshChip(status: string): { bg: string; fg: string; label: string } {
  const s = status.toLowerCase();
  if (s === "fresh") return { bg: "rgba(16,185,129,0.15)", fg: "#059669", label: "Fresh" };
  if (s === "aging") return { bg: "rgba(245,158,11,0.15)", fg: "#d97706", label: "Aging" };
  return { bg: "rgba(148,163,184,0.2)", fg: "#64748b", label: "Stale" };
}

function scoreTypeTitle(scoreType: string): string {
  const map: Record<string, string> = {
    growth_visibility: "GV — Growth Visibility (0–100)",
    mps: "MPS — Multibagger Potential Score (0–100)",
    nms: "NMS — Narrative Momentum Score (0–100)",
    conviction: "Conviction Score (0–100)",
    capital_allocation: "Capital Allocation (0–100)",
    fundamental_score: "Fundamental Score (0–100)",
    momentum_score: "Momentum Score (0–100)",
  };
  return map[scoreType] ?? scoreType.replace(/_/g, " ");
}

function scoreTypePurpose(scoreType: string): string | null {
  const map: Record<string, string> = {
    growth_visibility:
      "Estimates how predictable future revenue & profit growth are — built to separate durable compounders from one-off spikes.",
    mps:
      "Scores long-term 5–10× multibagger traits (growth, ROCE, runway & quality) — built to spot small/mid-cap compounders early.",
    nms:
      "Tracks how far along the market recognition cycle a stock is — built to catch stories forming early (60–75) before euphoria.",
    conviction:
      "Combines fundamentals, growth visibility, thesis health & momentum — built to rank where your next rupee belongs.",
    capital_allocation:
      "Evaluates reinvestment efficiency (ROCE, FCF & debt discipline) — built to verify management compounds capital well.",
    fundamental_score:
      "Price-free business health composite (Quality, Governance, Growth, Valuation & Delivery) — built to filter out weak businesses.",
    momentum_score:
      "Blended price strength, relative volume & trend alignment — built to time entries with institutional buying.",
  };
  return map[scoreType] ?? null;
}

function PillarBars({ data, T }: { data: ScoreExplainPayload; T: GlassPopoverTheme }) {
  if (!data.pillars.length) {
    return (
      <div style={{ fontSize: 11, color: T.muted, padding: "4px 0" }}>
        No pillar breakdown available
        {data.data_gaps?.length ? ` (${data.data_gaps[0]})` : ""}.
      </div>
    );
  }
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      {data.pillars.map((p) => {
        const max = p.max || 100;
        const pct = p.score != null ? Math.max(0, Math.min(100, (p.score / max) * 100)) : 0;
        return (
          <div key={p.key ?? p.name}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                fontSize: 11,
                marginBottom: 2,
              }}
            >
              <span style={{ color: T.body }}>{p.name}</span>
              <span style={{ color: T.heading, fontVariantNumeric: "tabular-nums" }}>
                {p.score != null ? `${p.score}` : "—"}/{max}
              </span>
            </div>
            <div
              style={{
                height: 4,
                borderRadius: 2,
                background: T.divider,
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  width: `${pct}%`,
                  height: "100%",
                  borderRadius: 2,
                  background: "var(--brand, #2563eb)",
                  opacity: 0.85,
                }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}

function WhatChanged({ data, T }: { data: ScoreExplainPayload; T: GlassPopoverTheme }) {
  const wc = data.what_changed;
  if (!wc) {
    return (
      <div style={{ fontSize: 11, color: T.muted }}>No prior snapshot to compare.</div>
    );
  }
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      {wc.items.length === 0 ? (
        <div style={{ fontSize: 11, color: T.muted }}>No material pillar moves.</div>
      ) : (
        wc.items.map((it) => {
          const pos = it.delta >= 0;
          return (
            <div
              key={it.label}
              style={{
                display: "flex",
                justifyContent: "space-between",
                fontSize: 11,
                color: T.body,
              }}
            >
              <span>{it.label}</span>
              <span
                style={{
                  color: pos ? "#059669" : "#dc2626",
                  fontVariantNumeric: "tabular-nums",
                  fontWeight: 600,
                }}
              >
                {pos ? "+" : ""}
                {it.delta}
              </span>
            </div>
          );
        })
      )}
      <div
        style={{
          marginTop: 4,
          paddingTop: 6,
          borderTop: `1px solid ${T.divider}`,
          display: "flex",
          justifyContent: "space-between",
          fontSize: 11,
          fontWeight: 600,
          color: T.heading,
        }}
      >
        <span>Net</span>
        <span
          style={{
            color: wc.net >= 0 ? "#059669" : "#dc2626",
            fontVariantNumeric: "tabular-nums",
          }}
        >
          {wc.net >= 0 ? "+" : ""}
          {wc.net}
        </span>
      </div>
      {wc.since_date ? (
        <div style={{ fontSize: 10, color: T.muted }}>
          vs {wc.since_date}
          {wc.prior_score != null ? ` (was ${wc.prior_score})` : ""}
        </div>
      ) : null}
    </div>
  );
}

function Body({
  data,
  loading,
  error,
  T,
  scoreType,
}: {
  data: ScoreExplainPayload | undefined;
  loading: boolean;
  error: boolean;
  T: GlassPopoverTheme;
  scoreType: string;
}) {
  const purpose = scoreTypePurpose(scoreType);

  if (loading) {
    return (
      <div style={{ padding: "12px 14px 14px", fontSize: 12, color: T.muted }}>
        <div style={{ fontSize: 12, fontWeight: 600, color: T.heading, marginBottom: 4 }}>
          {scoreTypeTitle(scoreType)}
        </div>
        {purpose ? (
          <div style={{ fontSize: 11, color: T.body, lineHeight: 1.45, marginBottom: 8 }}>
            {purpose}
          </div>
        ) : null}
        <div style={{ fontSize: 11, color: T.muted }}>Loading score breakdown…</div>
      </div>
    );
  }
  if (error || !data) {
    return (
      <div style={{ padding: "12px 14px 14px", fontSize: 12, color: T.muted }}>
        <div style={{ fontSize: 12, fontWeight: 600, color: T.heading, marginBottom: 4 }}>
          {scoreTypeTitle(scoreType)}
        </div>
        {purpose ? (
          <div style={{ fontSize: 11, color: T.body, lineHeight: 1.45, marginBottom: 6 }}>
            {purpose}
          </div>
        ) : null}
        <div style={{ fontSize: 11, color: T.muted }}>
          Live pillar breakdown unavailable for this symbol yet.
        </div>
      </div>
    );
  }

  const conf = confChip(data.confidence?.level ?? "Low", T);
  const fr = freshChip(data.freshness?.status ?? "stale");

  return (
    <div style={{ padding: "12px 14px 14px", pointerEvents: "auto" }}>
      <div
        style={{
          display: "flex",
          alignItems: "baseline",
          justifyContent: "space-between",
          gap: 8,
          marginBottom: purpose ? 4 : 8,
        }}
      >
        <div style={{ fontSize: 12, fontWeight: 600, color: T.heading }}>
          {scoreTypeTitle(scoreType)}
        </div>
        <div
          style={{
            fontSize: 18,
            fontWeight: 700,
            color: T.heading,
            fontVariantNumeric: "tabular-nums",
          }}
        >
          {data.score != null ? Math.round(data.score) : "—"}
        </div>
      </div>

      {purpose ? (
        <p style={{ fontSize: 11, color: T.body, lineHeight: 1.45, margin: "0 0 8px" }}>
          {purpose}
        </p>
      ) : null}

      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 10 }}>
        <span
          style={{
            fontSize: 10,
            fontWeight: 600,
            padding: "2px 7px",
            borderRadius: 999,
            background: conf.bg,
            color: conf.fg,
          }}
        >
          {data.confidence?.level ?? "Low"} confidence
        </span>
        <span
          style={{
            fontSize: 10,
            fontWeight: 600,
            padding: "2px 7px",
            borderRadius: 999,
            background: fr.bg,
            color: fr.fg,
          }}
        >
          {fr.label}
          {data.freshness?.days != null ? ` · ${data.freshness.days}d` : ""}
        </span>
        <span style={{ fontSize: 10, color: T.muted, alignSelf: "center" }}>
          {fmtUpdated(data.data_updated_at)}
        </span>
      </div>

      {data.confidence?.reason ? (
        <div style={{ fontSize: 10, color: T.muted, marginBottom: 10, lineHeight: 1.35 }}>
          {data.confidence.reason}
        </div>
      ) : null}

      <div
        style={{
          fontSize: 10,
          fontWeight: 600,
          letterSpacing: "0.04em",
          textTransform: "uppercase",
          color: T.label,
          marginBottom: 6,
        }}
      >
        Pillars
      </div>
      <PillarBars data={data} T={T} />

      <div
        style={{
          fontSize: 10,
          fontWeight: 600,
          letterSpacing: "0.04em",
          textTransform: "uppercase",
          color: T.label,
          margin: "12px 0 6px",
        }}
      >
        What changed
      </div>
      <WhatChanged data={data} T={T} />
    </div>
  );
}

export function ScoreExplainPopover({ symbol, scoreType, children }: Props) {
  const anchorRef = useRef<HTMLDivElement>(null);
  const closeTimerRef = useRef<number | null>(null);
  const [visible, setVisible] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [dark, setDark] = useState(false);
  const [pos, setPos] = useState<{
    placement: "above" | "below";
    top?: number;
    bottom?: number;
    left: number;
    caretLeft: number;
    maxH: number;
  }>({ placement: "above", bottom: 0, left: 0, caretLeft: POP_W / 2, maxH: 400 });

  const open = visible || pinned;
  const T = glassPopoverTheme(dark);
  const sym = symbol.trim().toUpperCase();
  const st = scoreType.trim().toLowerCase();

  const q = useQuery({
    queryKey: ["score-explain", sym, st],
    queryFn: () => fetchScoreExplain(sym, st),
    enabled: open && !!sym && !!st,
    staleTime: 60_000,
    retry: 1,
  });

  function cancelClose() {
    if (closeTimerRef.current != null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }

  function reposition() {
    const el = anchorRef.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const placement = r.top >= vh - r.bottom ? "above" : "below";
    const cx = r.left + r.width / 2;
    const left = Math.max(12, Math.min(cx - POP_W / 2, vw - POP_W - 12));
    const caretLeft = Math.min(Math.max(16, cx - left), POP_W - 16);
    if (placement === "above") {
      const maxH = Math.max(180, Math.min(Math.round(vh * 0.7), r.top - GLASS_POPOVER_GAP - 12));
      setPos({ placement, bottom: vh - r.top + GLASS_POPOVER_GAP, left, caretLeft, maxH });
    } else {
      const maxH = Math.max(180, Math.min(Math.round(vh * 0.7), vh - r.bottom - GLASS_POPOVER_GAP - 12));
      setPos({ placement, top: r.bottom + GLASS_POPOVER_GAP, left, caretLeft, maxH });
    }
  }

  function show() {
    cancelClose();
    setDark(isDarkTheme());
    reposition();
    setVisible(true);
  }

  function hide() {
    if (pinned) return;
    cancelClose();
    closeTimerRef.current = window.setTimeout(() => setVisible(false), 110);
  }

  useEffect(() => () => cancelClose(), []);

  function onClick(e: React.MouseEvent) {
    e.stopPropagation();
    setDark(isDarkTheme());
    reposition();
    setPinned((p) => !p);
    setVisible(true);
  }

  useEffect(() => {
    if (!open) return;
    const dismiss = () => {
      setVisible(false);
      setPinned(false);
    };
    const onDoc = (e: globalThis.MouseEvent) => {
      if (anchorRef.current?.contains(e.target as Node)) return;
      dismiss();
    };
    window.addEventListener("scroll", dismiss, { passive: true, capture: true });
    window.addEventListener("resize", dismiss, { passive: true });
    document.addEventListener("mousedown", onDoc);
    return () => {
      window.removeEventListener("scroll", dismiss, { capture: true });
      window.removeEventListener("resize", dismiss);
      document.removeEventListener("mousedown", onDoc);
    };
  }, [open]);

  const ty = open
    ? "translateY(0px)"
    : pos.placement === "above"
      ? "translateY(6px)"
      : "translateY(-6px)";

  const popover = open
    ? createPortal(
        <div
          role="tooltip"
          onMouseEnter={cancelClose}
          onMouseLeave={hide}
          style={{
            position: "fixed",
            top: pos.top,
            bottom: pos.bottom,
            left: pos.left,
            width: POP_W,
            zIndex: 9999,
            pointerEvents: "auto",
          }}
        >
          <div
            className="glass-popover overflow-hidden"
            style={{ borderRadius: 18, ...T.card }}
          >
            <div style={{ maxHeight: pos.maxH, overflowY: "auto", overflowX: "hidden" }}>
              <Body
                data={q.data}
                loading={q.isLoading || q.isFetching}
                error={q.isError}
                T={T}
                scoreType={st}
              />
            </div>
          </div>
          <div
            aria-hidden
            style={{
              position: "absolute",
              left: pos.caretLeft,
              transform: "translateX(-50%) rotate(45deg)",
              width: 12,
              height: 12,
              background: T.caretBg,
              backdropFilter: "var(--glass-pop-filter)",
              WebkitBackdropFilter: "var(--glass-pop-filter)",
              ...(pos.placement === "above"
                ? {
                    bottom: -6,
                    borderBottomRightRadius: 3,
                    borderBottom: `1px solid ${T.caretBorder}`,
                    borderRight: `1px solid ${T.caretBorder}`,
                    boxShadow: "0.5px 0.5px 0 var(--glass-pop-caret-ring)",
                  }
                : {
                    top: -6,
                    borderTopLeftRadius: 3,
                    borderTop: `1px solid ${T.caretBorder}`,
                    borderLeft: `1px solid ${T.caretBorder}`,
                    boxShadow: "-0.5px -0.5px 0 var(--glass-pop-caret-ring)",
                  }),
            }}
          />
        </div>,
        document.body
      )
    : null;

  return (
    <>
      <div
        ref={anchorRef}
        className="inline-flex cursor-help"
        onMouseEnter={show}
        onMouseLeave={hide}
        onClick={onClick}
      >
        {children}
      </div>
      {popover}
    </>
  );
}

export default ScoreExplainPopover;
