/**
 * Small visual pieces shared by the Analyze scanners (Breakout, IPO Trading,
 * Recovery Rally, …). Each scanner keeps its own rules and columns; only the
 * repeated widgets live here.
 */

import { AlertTriangle, ShieldAlert } from "lucide-react";

const TRACK_STYLE = {
  width: 60,
  height: 4,
  borderRadius: 999,
  background: "var(--track-bg)",
  overflow: "hidden",
} as const;

function TrackFill({ fill, color }: { fill: number; color: string }) {
  return (
    <div style={TRACK_STYLE}>
      <div
        style={{
          height: "100%",
          width: `${fill}%`,
          borderRadius: 999,
          background: color,
          transition: "width 0.4s",
        }}
      />
    </div>
  );
}

/** 3M price sparkline (120×36), green if last ≥ first. */
export function Sparkline({ points }: { points: number[] }) {
  if (points.length < 2) return <span className="text-muted text-xs">—</span>;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const W = 120;
  const H = 36;
  const path = points
    .map((p, i) => `${((i / (points.length - 1)) * W).toFixed(1)},${(H - ((p - min) / span) * H).toFixed(1)}`)
    .join(" ");
  const up = points[points.length - 1] >= points[0];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" style={{ width: 120, height: 36 }} aria-label="trend">
      <polyline points={path} fill="none" stroke={up ? "var(--pos)" : "var(--neg)"} strokeWidth="1.5" strokeLinejoin="round" />
    </svg>
  );
}

/** Distance below a high. ``dist`` is a 0–1 ratio (0.92 = 8% below); bar maps 5–15% → 0–100%. */
export function DistBar({ dist }: { dist: number }) {
  const pct = (1 - dist) * 100;
  const fill = Math.max(0, Math.min(((pct - 5) / 10) * 100, 100));
  const barColor = pct <= 7 ? "#22c55e" : pct <= 11 ? "#eab308" : "#f97316";
  const textClass =
    pct <= 7
      ? "text-pos-strong dark:text-pos"
      : pct <= 11
        ? "text-warn-strong dark:text-amber-400"
        : "text-orange-700 dark:text-orange-400";
  const label = pct < 0.05 ? "0.0%" : `-${pct.toFixed(1)}%`;
  return (
    <div className="flex items-center gap-2">
      <TrackFill fill={fill} color={barColor} />
      <span className={`text-xs font-semibold tabular-nums min-w-[38px] ${textClass}`}>
        {label}
      </span>
    </div>
  );
}

/** Risk bands for "% from price down to the stop-loss". */
export function stopRiskMeta(riskPct: number): { color: string; textClass: string; label: string; icon: string } {
  if (riskPct <= 5) return { color: "#22c55e", textClass: "text-pos-strong dark:text-pos", label: "Low", icon: "" };
  if (riskPct <= 10) return { color: "#84cc16", textClass: "text-emerald-700 dark:text-lime-400", label: "Moderate", icon: "" };
  if (riskPct <= 15) return { color: "#eab308", textClass: "text-warn-strong dark:text-amber-400", label: "Elevated", icon: "" };
  if (riskPct <= 20) return { color: "#f97316", textClass: "text-orange-700 dark:text-orange-400", label: "High", icon: "" };
  return { color: "#ef4444", textClass: "text-neg-strong dark:text-neg", label: "Danger", icon: "" };
}

/**
 * Risk from current price to stop. Bar fills over a 0–25% range.
 * ``showLabel``: band name under the % (IPO Trading); otherwise a warning icon beside it (Breakout).
 */
export function StopRiskBar({ cmp, stop, showLabel = false }: { cmp: number; stop: number; showLabel?: boolean }) {
  const riskPct = ((cmp - stop) / cmp) * 100;
  if (riskPct <= 0) return <span className="text-muted text-xs">—</span>;
  const { color, textClass, label } = stopRiskMeta(riskPct);
  const fill = Math.min((riskPct / 25) * 100, 100);
  const riskIcon =
    riskPct > 20 ? (
      <ShieldAlert size={13} aria-hidden className={`shrink-0 ${textClass}`} />
    ) : riskPct > 15 ? (
      <AlertTriangle size={13} aria-hidden className={`shrink-0 ${textClass}`} />
    ) : null;

  const pctText = (
    <span className={`text-xs font-semibold tabular-nums ${textClass}`}>
      -{riskPct.toFixed(1)}%
    </span>
  );
  return (
    <div className="flex items-center gap-2">
      <TrackFill fill={fill} color={color} />
      {showLabel ? (
        <div className="flex flex-col" style={{ minWidth: 64 }}>
          {pctText}
          <span className={`inline-flex items-center gap-1 text-[10px] font-medium ${textClass}`}>
            {label}
            {riskIcon}
          </span>
        </div>
      ) : (
        <div className="flex items-center gap-1" style={{ minWidth: 64 }}>
          {pctText}
          {riskIcon}
        </div>
      )}
    </div>
  );
}
