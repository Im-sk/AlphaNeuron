/**
 * Ranking scores for the Breakout and Recovery Rally scanners (0–100, higher = better setup).
 *
 * Mirror of backend/app/services/scanner_rank.py — the Telegram scanner digest uses the
 * Python copy, these tabs use this one. Change both together (formulas documented there).
 *
 * Breakout (pivot rules, 2026-12-21): candidate = EMA50 > EMA220, price > EMA50, 1M return >= 0,
 *           -5 % <= price vs pivot <= +8 %, >= 2 high-volume days, no heavy-volume selloff today.
 *           Score: pivot zone 30 · base 15 · today's volume 20 (up days only) · high-volume days 15 ·
 *           1M momentum 10 · not stretched 10.
 * Recovery: sweet spot ~30 % off the low 30 · 3M momentum 25 · high-volume days 20 ·
 *           today's volume 10 · room to the old high 15.
 */

import type { WatchlistMetric } from "@/types/api";

export const EXTENDED_PCT = 15;
export const LT_EXTENDED_PCT = 40;

const clamp = (x: number) => (x < 0 ? 0 : x > 1 ? 1 : x);

export function pctAboveEma50(m: WatchlistMetric): number | null {
  if (m.last_price == null || !m.ema_50_price) return null;
  return (m.last_price / m.ema_50_price - 1) * 100;
}

export function pctAboveEma220(m: WatchlistMetric): number | null {
  if (m.last_price == null || !m.ema_220_price) return null;
  return (m.last_price / m.ema_220_price - 1) * 100;
}

/** "long" (> 40 % above EMA220), "short" (> 15 % above EMA50) or null. */
export function extensionKind(m: WatchlistMetric): "long" | "short" | null {
  const lt = pctAboveEma220(m);
  const st = pctAboveEma50(m);
  if (lt != null && lt > LT_EXTENDED_PCT) return "long";
  if (st != null && st > EXTENDED_PCT) return "short";
  return null;
}

export function isExtended(m: WatchlistMetric): boolean {
  return extensionKind(m) != null;
}

export function isUptrend(m: WatchlistMetric): boolean {
  return m.ema_50_price != null && m.ema_220_price != null && m.ema_50_price > m.ema_220_price;
}

const round1 = (x: number) => Math.round(x * 10) / 10;

export const BREAKOUT_PIVOT_MIN = -5;
export const BREAKOUT_PIVOT_MAX = 8;
export const BREAKOUT_MIN_VOL_DAYS = 2;
export const BASE_MIN_AGE = 15;
export const BASE_MIN_DEPTH = 5;
export const SELLOFF_DAY_PCT = -4;
export const SELLOFF_RELVOL = 2;

export function hasBase(m: WatchlistMetric): boolean {
  const age = m.pivot_age_sessions;
  const depth = m.pivot_base_depth_pct;
  return age != null && depth != null && age >= BASE_MIN_AGE && depth >= BASE_MIN_DEPTH;
}

/** null when the stock is a breakout candidate, else the first failed rule. */
export function breakoutRejectReason(m: WatchlistMetric): string | null {
  const p = m.last_price;
  const e50 = m.ema_50_price;
  const pv = m.pct_vs_pivot;
  const r1 = m.return_1m_pct;
  const vd = m.high_vol_days_30d;
  if (!isUptrend(m)) return "not in uptrend (EMA50 <= EMA220)";
  if (p == null || e50 == null || p <= e50) return "below EMA50";
  if (r1 == null || r1 < 0) return "falling over 1 month";
  if (pv == null || pv < BREAKOUT_PIVOT_MIN || pv > BREAKOUT_PIVOT_MAX) return "not near its pivot";
  if (vd == null || vd < BREAKOUT_MIN_VOL_DAYS) return "no volume support";
  const day = m.day_change_pct;
  const rv = m.relative_volume;
  if (day != null && rv != null && day <= SELLOFF_DAY_PCT && rv >= SELLOFF_RELVOL) {
    return "heavy-volume selloff today";
  }
  return null;
}

export function isBreakoutCandidate(m: WatchlistMetric): boolean {
  return breakoutRejectReason(m) == null;
}

export type BreakoutStage = "Breaking out" | "Above pivot" | "At pivot" | "Near pivot" | "New high (trend)";

export function breakoutStage(m: WatchlistMetric): BreakoutStage | null {
  const pv = m.pct_vs_pivot;
  if (pv == null) return null;
  if (!hasBase(m)) return "New high (trend)";
  const above = m.sessions_above_pivot ?? 0;
  if (pv > 0) return above <= 5 ? "Breaking out" : "Above pivot";
  return pv >= -2 ? "At pivot" : "Near pivot";
}

export const SETUP_STAGES: BreakoutStage[] = ["Breaking out", "At pivot", "Near pivot"];

/** 0 = real base setup (listed first), 1 = trend continuation / already above the pivot. */
export function breakoutTier(m: WatchlistMetric): number {
  const st = breakoutStage(m);
  return st != null && SETUP_STAGES.includes(st) ? 0 : 1;
}

export function breakoutScore(m: WatchlistMetric): number {
  const pv = m.pct_vs_pivot;
  // volume on a down day is selling, not breakout demand
  const rv = (m.day_change_pct ?? 0) < 0 ? 0 : m.relative_volume ?? 0;
  const vd = m.high_vol_days_30d ?? 0;
  const r1 = m.return_1m_pct ?? 0;
  const age = m.pivot_age_sessions ?? 0;
  const ext = pctAboveEma50(m);
  let zone: number;
  if (pv == null) zone = 0;
  else if (pv < -1) zone = clamp((pv + 5) / 4);
  else if (pv > 3) zone = clamp((8 - pv) / 5);
  else zone = 1;
  let s = 30 * zone;
  s += hasBase(m) ? 15 * clamp(age / 40) : 0;
  s += 20 * clamp(rv / 2);
  s += 15 * clamp(vd / 8);
  s += 10 * clamp(r1 / 15);
  s += 10 * clamp(1 - Math.max(0, (ext ?? 20) - 5) / 15);
  return round1(s);
}

// ── Recovery Rally (mirror of scanner_rank.py, reworked 2026-12-21) ───────────
// 15-60 % above the 52W low · not within 5 % of the high · price > EMA50 · price >= EMA20 (-1 %) ·
// 1M return >= 0 · >= 1 high-volume day. (The old 3M >= 10 % rule rejected stocks that bottomed 1-3 months ago.)
export const REC_MIN_OFF_LOW = 15;
export const REC_MAX_OFF_LOW = 60;
export const REC_MAX_DIST = 0.95;
export const REC_MIN_1M = 0;
export const REC_EMA20_TOL = 1;
export const REC_MIN_VOL_DAYS = 1;
/** Still listed, but marked: picks this far under the 52W high have done worse than the rest. */
export const REC_WEAK_DIST = 0.8;

export function recoveryRejectReason(m: WatchlistMetric): string | null {
  const rec = m.return_from_52w_low_pct;
  const d = m.distance_from_52w_high;
  const p = m.last_price;
  const e50 = m.ema_50_price;
  const e20 = m.ema_20_price;
  const r1 = m.return_1m_pct;
  const vd = m.high_vol_days_30d;
  if (rec == null || rec < REC_MIN_OFF_LOW || rec > REC_MAX_OFF_LOW) return "off-low";
  if (d != null && d >= REC_MAX_DIST) return "near-high";
  if (p == null || e50 == null || p <= e50) return "below-ema50";
  if (e20 == null || p < e20 * (1 - REC_EMA20_TOL / 100)) return "below-ema20";
  if (r1 == null || r1 < REC_MIN_1M) return "1m";
  if (vd == null || vd < REC_MIN_VOL_DAYS) return "volume";
  return null;
}

export function isRecoveryCandidate(m: WatchlistMetric): boolean {
  return recoveryRejectReason(m) === null;
}

export function recoveryScore(m: WatchlistMetric): number {
  const rec = m.return_from_52w_low_pct ?? 0;
  const r1 = m.return_1m_pct ?? 0;
  const vd = m.high_vol_days_30d ?? 0;
  const rv = m.relative_volume ?? 0;
  const d = m.distance_from_52w_high;
  const room = d != null ? (1 - d) * 100 : 0;
  let s = 30 * clamp(1 - Math.abs(rec - 30) / 25);
  s += 25 * clamp(r1 / 12);
  s += 20 * clamp(vd / 8);
  s += 10 * clamp(rv / 2);
  s += 15 * clamp(room / 25);
  return round1(s);
}

// ── Uptrend (mirror of scanner_rank.py; "In Trend" until 2026-12-21, At 200-DMA moved to Downtrend) ──
// Trending at/near highs without a real base — not breakout buys; shows the entry zone.
// Candidate: EMA50 > EMA220, price > EMA50, 3M >= 10 %, within 15 % of the 52W high, not a Breakout setup.
// Zone: Extended (> 15 % above EMA50) · Buy zone (3-10 % off high, within 3 % of EMA20 or below) ·
//       Riding highs (< 3 % off high) · Pulling back. Strength: 3M 30 · 6M 20 · vs Nifty 20 · EMA align 15 · near high 15.

export const CONSOL_MAX_RANGE = 10;
export const CONSOL_MIN_6M = 15;
export const CONSOL_MAX_OFF_HIGH = 20;

export const IN_TREND_MIN_3M = 10;
export const IN_TREND_MAX_BELOW_HIGH = 15;
export const BUY_ZONE_MIN_OFF_HIGH = 3;
export const BUY_ZONE_MAX_OFF_HIGH = 10;
export const BUY_ZONE_EMA20_BAND = 3;
export type TrendZone =
  | "Buy zone"
  | "Consolidating"
  | "Riding highs"
  | "Pulling back"
  | "Extended";
export const ZONE_ORDER: TrendZone[] = [
  "Buy zone",
  "Consolidating",
  "Riding highs",
  "Pulling back",
  "Extended",
];

export function pctBelowHigh(m: WatchlistMetric): number | null {
  const d = m.distance_from_52w_high;
  return d == null ? null : Math.max(0, (1 - d) * 100);
}

/** Tight sideways range after a run (a base forming) — patient buying zone. */
export function isConsolidating(m: WatchlistMetric): boolean {
  const rng = m.range_25d_pct;
  const r6 = m.return_6m_pct;
  const below = pctBelowHigh(m);
  const lt = pctAboveEma220(m);
  return (
    rng != null && rng <= CONSOL_MAX_RANGE && r6 != null && r6 >= CONSOL_MIN_6M &&
    below != null && below <= CONSOL_MAX_OFF_HIGH && lt != null && lt > 0
  );
}

export function isInTrend(m: WatchlistMetric): boolean {
  if (isBreakoutCandidate(m) && breakoutTier(m) === 0) return false;
  const p = m.last_price;
  const e50 = m.ema_50_price;
  const r3 = m.return_3m_pct;
  const below = pctBelowHigh(m);
  if (!isUptrend(m) || p == null || e50 == null || p <= e50) return false;
  return !(r3 == null || r3 < IN_TREND_MIN_3M || below == null || below > IN_TREND_MAX_BELOW_HIGH);
}

export function trendZone(m: WatchlistMetric): TrendZone | null {
  if (isExtended(m)) return "Extended";
  const below = pctBelowHigh(m);
  const p = m.last_price;
  const e20 = m.ema_20_price;
  if (below == null) return null;
  if (
    below >= BUY_ZONE_MIN_OFF_HIGH &&
    below <= BUY_ZONE_MAX_OFF_HIGH &&
    p != null &&
    e20 &&
    p <= e20 * (1 + BUY_ZONE_EMA20_BAND / 100)
  ) {
    return "Buy zone";
  }
  if (isConsolidating(m)) return "Consolidating";
  if (below < BUY_ZONE_MIN_OFF_HIGH) return "Riding highs";
  return "Pulling back";
}

export type StockBadge = "Extended" | "Buy zone" | "Consolidating" | "Multiple bottoms" | "At 200-DMA";

/** Condition tags shown on the stock name (mirror of scanner_rank.stock_badges). */
export function stockBadges(m: WatchlistMetric): StockBadge[] {
  const out: StockBadge[] = [];
  const kind = extensionKind(m);
  if (kind) out.push("Extended");
  else if (trendZone(m) === "Buy zone" && isInTrend(m)) out.push("Buy zone");
  if (!kind && isConsolidating(m)) out.push("Consolidating");
  if (isDowntrendWatch(m)) {
    for (const z of downtrendSignals(m)) {
      if (z === "Multiple bottoms" || z === "At 200-DMA") out.push(z);
    }
  }
  return out;
}

export function trendStrength(m: WatchlistMetric): number {
  const r3 = m.return_3m_pct ?? 0;
  const r6 = m.return_6m_pct ?? 0;
  const rs = m.benchmark_relative_3m ?? 0;
  const al = m.ema_alignment ?? 0;
  const below = pctBelowHigh(m);
  let s = 30 * clamp(r3 / 40);
  s += 20 * clamp(r6 / 60);
  s += 20 * clamp(rs / 20);
  s += 15 * clamp(al);
  s += 15 * clamp(1 - (below ?? 15) / 15);
  return round1(s);
}

export function trendZoneRank(m: WatchlistMetric): number {
  const z = trendZone(m);
  return z == null ? ZONE_ORDER.length : ZONE_ORDER.indexOf(z);
}

// ── Downtrend watch (mirror of scanner_rank.py, 2026-12-21) ──────────────────
// Good-quality watchlist stocks that are FALLING, flagged when they reach a buying zone.
// Candidate: >= 15 % below the 52W high · falling (price < EMA50 or EMA50 < EMA220) ·
//            fundamental_score >= 50 · not a Recovery Rally candidate.
// Zones: Multiple bottoms (>= 2 unbroken same-level lows, price -2..+5 % from it, touched within 60 sessions,
//        bounce started: last touch >= 2 sessions ago or price above EMA20)
//        · At 200-DMA (±4 % of EMA220, 25-session range <= 12 %, 1M >= -5 %)
//        · Basing (range <= 10 %, 1M >= -3 %) · Still falling (else, or 1M <= -10 %, or Weinstein stage 4).
export const DOWN_MIN_OFF_HIGH = 15;
export const DOWN_MIN_QUALITY = 50;
/** Marked "business still growing": a note, not a tested buy signal. */
export const DOWN_GROWING_SALES = 10;
export const DOWN_GROWING_PROFIT = 15;
export const DOWN_KNIFE_1M = -10;
export const MB_MIN_TOUCHES = 2;
export const MB_BAND_LOW = -2;
export const MB_BAND_HIGH = 5;
export const MB_MAX_AGE = 60;
export const MB_MIN_AGE = 2; // sessions since the last touch, unless already back above EMA20
export const DMA_BAND = 4;
export const DMA_MAX_RANGE = 12;
export const DMA_MIN_1M = -5;
export const BASE_MAX_RANGE = 10;
export const BASE_MIN_1M = -3;
export const DOWN_STAGE4_SLOPE = -1.5;
export const DOWN_STAGE4_BELOW = -4;
export type DowntrendZone = "Multiple bottoms" | "At 200-DMA" | "Basing" | "Still falling";
export const DOWN_ZONE_ORDER: DowntrendZone[] = ["Multiple bottoms", "At 200-DMA", "Basing", "Still falling"];

export function isDowntrendWatch(m: WatchlistMetric): boolean {
  const below = pctBelowHigh(m);
  const p = m.last_price;
  const e50 = m.ema_50_price;
  const q = m.fundamental_score;
  if (below == null || below < DOWN_MIN_OFF_HIGH || p == null || e50 == null) return false;
  if (!(p < e50 || !isUptrend(m))) return false;
  if (q == null || q < DOWN_MIN_QUALITY) return false;
  return !isRecoveryCandidate(m);
}

export function hasMultipleBottoms(m: WatchlistMetric): boolean {
  const n = m.support_touches;
  const pct = m.pct_above_support;
  const age = m.support_last_touch_sessions;
  return (
    n != null && n >= MB_MIN_TOUCHES && pct != null && pct >= MB_BAND_LOW && pct <= MB_BAND_HIGH &&
    age != null && age <= MB_MAX_AGE && (age >= MB_MIN_AGE || isBouncing(m))
  );
}

/** Near the 200-day average (EMA220) and steadying there — not slicing through it. */
export function at200dmaSupport(m: WatchlistMetric): boolean {
  const lt = pctAboveEma220(m);
  const rng = m.range_25d_pct;
  const r1 = m.return_1m_pct;
  return lt != null && Math.abs(lt) <= DMA_BAND && rng != null && rng <= DMA_MAX_RANGE && r1 != null && r1 >= DMA_MIN_1M;
}

export function isBasing(m: WatchlistMetric): boolean {
  const rng = m.range_25d_pct;
  const r1 = m.return_1m_pct;
  return rng != null && rng <= BASE_MAX_RANGE && r1 != null && r1 >= BASE_MIN_1M;
}

/** Weinstein stage 4: price under a clearly falling 200-day average (falling knife). */
export function isStage4(m: WatchlistMetric): boolean {
  const lt = pctAboveEma220(m);
  const slope = m.ema_220_slope_20d_pct;
  return lt != null && slope != null && lt < DOWN_STAGE4_BELOW && slope < DOWN_STAGE4_SLOPE;
}

/** Entry confirmation for a falling stock: back above its 20-day average. */
export function isBouncing(m: WatchlistMetric): boolean {
  const p = m.last_price;
  const e20 = m.ema_20_price;
  return p != null && e20 != null && p > e20;
}

export function downtrendZone(m: WatchlistMetric): DowntrendZone {
  const r1 = m.return_1m_pct;
  if ((r1 != null && r1 <= DOWN_KNIFE_1M) || isStage4(m)) return "Still falling";
  if (hasMultipleBottoms(m)) return "Multiple bottoms";
  if (at200dmaSupport(m)) return "At 200-DMA";
  if (isBasing(m)) return "Basing";
  return "Still falling";
}

/** Every buying-zone signal the stock shows (CGPOWER can be both Multiple bottoms and At 200-DMA). */
export function downtrendSignals(m: WatchlistMetric): DowntrendZone[] {
  if (downtrendZone(m) === "Still falling") return [];
  const checks: [DowntrendZone, (x: WatchlistMetric) => boolean][] = [
    ["Multiple bottoms", hasMultipleBottoms],
    ["At 200-DMA", at200dmaSupport],
    ["Basing", isBasing],
  ];
  return checks.filter(([, fn]) => fn(m)).map(([name]) => name);
}

export function isStillGrowing(m: WatchlistMetric): boolean {
  return (m.sales_growth ?? -Infinity) >= DOWN_GROWING_SALES && (m.profit_growth ?? -Infinity) >= DOWN_GROWING_PROFIT;
}

export function downtrendZoneRank(m: WatchlistMetric): number {
  return DOWN_ZONE_ORDER.indexOf(downtrendZone(m));
}
