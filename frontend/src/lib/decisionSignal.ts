import type { WatchlistMetric } from "@/types/api";

/** Mild legacy (1M>20 & RSI>70) only when within this fraction of 52W high. */
export const OVEREXTENDED_NEAR_FOR_MILD_LEGACY = 0.85;
/** Below this drawdown from 52W high (%) = deep recovery — suppress *mild* legacy only. */
export const OVEREXTENDED_RECOVERY_DRAWDOWN_PCT = 17;
/** “Big run from lows” while pinning the highs — euphoria (%, from 52W low close). */
export const OVEREXTENDED_RALLY_FROM_LOW_PCT = 85;
export const OVEREXTENDED_PARABOLIC_DIST = 0.97;

/** 52W breakout / continuation (user thesis): at the high, not a 1–2d spike, with structure. */
export const BREAKOUT_AT_HIGH_RATIO = 0.997;
export const BREAKOUT_MIN_STREAK = 4;
export const BREAKOUT_PULLBACK_MIN_PCT = 8;
export const BREAKOUT_PULLBACK_MAX_PCT = 48;
export const BREAKOUT_RECOVERY_MAX_DD_MIN_PCT = 20;

/** Strict cross above prior completed 252d ceiling (float noise). */
const NEW_52W_EPS = 1e-6;

/** Within this fraction of the trailing 52-week high close → “Near 52-week high”. */
export const NEAR_52W_HIGH_RATIO = 0.97;

export type OverextendedResult =
  | { kind: "none" }
  | { kind: "over"; severity: "elevated" | "extreme"; reason: string };

export type BreakoutDecision =
  | { kind: "none" }
  | { kind: "buy"; label: string; tone: string; reason: string };

/**
 * Strict cross above the prior 252 completed closes (used inside
 * `evaluateNear52WeekHigh`). Exported for backtests / docs.
 */
export function evaluateNew52WeekHighCross(
  m: WatchlistMetric | null,
  momentum: string | null | undefined
): BreakoutDecision {
  if (!m) return { kind: "none" };
  if (momentum === "Bearish" || momentum === "Weak") {
    return { kind: "none" };
  }
  const last = m.last_price;
  const prior = m.prior_52w_high_completed;
  if (last == null || prior == null || prior <= 0) {
    return { kind: "none" };
  }
  if (last <= prior + NEW_52W_EPS) {
    return { kind: "none" };
  }
  return {
    kind: "buy",
    label: "New 52-week high",
    tone:
      "bg-emerald-700/18 text-emerald-800 dark:text-emerald-200 border-emerald-600/40",
    reason: `Price is above the prior session's 252-trading-day close ceiling (~₹${prior.toFixed(0)}). First print strictly above that band.`,
  };
}

const NEAR_52W_TONE =
  "bg-emerald-700/18 text-emerald-800 dark:text-emerald-200 border-emerald-600/40";

/**
 * Price **near** the year’s high, or a **fresh** print above the prior 252-session
 * max close. Shown only when `evaluateBreakoutContinuation` does not already fire
 * (panel checks continuation first). Same green family as the structural pill.
 */
export function evaluateNear52WeekHigh(
  m: WatchlistMetric | null,
  momentum: string | null | undefined
): BreakoutDecision {
  if (!m) return { kind: "none" };
  if (momentum === "Bearish" || momentum === "Weak") {
    return { kind: "none" };
  }

  const cross = evaluateNew52WeekHighCross(m, momentum);
  if (cross.kind === "buy") {
    return {
      kind: "buy",
      label: "Near 52-week high",
      tone: NEAR_52W_TONE,
      reason: cross.reason,
    };
  }

  const dist = m.distance_from_52w_high;
  if (dist != null && dist >= NEAR_52W_HIGH_RATIO) {
    return {
      kind: "buy",
      label: "Near 52-week high",
      tone: NEAR_52W_TONE,
      reason: `Price is ~${(dist * 100).toFixed(1)}% of the trailing 52-week high close — trading near the top of the year’s range.`,
    };
  }

  return { kind: "none" };
}

/**
 * Structural 52W continuation — **after** a credible break / reclaim, not a
 * one-day poke. Matches two paths: (1) pullback from a local peak then reclaim,
 * (2) deep base vs trailing 52W highs then reclaim (e.g. post-news rallies).
 */
export function evaluateBreakoutContinuation(
  m: WatchlistMetric | null,
  momentum: string | null | undefined
): BreakoutDecision {
  if (!m) return { kind: "none" };
  if (momentum === "Bearish" || momentum === "Weak") {
    return { kind: "none" };
  }

  const dist = m.distance_from_52w_high;
  const streak = m.sessions_near_52w_high;
  const pull = m.pullback_from_local_peak_60d_pct;
  const dd = m.max_drawdown_vs_trailing_52w_high_126d_pct;

  if (dist == null || dist < BREAKOUT_AT_HIGH_RATIO) {
    return { kind: "none" };
  }
  if (streak == null || streak < BREAKOUT_MIN_STREAK) {
    return { kind: "none" };
  }

  const pathPullback =
    pull != null &&
    pull >= BREAKOUT_PULLBACK_MIN_PCT &&
    pull <= BREAKOUT_PULLBACK_MAX_PCT;
  const pathRecovery =
    dd != null && dd >= BREAKOUT_RECOVERY_MAX_DD_MIN_PCT;

  if (!pathPullback && !pathRecovery) {
    return { kind: "none" };
  }

  const detail =
    pathPullback && pathRecovery
      ? `~${pull.toFixed(0)}% shakeout from a recent local peak and a deeper ${dd.toFixed(0)}% max drawdown vs trailing 52-week highs — structure suggests a reclaim, not a one-off tick.`
      : pathPullback
        ? `~${pull.toFixed(0)}% pullback from a local peak in the last ~60 sessions, now holding at/above the 52-week ceiling for ${streak} sessions.`
        : `Was down ~${dd!.toFixed(0)}% vs trailing 52-week highs over the last ~6 months; now holding the break (${streak} sessions near highs).`;

  return {
    kind: "buy",
    label: "52W Breakout / Continuation",
    tone:
      "bg-emerald-700/18 text-emerald-800 dark:text-emerald-200 border-emerald-600/40",
    reason: `${detail} This is a structural continuation read (not fundamental “what changed”).`,
  };
}

function isBreakoutContinuationBuy(
  m: WatchlistMetric | null,
  momentum: string | null | undefined
): boolean {
  return evaluateBreakoutContinuation(m, momentum).kind === "buy";
}

function suppressesStructuralHeatGuard(
  m: WatchlistMetric | null,
  momentum: string | null | undefined
): boolean {
  return (
    evaluateNear52WeekHigh(m, momentum).kind === "buy" ||
    isBreakoutContinuationBuy(m, momentum)
  );
}

/**
 * Over-Extended: momentum heat vs highs. **Skipped** when
 * “Near 52-week high” or `evaluateBreakoutContinuation` is a buy so pinning
 * highs / recovery is not mis-read as “don’t touch.”
 */
export function evaluateOverextended(
  m: WatchlistMetric | null,
  momentum: string | null | undefined
): OverextendedResult {
  if (suppressesStructuralHeatGuard(m, momentum)) {
    return { kind: "none" };
  }
  if (!m) return { kind: "none" };
  if (momentum === "Bearish" || momentum === "Weak") {
    return { kind: "none" };
  }

  const ret1m = m.return_1m_pct;
  const rsi = m.rsi;
  const dist = m.distance_from_52w_high;
  const lowRally = m.return_from_52w_low_pct;

  const drawdownFromHighPct =
    dist != null && dist > 0 ? (1 - dist) * 100 : null;
  const deepRecovery =
    drawdownFromHighPct != null &&
    drawdownFromHighPct > OVEREXTENDED_RECOVERY_DRAWDOWN_PCT;

  if (ret1m != null && ret1m > 35) {
    return {
      kind: "over",
      severity: "extreme",
      reason: `Rallied ${ret1m.toFixed(1)}% in 1 month. In our sample, very hot 1M prints tended to mean-revert over the following month; consider waiting for a pullback.`,
    };
  }

  if (
    !deepRecovery &&
    ret1m != null &&
    rsi != null &&
    ret1m > 20 &&
    rsi > 70 &&
    dist != null &&
    dist >= OVEREXTENDED_NEAR_FOR_MILD_LEGACY
  ) {
    return {
      kind: "over",
      severity: "elevated",
      reason: `Within ~${drawdownFromHighPct != null ? drawdownFromHighPct.toFixed(0) : "?"}% of the 52-week high with 1M ${ret1m.toFixed(1)}% and RSI ${rsi.toFixed(0)} — stretched vs the year's range.`,
    };
  }

  const euphoricFromLow =
    lowRally != null &&
    lowRally >= OVEREXTENDED_RALLY_FROM_LOW_PCT &&
    dist != null &&
    dist >= 0.9 &&
    ret1m != null &&
    ret1m > 12 &&
    rsi != null &&
    rsi > 65;

  if (euphoricFromLow) {
    return {
      kind: "over",
      severity: "elevated",
      reason: `Large move from 52-week lows (${lowRally!.toFixed(0)}%) with price at ~${(dist! * 100).toFixed(0)}% of the year's high and a hot month — exhaustion risk.`,
    };
  }

  const parabolic =
    dist != null &&
    dist >= OVEREXTENDED_PARABOLIC_DIST &&
    ret1m != null &&
    ret1m > 22;
  if (parabolic) {
    return {
      kind: "over",
      severity: "elevated",
      reason: `Price is pinning the 52-week high (${(dist * 100).toFixed(1)}% of high) with 1M return ${ret1m!.toFixed(1)}% — consider waiting for consolidation.`,
    };
  }

  if (dist == null && lowRally == null && ret1m != null && ret1m > 42) {
    return {
      kind: "over",
      severity: "extreme",
      reason: `1M return ${ret1m.toFixed(1)}% with limited 52-week structure — treat as extended until data confirms.`,
    };
  }

  return { kind: "none" };
}
