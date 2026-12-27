"""Ranking scores for the Breakout and Recovery Rally scanners (0-100, higher = better setup).

Mirrored 1:1 in frontend/src/lib/scannerRank.ts so the Analyze tabs and the Telegram digest
rank stocks identically. Change both files together (tests: tests/test_scanner_rank.py).

Why (2026-12-19 review):
- Breakout used to sort only by price / 52W high. That ratio is capped at 1.0, so every stock
  at or above its old high tied (order arbitrary) and volume was ignored (BSE on 4x volume ranked #9).
- Recovery Rally sorted by "% above the low", highest first, i.e. it preferred the most extended names.

Inputs are WatchlistMetric fields (the same data the UI tabs use).

Breakout (2026-12-21 rework — the old filter was "within 15 % of the 52W high", which let
falling stocks like DIXON in and kept BSE out on a volume-day count). Uses the PIVOT = highest
close of the prior year excluding the last 2 weeks (momentum._pivot_features).
Candidate (all required):
  uptrend EMA50 > EMA220, price above EMA50, 1M return >= 0,
  -5 % <= price vs pivot <= +8 %, >= 2 high-volume days in 30,
  no heavy-volume selloff today (day <= -4 % on >= 2x volume = distribution, e.g. NH).
Stage:  real base = pivot >= 15 sessions old and >= 5 % pullback since (a consolidation)
  base & above pivot <= 5 sessions -> "Breaking out";  base & above longer -> "Above pivot"
  base & -2..0 % -> "At pivot";  base & -5..-2 % -> "Near pivot";  no base -> "New high (trend)"
Breakout list = candidates with a real base stage (Breaking out / At pivot / Near pivot);
trend / above-pivot names are listed under In Trend instead. By score.
Breakout score
  pivot zone  30 x  1 inside -1..+3 %, linear to 0 at -5 % and +8 %
  base        15 x min(pivot age / 40, 1)  only with a real base (trend-only names get 0)
  today vol   20 x min(relative volume / 2, 1)  only on an up day (down-day volume is selling)
  vol days    15 x min(high-volume days in 30 / 8, 1)
  momentum    10 x min(1M return / 15, 1)
  fresh       10 x (1 - max(0, %above EMA50 - 5) / 15)
Recovery score
  sweet spot  30 x (1 - |%off 52W low - 30| / 25)       best around +30 % off the low
  momentum    25 x (3M return - 10) / 30                +10 % = 0, +40 % = full
  vol days    20 x min(high-volume days in 30 / 8, 1)
  today vol   10 x min(relative volume / 2, 1)
  room        15 x min(%below 52W high / 25, 1)         more room to the old high = better
Extended (2026-12-21) = more than 15 % above EMA50 (short-term stretch) OR more than 40 % above EMA220
(long-term stretch: after sharp rallies stocks tend to consolidate for months or revert toward the
200-DMA). Shown as a flag/badge, never filtered out of Breakout.
"""

from __future__ import annotations

from typing import Any, Optional

EXTENDED_PCT = 15.0
LT_EXTENDED_PCT = 40.0


# Version of the scanner rules, stored with each track-record signal (bump when a list's rules change).
SCANNER_VERSION = "scan_v1"


def _f(v: Any) -> Optional[float]:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _clamp(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def pct_above_ema50(m: Any) -> Optional[float]:
    p, e50 = _f(getattr(m, "last_price", None)), _f(getattr(m, "ema_50_price", None))
    if p is None or not e50:
        return None
    return (p / e50 - 1.0) * 100.0


def pct_above_ema220(m: Any) -> Optional[float]:
    p, e = _f(getattr(m, "last_price", None)), _f(getattr(m, "ema_220_price", None))
    if p is None or not e:
        return None
    return (p / e - 1.0) * 100.0


def extension_kind(m: Any) -> Optional[str]:
    """'long' (> 40 % above EMA220), 'short' (> 15 % above EMA50) or None."""
    lt, st = pct_above_ema220(m), pct_above_ema50(m)
    if lt is not None and lt > LT_EXTENDED_PCT:
        return "long"
    if st is not None and st > EXTENDED_PCT:
        return "short"
    return None


def is_extended(m: Any) -> bool:
    return extension_kind(m) is not None


def is_uptrend(m: Any) -> bool:
    e50, e220 = _f(getattr(m, "ema_50_price", None)), _f(getattr(m, "ema_220_price", None))
    return e50 is not None and e220 is not None and e50 > e220


BREAKOUT_PIVOT_MIN = -5.0
BREAKOUT_PIVOT_MAX = 8.0
BREAKOUT_MIN_VOL_DAYS = 2
BASE_MIN_AGE = 15
BASE_MIN_DEPTH = 5.0
SELLOFF_DAY_PCT = -4.0
SELLOFF_RELVOL = 2.0


def has_base(m: Any) -> bool:
    age = _f(getattr(m, "pivot_age_sessions", None))
    depth = _f(getattr(m, "pivot_base_depth_pct", None))
    return age is not None and depth is not None and age >= BASE_MIN_AGE and depth >= BASE_MIN_DEPTH


def breakout_reject_reason(m: Any) -> Optional[str]:
    """None when the stock is a breakout candidate, else the first failed rule (for tests / debug)."""
    p, e50 = _f(getattr(m, "last_price", None)), _f(getattr(m, "ema_50_price", None))
    pv = _f(getattr(m, "pct_vs_pivot", None))
    r1 = _f(getattr(m, "return_1m_pct", None))
    vd = _f(getattr(m, "high_vol_days_30d", None))
    if not is_uptrend(m):
        return "not in uptrend (EMA50 <= EMA220)"
    if p is None or e50 is None or p <= e50:
        return "below EMA50"
    if r1 is None or r1 < 0:
        return "falling over 1 month"
    if pv is None or not (BREAKOUT_PIVOT_MIN <= pv <= BREAKOUT_PIVOT_MAX):
        return "not near its pivot"
    if vd is None or vd < BREAKOUT_MIN_VOL_DAYS:
        return "no volume support"
    day = _f(getattr(m, "day_change_pct", None))
    rv = _f(getattr(m, "relative_volume", None))
    if day is not None and rv is not None and day <= SELLOFF_DAY_PCT and rv >= SELLOFF_RELVOL:
        return "heavy-volume selloff today"
    return None


def is_breakout_candidate(m: Any) -> bool:
    return breakout_reject_reason(m) is None


def breakout_stage(m: Any) -> Optional[str]:
    pv = _f(getattr(m, "pct_vs_pivot", None))
    if pv is None:
        return None
    if not has_base(m):
        return "New high (trend)"
    above = int(_f(getattr(m, "sessions_above_pivot", None)) or 0)
    if pv > 0:
        return "Breaking out" if above <= 5 else "Above pivot"
    return "At pivot" if pv >= -2 else "Near pivot"


SETUP_STAGES = ("Breaking out", "At pivot", "Near pivot")


def breakout_tier(m: Any) -> int:
    """0 = real base setup (listed first), 1 = trend continuation / already above the pivot."""
    return 0 if breakout_stage(m) in SETUP_STAGES else 1


def breakout_score(m: Any) -> float:
    pv = _f(getattr(m, "pct_vs_pivot", None))
    rv = _f(getattr(m, "relative_volume", None)) or 0.0
    if (_f(getattr(m, "day_change_pct", None)) or 0.0) < 0:
        rv = 0.0  # volume on a down day is selling, not breakout demand
    vd = _f(getattr(m, "high_vol_days_30d", None)) or 0.0
    r1 = _f(getattr(m, "return_1m_pct", None)) or 0.0
    age = _f(getattr(m, "pivot_age_sessions", None)) or 0.0
    ext = pct_above_ema50(m)
    if pv is None:
        zone = 0.0
    elif pv < -1:
        zone = _clamp((pv + 5) / 4)
    elif pv > 3:
        zone = _clamp((8 - pv) / 5)
    else:
        zone = 1.0
    score = 30.0 * zone
    score += 15.0 * _clamp(age / 40) if has_base(m) else 0.0
    score += 20.0 * _clamp(rv / 2.0)
    score += 15.0 * _clamp(vd / 8.0)
    score += 10.0 * _clamp(r1 / 15.0)
    score += 10.0 * _clamp(1.0 - max(0.0, (ext if ext is not None else 20.0) - 5.0) / 15.0)
    return round(score, 1)


# ── Recovery Rally (reworked 2026-12-21) ─────────────────────────────────────
# Old rule demanded 3M return >= 10 %, which rejects exactly the stocks that bottomed 1-3 months
# ago (3 months back they were still higher, before the fall) → only 2 names. Momentum now comes
# from the last month and the short averages instead.
# Candidate: 15-60 % above the 52W low · not within 5 % of the 52W high · price > EMA50 ·
#            price >= EMA20 (-1 %) · 1M return >= 0 · >= 1 high-volume day in 30.
REC_MIN_OFF_LOW = 15.0
REC_MAX_OFF_LOW = 60.0
REC_MAX_DIST = 0.95          # distance_from_52w_high below this (not at the high)
REC_MIN_1M = 0.0
REC_EMA20_TOL = 1.0
REC_MIN_VOL_DAYS = 1
# Still a candidate, but marked: replaying 2021-2026, picks this far under the high did worse
# than the other Recovery picks in 9 of 10 half-years.
REC_WEAK_DIST = 0.80         # distance_from_52w_high below this


def recovery_reject_reason(m: Any) -> Optional[str]:
    rec = _f(getattr(m, "return_from_52w_low_pct", None))
    d = _f(getattr(m, "distance_from_52w_high", None))
    p, e50 = _f(getattr(m, "last_price", None)), _f(getattr(m, "ema_50_price", None))
    e20 = _f(getattr(m, "ema_20_price", None))
    r1 = _f(getattr(m, "return_1m_pct", None))
    vd = _f(getattr(m, "high_vol_days_30d", None))
    if rec is None or not (REC_MIN_OFF_LOW <= rec <= REC_MAX_OFF_LOW):
        return "off-low"
    if d is not None and d >= REC_MAX_DIST:
        return "near-high"
    if p is None or e50 is None or p <= e50:
        return "below-ema50"
    if e20 is None or p < e20 * (1 - REC_EMA20_TOL / 100):
        return "below-ema20"
    if r1 is None or r1 < REC_MIN_1M:
        return "1m"
    if vd is None or vd < REC_MIN_VOL_DAYS:
        return "volume"
    return None


def recovery_far_below_high(m: Any) -> bool:
    d = _f(getattr(m, "distance_from_52w_high", None))
    return d is not None and d < REC_WEAK_DIST


def is_recovery_candidate(m: Any) -> bool:
    return recovery_reject_reason(m) is None


def recovery_score(m: Any) -> float:
    """0-100: off-low sweet spot 30 · 1M momentum 25 · volume days 20 · rel volume 10 · room to high 15."""
    rec = _f(getattr(m, "return_from_52w_low_pct", None))
    r1 = _f(getattr(m, "return_1m_pct", None)) or 0.0
    vd = _f(getattr(m, "high_vol_days_30d", None)) or 0.0
    rv = _f(getattr(m, "relative_volume", None)) or 0.0
    d = _f(getattr(m, "distance_from_52w_high", None))
    room = (1.0 - d) * 100.0 if d is not None else 0.0
    score = 30.0 * _clamp(1.0 - abs((rec if rec is not None else 0.0) - 30.0) / 25.0)
    score += 25.0 * _clamp(r1 / 12.0)
    score += 20.0 * _clamp(vd / 8.0)
    score += 10.0 * _clamp(rv / 2.0)
    score += 15.0 * _clamp(room / 25.0)
    return round(score, 1)


# ── In Trend (2026-12-21) ────────────────────────────────────────────────────
# Stocks already trending at/near highs (shallow pullbacks, no real base). They are NOT breakout
# buys; the question is "is it at a good entry now?" → entry zone + trend strength.
# Candidate: EMA50 > EMA220, price > EMA50, 3M return >= 10 %, within 15 % of the 52W high,
#            and not a Breakout base setup (those live in the Breakout tab).
# Shown as "Uptrend" (renamed 2026-12-21; "At 200-DMA" moved to the Downtrend tab).
# Zone:  Extended (> 15 % above EMA50 or > 40 % above EMA220) → wait · Consolidating
#        (25-session range <= 10 % after a 6M run of >= 15 %, <= 20 % off high) · · Buy zone (3-10 % off the high and within 3 % of
#        EMA20 or below it) · Riding highs (< 3 % off the high) · Pulling back (otherwise).
# Strength 0-100: 3M return 30 · 6M return 20 · vs Nifty 3M 20 · EMA alignment 15 · near high 15.
# Order: Buy zone, Riding highs, Pulling back, Extended; by strength within.

CONSOL_MAX_RANGE = 10.0      # 25-session close range, %
CONSOL_MIN_6M = 15.0         # needs a prior run
CONSOL_MAX_OFF_HIGH = 20.0

IN_TREND_MIN_3M = 10.0
IN_TREND_MAX_BELOW_HIGH = 15.0
BUY_ZONE_MIN_OFF_HIGH = 3.0
BUY_ZONE_MAX_OFF_HIGH = 10.0
BUY_ZONE_EMA20_BAND = 3.0
ZONE_ORDER = ("Buy zone", "Consolidating", "Riding highs", "Pulling back", "Extended")


def is_consolidating(m: Any) -> bool:
    """Tight sideways range after a run (a base forming) — patient buying zone."""
    rng = _f(getattr(m, "range_25d_pct", None))
    r6 = _f(getattr(m, "return_6m_pct", None))
    below = pct_below_high(m)
    lt = pct_above_ema220(m)
    return (rng is not None and rng <= CONSOL_MAX_RANGE and r6 is not None and r6 >= CONSOL_MIN_6M
            and below is not None and below <= CONSOL_MAX_OFF_HIGH and lt is not None and lt > 0)


def pct_below_high(m: Any) -> Optional[float]:
    d = _f(getattr(m, "distance_from_52w_high", None))
    return None if d is None else max(0.0, (1.0 - d) * 100.0)


def is_in_trend(m: Any) -> bool:
    if is_breakout_candidate(m) and breakout_tier(m) == 0:
        return False  # Breakout base setups are listed in the Breakout tab
    p, e50 = _f(getattr(m, "last_price", None)), _f(getattr(m, "ema_50_price", None))
    r3 = _f(getattr(m, "return_3m_pct", None))
    below = pct_below_high(m)
    if not is_uptrend(m) or p is None or e50 is None or p <= e50:
        return False
    return not (r3 is None or r3 < IN_TREND_MIN_3M or below is None or below > IN_TREND_MAX_BELOW_HIGH)


def trend_zone(m: Any) -> Optional[str]:
    if is_extended(m):
        return "Extended"
    below = pct_below_high(m)
    p, e20 = _f(getattr(m, "last_price", None)), _f(getattr(m, "ema_20_price", None))
    if below is None:
        return None
    if BUY_ZONE_MIN_OFF_HIGH <= below <= BUY_ZONE_MAX_OFF_HIGH and p is not None and e20 and p <= e20 * (1 + BUY_ZONE_EMA20_BAND / 100):
        return "Buy zone"
    if is_consolidating(m):
        return "Consolidating"
    if below < BUY_ZONE_MIN_OFF_HIGH:
        return "Riding highs"
    return "Pulling back"


def stock_badges(m: Any) -> list[str]:
    """Condition tags shown on the stock name (UI badges; Telegram flags)."""
    out: list[str] = []
    kind = extension_kind(m)
    if kind:
        out.append("Extended")
    elif trend_zone(m) == "Buy zone" and is_in_trend(m):
        out.append("Buy zone")
    if not kind and is_consolidating(m):
        out.append("Consolidating")
    if is_downtrend_watch(m):
        out += [z for z in downtrend_signals(m) if z in ("Multiple bottoms", "At 200-DMA")]
    return out


def trend_strength(m: Any) -> float:
    r3 = _f(getattr(m, "return_3m_pct", None)) or 0.0
    r6 = _f(getattr(m, "return_6m_pct", None)) or 0.0
    rs = _f(getattr(m, "benchmark_relative_3m", None)) or 0.0
    al = _f(getattr(m, "ema_alignment", None)) or 0.0
    below = pct_below_high(m)
    score = 30.0 * _clamp(r3 / 40.0)
    score += 20.0 * _clamp(r6 / 60.0)
    score += 20.0 * _clamp(rs / 20.0)
    score += 15.0 * _clamp(al)
    score += 15.0 * _clamp(1.0 - (below if below is not None else 15.0) / 15.0)
    return round(score, 1)


def trend_zone_rank(m: Any) -> int:
    z = trend_zone(m)
    return ZONE_ORDER.index(z) if z in ZONE_ORDER else len(ZONE_ORDER)


# ── Downtrend watch (2026-12-21) ─────────────────────────────────────────────
# Good-quality watchlist stocks that are FALLING, flagged when they reach a buying zone.
# Candidate: >= 15 % below the 52W high · falling (price < EMA50 or EMA50 < EMA220) ·
#            fundamental_score >= 50 · not already a Recovery Rally candidate.
# Zones (first match):
#   Multiple bottoms — >= 2 swing lows at the same level (±3 %, momentum._support_features), still
#                      unbroken, price -2..+5 % from it, last touch within 60 sessions, AND the bounce
#                      has started (last touch >= 2 sessions ago or price back above EMA20) — a stock
#                      still printing a fresh low at the level is not "bouncing" yet (validator 2026-12-21).
#   At 200-DMA       — price -4..+4 % of EMA220, steadying (25-session range <= 12 %), 1M >= -5 %.
#   Basing           — 25-session range <= 10 % and 1M >= -3 % (selling has dried up).
#   Still falling    — none of the above, or 1M <= -10 % (falling knife → wait), or stage 4.
DOWN_MIN_OFF_HIGH = 15.0
DOWN_MIN_QUALITY = 50.0
# Marked "business still growing". A note and a tracked group, not a tested buy signal: history
# holds only the latest reported figures, so this could not be replayed.
DOWN_GROWING_SALES, DOWN_GROWING_PROFIT = 10.0, 15.0
DOWN_KNIFE_1M = -10.0
MB_MIN_TOUCHES = 2
MB_BAND_LOW, MB_BAND_HIGH = -2.0, 5.0
MB_MAX_AGE = 60
MB_MIN_AGE = 2               # sessions since the last touch, unless already back above EMA20
DMA_BAND = 4.0
DMA_MAX_RANGE = 12.0
DMA_MIN_1M = -5.0
BASE_MAX_RANGE = 10.0
BASE_MIN_1M = -3.0
DOWN_ZONE_ORDER = ("Multiple bottoms", "At 200-DMA", "Basing", "Still falling")


def is_downtrend_watch(m: Any) -> bool:
    below = pct_below_high(m)
    p, e50 = _f(getattr(m, "last_price", None)), _f(getattr(m, "ema_50_price", None))
    q = _f(getattr(m, "fundamental_score", None))
    if below is None or below < DOWN_MIN_OFF_HIGH or p is None or e50 is None:
        return False
    if not (p < e50 or not is_uptrend(m)):
        return False
    if q is None or q < DOWN_MIN_QUALITY:
        return False
    return not is_recovery_candidate(m)


def has_multiple_bottoms(m: Any) -> bool:
    n = getattr(m, "support_touches", None)
    pct = _f(getattr(m, "pct_above_support", None))
    age = getattr(m, "support_last_touch_sessions", None)
    return (n is not None and n >= MB_MIN_TOUCHES and pct is not None
            and MB_BAND_LOW <= pct <= MB_BAND_HIGH and age is not None and age <= MB_MAX_AGE
            and (age >= MB_MIN_AGE or is_bouncing(m)))


def at_200dma_support(m: Any) -> bool:
    """Near the 200-day average (EMA220) and steadying there — not slicing through it."""
    lt = pct_above_ema220(m)
    rng = _f(getattr(m, "range_25d_pct", None))
    r1 = _f(getattr(m, "return_1m_pct", None))
    return (lt is not None and abs(lt) <= DMA_BAND and rng is not None and rng <= DMA_MAX_RANGE
            and r1 is not None and r1 >= DMA_MIN_1M)


def is_basing(m: Any) -> bool:
    rng = _f(getattr(m, "range_25d_pct", None))
    r1 = _f(getattr(m, "return_1m_pct", None))
    return rng is not None and rng <= BASE_MAX_RANGE and r1 is not None and r1 >= BASE_MIN_1M


DOWN_STAGE4_SLOPE = -1.5     # EMA220 falling > 1.5 % in 20 sessions …
DOWN_STAGE4_BELOW = -4.0     # … with price > 4 % under it = Weinstein stage 4, no zone


def is_stage4(m: Any) -> bool:
    """Weinstein stage 4: price under a clearly falling 200-day average (falling knife)."""
    lt = pct_above_ema220(m)
    slope = _f(getattr(m, "ema_220_slope_20d_pct", None))
    return lt is not None and slope is not None and lt < DOWN_STAGE4_BELOW and slope < DOWN_STAGE4_SLOPE


def is_still_growing(m: Any) -> bool:
    sales, profit = _f(getattr(m, "sales_growth", None)), _f(getattr(m, "profit_growth", None))
    return sales is not None and profit is not None and sales >= DOWN_GROWING_SALES and profit >= DOWN_GROWING_PROFIT


def is_bouncing(m: Any) -> bool:
    """Entry confirmation for a falling stock: back above its 20-day average."""
    p, e20 = _f(getattr(m, "last_price", None)), _f(getattr(m, "ema_20_price", None))
    return p is not None and e20 is not None and p > e20


def downtrend_zone(m: Any) -> str:
    r1 = _f(getattr(m, "return_1m_pct", None))
    if (r1 is not None and r1 <= DOWN_KNIFE_1M) or is_stage4(m):
        return "Still falling"
    if has_multiple_bottoms(m):
        return "Multiple bottoms"
    if at_200dma_support(m):
        return "At 200-DMA"
    if is_basing(m):
        return "Basing"
    return "Still falling"


def downtrend_signals(m: Any) -> list[str]:
    """Every buying-zone signal the stock shows (CGPOWER can be both Multiple bottoms and At 200-DMA)."""
    if downtrend_zone(m) == "Still falling":
        return []
    checks = (("Multiple bottoms", has_multiple_bottoms), ("At 200-DMA", at_200dma_support), ("Basing", is_basing))
    return [name for name, fn in checks if fn(m)]


def downtrend_zone_rank(m: Any) -> int:
    return DOWN_ZONE_ORDER.index(downtrend_zone(m))


# ── Turnaround price gate (2026-12-21) ───────────────────────────────────────
# The turnaround score is ~95 % fundamentals, so a stock could be "Confirming" while its price kept
# sliding under a falling 200-DMA. Fundamentals pick the stock, price confirms the stage:
#   Falling     — Weinstein stage 4, or below EMA50 with 1M <= -8 %
#   Confirmed   — above EMA50 and EMA220
#   Stabilising — otherwise
TURN_FALLING_1M = -8.0
TURN_PROMOTE_SCORE = 65


def turnaround_price_state(m: Any) -> Optional[str]:
    p, e50 = _f(getattr(m, "last_price", None)), _f(getattr(m, "ema_50_price", None))
    e220, r1 = _f(getattr(m, "ema_220_price", None)), _f(getattr(m, "return_1m_pct", None))
    if p is None or e50 is None:
        return None
    if is_stage4(m) or (p < e50 and r1 is not None and r1 <= TURN_FALLING_1M):
        return "Falling"
    if p > e50 and e220 is not None and p > e220:
        return "Confirmed"
    return "Stabilising"


def gated_turnaround_stage(stage: str, score: float, price_state: Optional[str]) -> str:
    """Confirming / Re-rating with a falling price → Early turnaround (fundamentals ahead of price);
    Confirming with a confirmed price and score >= 65 → Re-rating underway."""
    if price_state == "Falling" and stage in ("Re-rating underway", "Confirming"):
        return "Early turnaround"
    if price_state == "Confirmed" and stage == "Confirming" and score >= TURN_PROMOTE_SCORE:
        return "Re-rating underway"
    return stage
