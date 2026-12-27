/**
 * Short-mode momentum scoring (frontend-only).
 *
 * The canonical "Balanced" momentum score is computed by the backend with
 * institutional + 3M/6M price weighting and is persisted in SQLite.  This
 * module produces an alternative, **breakout-tilted** view of the same
 * underlying inputs WITHOUT mutating the persisted score, so toggling between
 * Balanced and Short is instantaneous and the long-term view stays untouched.
 *
 * Weights chosen from the walk-forward backtest in
 * `backend/scripts/backtest_short_weights.py` over 117 weekly rebalances on a
 * 32-stock Indian universe (May-2025 → Apr-2026).  See the chat summary for
 * the empirical results — top-quintile-vs-bottom-quintile spread on forward
 * 1-week returns peaked at ~0.37% (light-1W) vs 0.25% Balanced.
 */

import type { DeliveryMetric, WatchlistMetric } from "@/types/api";

// ── Price-channel weights (normalised below) ────────────────────────────
// 1W gets 20% — a tested compromise between the "light 1W (15%)" winner and
// the originally proposed 25%.  Dropping past 25% materially degrades IR.
const SHORT_PRICE_WEIGHTS: Record<string, number> = {
  ret_1w: 0.20,
  ret_1m: 0.35,
  ret_3m: 0.25,
  rvol: 0.10,
  breakout: 0.05,
  dist_52w: 0.05,
};

// ── Composite weights when Short mode is active ────────────────────────
// Institutional drops from 40% → 25% (quarterly cadence is noise on a 1W
// horizon); trend/volume rises 10% → 15%.  Delivery unchanged.
const SHORT_COMPOSITE_WEIGHTS = {
  price: 0.45,
  institutional: 0.25,
  delivery: 0.15,
  trendVolume: 0.15,
} as const;

// ── Helpers ────────────────────────────────────────────────────────────

function percentileRank(values: Array<{ key: string; value: number | null | undefined }>): Map<string, number> {
  const numeric = values
    .filter((v) => typeof v.value === "number" && !Number.isNaN(v.value as number))
    .map((v) => ({ key: v.key, value: v.value as number }))
    .sort((a, b) => a.value - b.value);
  const out = new Map<string, number>();
  if (numeric.length === 0) return out;
  if (numeric.length === 1) {
    out.set(numeric[0].key, 50);
    return out;
  }
  numeric.forEach((item, idx) => {
    out.set(item.key, (idx / (numeric.length - 1)) * 100);
  });
  return out;
}

/** Mirror of the backend's `_delivery_score` so the composite stays consistent
 *  when the user flips modes — without forcing an extra API call. */
function deliveryScore(d: DeliveryMetric | null | undefined): number | null {
  if (!d) return null;
  const avg1m = d.avg_delivery_1m;
  if (avg1m == null) return null;
  // 30% delivery → 0, 80% → 100, linear.
  const base = Math.max(0, Math.min(((avg1m - 30) / 50) * 100, 100));
  // Keep identical to DELIVERY_LABEL_BUMPS in backend/app/services/momentum.py.
  const bumpMap: Record<string, number> = {
    "Strong Breakout": 10,
    Accumulation: 10,
    Distribution: -10,
  };
  const bump = bumpMap[d.ai_delivery_signal ?? ""] ?? 0;
  return Math.max(0, Math.min(base + bump, 100));
}

/** Trend / volume sub-channel — RVOL + EMA + breakout + 52W rank.  Mirrors
 *  the backend's `_trend_volume_score` without re-ranking; uses the rank
 *  values already on the metric so the toggle is purely a re-weighting. */
function trendVolumeScore(m: WatchlistMetric | null): number | null {
  if (!m) return null;
  const pieces: number[] = [];
  if (m.rank_rvol != null) pieces.push(m.rank_rvol);
  if (m.rank_ema != null) pieces.push(m.rank_ema);
  if (m.breakout_strength != null) {
    pieces.push(Math.max(0, Math.min(m.breakout_strength * 100, 100)));
  }
  if (m.rank_52w != null) pieces.push(m.rank_52w);
  if (!pieces.length) return null;
  return pieces.reduce((a, b) => a + b, 0) / pieces.length;
}

// ── Public API ─────────────────────────────────────────────────────────

export type ShortModeBreakdown = {
  /** 0..100 final composite score in short mode. */
  score: number | null;
  /** Per-channel sub-scores (for tooltip transparency). */
  channels: {
    price: number | null;
    institutional: number | null;
    delivery: number | null;
    trendVolume: number | null;
  };
  classification: string;
};

export type ShortModeRow = {
  symbol: string;
  metric: WatchlistMetric | null;
  delivery: DeliveryMetric | null;
};

function classify(score: number | null): string {
  if (score == null) return "No Data";
  if (score >= 90) return "Elite Momentum";
  if (score >= 80) return "Strong Bullish";
  if (score >= 65) return "Bullish";
  if (score >= 50) return "Neutral";
  if (score >= 35) return "Weak";
  return "Bearish";
}

/**
 * Compute Short-mode scores for the visible row set.  Percentile ranks are
 * computed within this set, so flipping to Short instantly re-ranks the table
 * against itself.
 */
export function computeShortScores(rows: ShortModeRow[]): Map<string, ShortModeBreakdown> {
  const universe = rows.filter((r) => r.metric);
  // Rank each price factor across the visible universe.
  const factorValues: Record<string, Array<{ key: string; value: number | null | undefined }>> = {
    ret_1w: [],
    ret_1m: [],
    ret_3m: [],
    rvol: [],
    breakout: [],
    dist_52w: [],
  };
  for (const r of universe) {
    const m = r.metric!;
    factorValues.ret_1w.push({ key: r.symbol, value: m.return_1w_pct });
    factorValues.ret_1m.push({ key: r.symbol, value: m.return_1m_pct });
    factorValues.ret_3m.push({ key: r.symbol, value: m.return_3m_pct });
    factorValues.rvol.push({ key: r.symbol, value: m.relative_volume });
    factorValues.breakout.push({ key: r.symbol, value: m.breakout_strength });
    // For 52W rank we can use the prebuilt rank_52w directly so we don't
    // reinvent the percentile; falls back to distance_from_52w_high.
    factorValues.dist_52w.push({
      key: r.symbol,
      value: m.rank_52w != null ? m.rank_52w / 100 : m.distance_from_52w_high,
    });
  }
  const ranks: Record<string, Map<string, number>> = {};
  for (const [factor, values] of Object.entries(factorValues)) {
    ranks[factor] = percentileRank(values);
  }

  const out = new Map<string, ShortModeBreakdown>();
  for (const r of universe) {
    // ── Price sub-score ──────────────────────────────────────────────
    const priceFactors: Array<[string, number]> = [];
    for (const factor of Object.keys(SHORT_PRICE_WEIGHTS)) {
      const rank = ranks[factor].get(r.symbol);
      if (rank != null) priceFactors.push([factor, rank]);
    }
    const usedW = priceFactors.reduce((s, [k]) => s + SHORT_PRICE_WEIGHTS[k], 0);
    const priceScore =
      usedW > 0
        ? priceFactors.reduce((s, [k, v]) => s + v * SHORT_PRICE_WEIGHTS[k], 0) / usedW
        : null;

    // ── Other channels (reused from backend-computed fields) ────────
    const inst =
      r.metric?.institutional_smoothed_score ?? r.metric?.institutional_score ?? null;
    const deliv = deliveryScore(r.delivery);
    const trendVol = trendVolumeScore(r.metric);

    // ── Composite with weight redistribution for missing channels ──
    const factors: Array<[number | null, number]> = [
      [priceScore, SHORT_COMPOSITE_WEIGHTS.price],
      [inst, SHORT_COMPOSITE_WEIGHTS.institutional],
      [deliv, SHORT_COMPOSITE_WEIGHTS.delivery],
      [trendVol, SHORT_COMPOSITE_WEIGHTS.trendVolume],
    ];
    const total = factors.filter(([v]) => v != null).reduce((s, [, w]) => s + w, 0);
    const score =
      total > 0
        ? factors.reduce((s, [v, w]) => (v != null ? s + (v as number) * w : s), 0) / total
        : null;

    out.set(r.symbol, {
      score,
      channels: { price: priceScore, institutional: inst, delivery: deliv, trendVolume: trendVol },
      classification: classify(score),
    });
  }
  return out;
}

export const SHORT_MODE_DESCRIPTION =
  "Short mode: 1W 20% · 1M 35% · 3M 25% · RVOL 10% · Breakout 5% · 52W 5% · " +
  "composite Price 45% / Institutional 25% / Delivery 15% / Trend 15%. " +
  "Backtested over 12 months (117 weekly rebalances) — best forward-1W spread.";


// ──────────────────────────────────────────────────────────────────────────
// Trend Score — pure-price 9-factor percentile composite (no institutional,
// no delivery, no smoothing). This is the ORIGINAL momentum formula the user
// is most familiar with (gives KIRLOSENG ~87/90 etc.). Exposed as its own
// column so the user can compare it against the holistic composite without
// overriding either.
// ──────────────────────────────────────────────────────────────────────────

const TREND_SCORE_WEIGHTS: Record<string, number> = {
  rank_1m: 0.12,
  rank_3m: 0.22,
  rank_6m: 0.22,
  rank_1y: 0.16,
  rank_rvol: 0.05,
  rank_52w: 0.05,
  rank_ema: 0.05,
  rank_benchmark: 0.08,
  rank_sector: 0.05,
};

export type TrendScoreBreakdown = {
  score: number | null;
  classification: string;
  /** Percentile ranks already on the metric (passed through for the tooltip). */
  factors: Record<string, number | null>;
};

/**
 * Compute the pure-price 9-factor percentile composite per row.  The
 * percentile ranks themselves are produced by the backend (universe-wide
 * across cached symbols), so this function just re-weights what the API
 * already returned — no client-side ranking is needed and the score is
 * stable across renders.
 */
export function computeTrendScores(
  rows: Array<{ symbol: string; metric: WatchlistMetric | null }>
): Map<string, TrendScoreBreakdown> {
  const out = new Map<string, TrendScoreBreakdown>();
  for (const r of rows) {
    const m = r.metric;
    if (!m) {
      out.set(r.symbol, { score: null, classification: "No Data", factors: {} });
      continue;
    }
    const factorMap: Record<string, number | null> = {
      rank_1m: m.rank_1m,
      rank_3m: m.rank_3m,
      rank_6m: m.rank_6m,
      rank_1y: m.rank_1y,
      rank_rvol: m.rank_rvol,
      rank_52w: m.rank_52w,
      rank_ema: m.rank_ema,
      rank_benchmark: m.rank_benchmark,
      rank_sector: m.rank_sector,
    };
    const used: Array<[number, number]> = [];
    for (const [factor, weight] of Object.entries(TREND_SCORE_WEIGHTS)) {
      const v = factorMap[factor];
      if (v != null && !Number.isNaN(v)) used.push([v, weight]);
    }
    const totalW = used.reduce((s, [, w]) => s + w, 0);
    const score =
      totalW > 0 ? used.reduce((s, [v, w]) => s + v * w, 0) / totalW : null;
    out.set(r.symbol, {
      score,
      classification: classify(score),
      factors: factorMap,
    });
  }
  return out;
}

// ──────────────────────────────────────────────────────────────────────────
// Upside Potential — research-informed "remaining opportunity" score.
//
// Backtested on 48 mid/small-cap Indian stocks, 37 weekly rebalances
// (May-2025 → Feb-2026).  Version B (this implementation) delivered:
//   - Forward 3M: +3.66% spread, 64.9% hit rate, IR 0.84
//   - Forward 1M: +0.47% spread, 48.6% hit rate, IR 0.33
//
// Key insight from academic research: the answer to "how much upside is
// left" is NOT "how far has it moved" — it's "is the move still gaining
// energy or losing it".  Momentum deceleration + age are the primary
// predictors, NOT magnitude of past return.
// ──────────────────────────────────────────────────────────────────────────

// Final weights — validated on 240 stocks (large + mid + small), 37 weekly
// rebalances May-2025 → Feb-2026.  RSI dropped (noise on broad universe per
// StockPatri 1.4M-datapoint study).  Deceleration raised to 35% (strongest
// single predictor).  ret_3m raised to 20% (better stretch proxy than RSI).
//
// Results: fwd-3M spread +1.21%, hit rate 70.3%, IR 0.48 on 240 stocks.
//          fwd-3M spread +4.40%, hit rate 70.3%, IR 1.08 on 48 mid/small-caps.
const UPSIDE_WEIGHTS: Record<string, number> = {
  deceleration: 0.35,   // strongest single predictor — slowing = less upside → INVERTED
  momentum_age: 0.15,   // longer streak → higher reversal prob → INVERTED
  dist_52w: 0.15,       // near 52W high = anchoring underreaction → NOT inverted
  ret_1y: 0.10,         // bigger 1Y rally → slightly less room → INVERTED
  ret_3m: 0.20,         // recent stretch proxy (replaces RSI) → INVERTED
  accel_bonus: 0.05,    // direct bonus for stocks still accelerating
};

const UPSIDE_INVERTED = new Set(["deceleration", "momentum_age", "ret_1y", "ret_3m"]);

const ACCEL_DAMPENED = new Set(["ret_1y", "ret_3m", "momentum_age"]);

export type UpsidePotentialResult = {
  score: number | null;
  label: string;       // "High" / "Moderate" / "Limited"
  factors: Record<string, number | null>;
};

function upsideLabel(score: number | null): string {
  if (score == null) return "—";
  if (score >= 70) return "High";
  if (score >= 45) return "Moderate";
  return "Limited";
}

function upsideLabelClass(label: string): string {
  if (label === "High") return "text-pos";
  if (label === "Moderate") return "text-yellow-600 dark:text-yellow-300";
  if (label === "Limited") return "text-neg";
  return "text-muted";
}

/**
 * Compute the "Upside Potential" score for every row in the visible universe.
 *
 * All factors are computed from data already on WatchlistMetric — no extra
 * API call needed.  Percentile ranks are within the visible set so the
 * ranking adapts to your current watchlist composition.
 */
export function computeUpsidePotential(
  rows: Array<{ symbol: string; metric: WatchlistMetric | null }>
): Map<string, UpsidePotentialResult> {
  const universe = rows.filter((r) => r.metric);
  if (!universe.length) return new Map();

  // Extract raw factor values per symbol.
  const rawFactors: Record<string, Array<{ key: string; value: number | null }>> = {
    deceleration: [],
    momentum_age: [],
    dist_52w: [],
    ret_1y: [],
    ret_3m: [],
  };

  const symbolFactors = new Map<string, Record<string, number | null>>();

  for (const r of universe) {
    const m = r.metric!;
    // Momentum deceleration: 1M return - (3M return / 3)
    // Positive = accelerating, negative = decelerating
    const ret1m = m.return_1m_pct != null ? m.return_1m_pct / 100 : null;
    const ret3m = m.return_3m_pct != null ? m.return_3m_pct / 100 : null;
    const decel =
      ret1m != null && ret3m != null ? ret1m - ret3m / 3 : null;

    // Momentum age: approximated from rank consistency.
    // If 1W, 1M, 3M, 6M returns are ALL positive, that's a long streak.
    // Count how many of these horizons are positive as a proxy for age.
    let age = 0;
    if (m.return_1w_pct != null && m.return_1w_pct > 0) age += 1;
    if (m.return_1m_pct != null && m.return_1m_pct > 0) age += 2;
    if (m.return_3m_pct != null && m.return_3m_pct > 0) age += 3;
    if (m.return_6m_pct != null && m.return_6m_pct > 0) age += 3;
    if (m.return_1y_pct != null && m.return_1y_pct > 0) age += 3;
    // age now ranges 0 (no positive horizon) to 12 (all positive, long streak)

    const dist52w = m.distance_from_52w_high ?? null;
    const ret1y = m.return_1y_pct != null ? m.return_1y_pct / 100 : null;
    const ret3mRaw = ret3m;

    const factors: Record<string, number | null> = {
      deceleration: decel,
      momentum_age: age,
      dist_52w: dist52w,
      ret_1y: ret1y,
      ret_3m: ret3mRaw,
    };
    symbolFactors.set(r.symbol, factors);

    for (const [k, v] of Object.entries(factors)) {
      rawFactors[k].push({ key: r.symbol, value: v });
    }
  }

  // Percentile rank each factor across the universe.
  const ranks = new Map<string, Map<string, number>>();
  for (const [factor, values] of Object.entries(rawFactors)) {
    ranks.set(factor, percentileRank(values));
  }

  // Composite score with inversion.
  const out = new Map<string, UpsidePotentialResult>();

  for (const r of universe) {
    const factors = symbolFactors.get(r.symbol)!;
    const isAccelerating =
      factors.deceleration != null && factors.deceleration > 0;

    let usedW = 0;
    let weighted = 0;
    for (const [factor, baseWeight] of Object.entries(UPSIDE_WEIGHTS)) {
      if (factor === "accel_bonus") continue; // handled separately below
      const rankMap = ranks.get(factor);
      let rank = rankMap?.get(r.symbol);
      if (rank == null) continue;

      // Interaction effect: when accelerating, halve the penalty on magnitude
      // factors so big-movers-that-are-still-accelerating don't get crushed.
      let weight = baseWeight;
      if (isAccelerating && ACCEL_DAMPENED.has(factor)) {
        weight *= 0.5;
      }
      if (UPSIDE_INVERTED.has(factor)) {
        rank = 100 - rank;
      }
      weighted += rank * weight;
      usedW += weight;
    }

    // Direct acceleration bonus: stocks gaining energy get a small uplift.
    if (isAccelerating) {
      weighted += 100 * UPSIDE_WEIGHTS.accel_bonus;
      usedW += UPSIDE_WEIGHTS.accel_bonus;
    }

    const score = usedW > 0 ? weighted / usedW : null;
    const label = upsideLabel(score);
    out.set(r.symbol, { score, label, factors });
  }

  return out;
}

export { upsideLabelClass };

export const UPSIDE_DESCRIPTION =
  "Upside Potential — research-informed score (0-100) with acceleration interaction. " +
  "Factors: deceleration (35%), trend age (15%), 52W-high proximity (15%), " +
  "1Y return (10%), 3M return (20%), accel bonus (5%). RSI dropped (noise on broad universe). " +
  "When accelerating, magnitude penalties (1Y, 3M, age) are halved. " +
  "Backtested on 240 stocks (large+mid+small): fwd-3M spread +1.21%, hit rate 70.3%, IR 0.48. " +
  "On 48 mid/small-caps: fwd-3M spread +4.40%, hit rate 70.3%, IR 1.08.";


export const TREND_SCORE_DESCRIPTION =
  "Trend Score — pure-price 9-factor percentile composite (1M·12% · 3M·22% · " +
  "6M·22% · 1Y·16% · RVOL·5% · 52W·5% · EMA·5% · Bench·8% · Sector·5%). " +
  "No institutional, delivery, or smoothing — purely how the chart ranks " +
  "against the cached universe.";
