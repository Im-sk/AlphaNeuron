"""Minervini Stage-2 Trend Template + near-52w-high + EMA/volume scanners.

Computes deterministically from ``ohlcv_daily`` (server-side). RS uses
``stock_momentum.rank_1y`` / ``rank_benchmark`` (0–100 percentile) as a proxy
for IBD Relative Strength ≥ 70.

---------------------------------------------------------------------------
Rules (echoed in API ``rules``)
---------------------------------------------------------------------------
**Stage-2 Trend Template — 8 criteria (classic Minervini)**

1. ``price_above_150_and_200``
   Close > SMA(150) AND Close > SMA(200).
2. ``sma150_above_sma200``
   SMA(150) > SMA(200).
3. ``sma200_rising_1m``
   SMA(200) today > SMA(200) from ≥ 22 trading sessions ago (~1 month).
4. ``sma50_above_150_and_200``
   SMA(50) > SMA(150) AND SMA(50) > SMA(200).
5. ``price_above_sma50``
   Close > SMA(50).
6. ``price_30pct_above_52w_low``
   Close ≥ 1.30 × trailing 52-week low (252 sessions, using daily lows).
7. ``within_25pct_of_52w_high``
   Close ≥ 0.75 × trailing 52-week high (252 sessions, using daily highs).
8. ``rs_rank_ge_70``
   ``max(rank_1y, rank_benchmark) ≥ 70`` when either is present
   (stock_momentum percentile ranks). Missing ranks → criterion fails.
   AND the stock's 6-month return beats the Nifty 50 (``^NSEI``) 6-month return.
   The percentile is only within the ~100-stock watchlist, so in a weak market the
   "top 30 %" could still be losing to the index; the Nifty check anchors it to the market.
   If Nifty candles are missing, only the percentile is used (``benchmark_6m_pct`` = None).

**Stage labels**

- ``Stage 2 (template met)`` — 8/8 criteria pass
- ``Near-template (6-7/8)`` — 6 or 7 pass
- ``Not in template`` — fewer than 6 pass

**Proximity-to-52w-high buckets** (mutually exclusive, tightest wins)

- ``new_52w_high`` — today's high ≥ trailing 52w high (or close equals high)
- ``within_2pct`` — close ≥ 0.98 × 52w high
- ``within_5pct`` — close ≥ 0.95 × 52w high
- ``within_25pct`` — close ≥ 0.75 × 52w high
- ``beyond_25pct`` — farther than 25% below the high
- ``days_since_high`` — sessions since the bar that printed the 52w high

**EMA 20/50/100/200 + simple volume**

- ``ema_state``:
  - ``aligned_bull`` — EMA20 > EMA50 > EMA100 > EMA200 and close > EMA20
  - ``partial_bull`` — EMA20 > EMA50 > EMA200 (relaxed) and close > EMA50
  - ``mixed`` — otherwise with enough bars
  - ``bearish`` — EMA20 < EMA50 < EMA200 and close < EMA20
  - ``insufficient`` — not enough history
- ``relvol`` — today's volume / 20-session average volume
- ``volume_up_day_ratio`` — fraction of last 20 sessions where
  close > prior close AND volume > prior volume

Modes
  ``template``  — filter by ``min_criteria`` (default 7), sort by criteria_passed desc
  ``near-high`` — within 10 % of the 52w high (was 25 % until 2026-12-21: too loose); sort by pct_of_high desc
  ``ema``       — aligned/partial bull only ("mixed" excluded since 2026-12-21); sort by relvol desc

Scope
  ``watchlist`` — distinct WatchlistItem symbols with OHLCV
  ``all``       — all symbols present in ohlcv_daily

Registered in app/main.py.
"""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timezone
from typing import Any, Literal, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import OhlcvDaily, StockMomentum, WatchlistItem
from .price_math import ema_series, sma

logger = logging.getLogger(__name__)

Mode = Literal["template", "near-high", "ema"]
NEAR_HIGH_MIN_PCT_OF_HIGH = 90.0  # near-high mode: within 10 % of the 52w high
Scope = Literal["watchlist", "all"]

SMA_50 = 50
SMA_150 = 150
SMA_200 = 200
EMA_PERIODS = (20, 50, 100, 200)
RISING_LOOKBACK = 22  # ~1 month of sessions
WINDOW_52W = 252
VOL_LOOKBACK = 20
RS_MIN = 70.0
BENCHMARK_SYMBOL = "^NSEI"
BENCH_LOOKBACK = 126  # ~6 months of sessions
PCT_ABOVE_LOW = 0.30
WITHIN_25 = 0.25
WITHIN_5 = 0.05
WITHIN_2 = 0.02

CRITERION_KEYS = (
    "price_above_150_and_200",
    "sma150_above_sma200",
    "sma200_rising_1m",
    "sma50_above_150_and_200",
    "price_above_sma50",
    "price_30pct_above_52w_low",
    "within_25pct_of_52w_high",
    "rs_rank_ge_70",
)

STAGE_MET = "Stage 2 (template met)"
STAGE_NEAR = "Near-template (6-7/8)"
STAGE_NOT = "Not in template"

RULES: dict[str, Any] = {
    "criteria": {
        "price_above_150_and_200": "Close > SMA(150) AND Close > SMA(200)",
        "sma150_above_sma200": "SMA(150) > SMA(200)",
        "sma200_rising_1m": "SMA(200) today > SMA(200) from ≥22 sessions ago",
        "sma50_above_150_and_200": "SMA(50) > SMA(150) AND SMA(50) > SMA(200)",
        "price_above_sma50": "Close > SMA(50)",
        "price_30pct_above_52w_low": "Close ≥ 1.30 × trailing 52-week low",
        "within_25pct_of_52w_high": "Close ≥ 0.75 × trailing 52-week high",
        "rs_rank_ge_70": "max(rank_1y, rank_benchmark) ≥ 70 (stock_momentum) AND 6M return > Nifty 50 6M return",
    },
    "stage_labels": [STAGE_MET, STAGE_NEAR, STAGE_NOT],
    "proximity_buckets": [
        "new_52w_high",
        "within_2pct",
        "within_5pct",
        "within_25pct",
        "beyond_25pct",
    ],
    "ema_states": [
        "aligned_bull",
        "partial_bull",
        "mixed",
        "bearish",
        "insufficient",
    ],
    "volume": {
        "relvol": "today volume / 20-session average volume",
        "volume_up_day_ratio": (
            "fraction of last 20 sessions with close>prior close AND volume>prior volume"
        ),
    },
    "modes": ["template", "near-high", "ema"],
    "scope": ["watchlist", "all"],
    "defaults": {"min_criteria": 7, "limit": 100, "mode": "template", "scope": "watchlist"},
    "notes": [
        "DMA = simple moving average of close (Minervini convention).",
        "52-week window = last 252 sessions of highs/lows.",
        "RS is a local percentile proxy, not IBD RS Rating.",
        "Complements StrategyScanner (0–15% of high + vol days) and NearLowScanner.",
    ],
}


def _sma_at(closes: list[float], end_idx: int, period: int) -> Optional[float]:
    """SMA of ``period`` closes ending at ``end_idx`` inclusive."""
    return sma(closes, period, end_idx)


_ema_series = ema_series


def _trailing_high_low(
    highs: list[float],
    lows: list[float],
    end_idx: int,
    window: int = WINDOW_52W,
) -> tuple[Optional[float], Optional[float], Optional[int]]:
    """Return (high_52w, low_52w, index_of_high) over trailing window ending at end_idx."""
    if end_idx < 0:
        return None, None, None
    start = max(0, end_idx - window + 1)
    hi_val: Optional[float] = None
    lo_val: Optional[float] = None
    hi_idx: Optional[int] = None
    for i in range(start, end_idx + 1):
        h = highs[i]
        lo = lows[i]
        if h is not None and (hi_val is None or h >= hi_val):
            hi_val = h
            hi_idx = i
        if lo is not None and (lo_val is None or lo < lo_val):
            lo_val = lo
    return hi_val, lo_val, hi_idx


def _proximity_bucket(
    close: float,
    high_52w: Optional[float],
    *,
    today_high: Optional[float],
    high_idx: Optional[int],
    end_idx: int,
) -> dict[str, Any]:
    if high_52w is None or high_52w <= 0:
        return {
            "bucket": None,
            "pct_of_high": None,
            "pct_below_high": None,
            "days_since_high": None,
            "high_52w": None,
        }
    pct_of = close / high_52w
    pct_below = (1.0 - pct_of) * 100.0
    is_new = (
        (today_high is not None and today_high >= high_52w - 1e-9)
        or abs(close - high_52w) < 1e-9
        or pct_of >= 1.0 - 1e-12
    )
    if is_new:
        bucket = "new_52w_high"
    elif pct_of >= 1.0 - WITHIN_2:
        bucket = "within_2pct"
    elif pct_of >= 1.0 - WITHIN_5:
        bucket = "within_5pct"
    elif pct_of >= 1.0 - WITHIN_25:
        bucket = "within_25pct"
    else:
        bucket = "beyond_25pct"
    days_since = (end_idx - high_idx) if high_idx is not None else None
    return {
        "bucket": bucket,
        "pct_of_high": round(pct_of * 100.0, 4),
        "pct_below_high": round(pct_below, 4),
        "days_since_high": days_since,
        "high_52w": high_52w,
    }


def _ema_state(
    close: float,
    e20: Optional[float],
    e50: Optional[float],
    e100: Optional[float],
    e200: Optional[float],
) -> str:
    if e20 is None or e50 is None or e200 is None:
        return "insufficient"
    if (
        e100 is not None
        and e20 > e50 > e100 > e200
        and close > e20
    ):
        return "aligned_bull"
    if e20 > e50 > e200 and close > e50:
        return "partial_bull"
    if e20 < e50 < e200 and close < e20:
        return "bearish"
    return "mixed"


def _volume_metrics(
    closes: list[float],
    volumes: list[Optional[float]],
    end_idx: int,
    lookback: int = VOL_LOOKBACK,
) -> dict[str, Any]:
    if end_idx < 0:
        return {"relvol": None, "volume_up_day_ratio": None, "avg_volume_20d": None}
    today_vol = volumes[end_idx]
    start = max(0, end_idx - lookback + 1)
    window_vols = [volumes[i] for i in range(start, end_idx + 1) if volumes[i] is not None and volumes[i] > 0]
    avg_vol = sum(window_vols) / len(window_vols) if window_vols else None
    relvol = None
    if today_vol is not None and avg_vol and avg_vol > 0:
        relvol = round(today_vol / avg_vol, 4)

    # volume-up-day ratio over last ``lookback`` sessions (need prior bar)
    up_days = 0
    counted = 0
    for i in range(max(1, end_idx - lookback + 1), end_idx + 1):
        v_cur = volumes[i]
        v_prev = volumes[i - 1]
        if v_cur is None or v_prev is None:
            continue
        counted += 1
        if closes[i] > closes[i - 1] and v_cur > v_prev:
            up_days += 1
    ratio = round(up_days / counted, 4) if counted else None
    return {
        "relvol": relvol,
        "volume_up_day_ratio": ratio,
        "avg_volume_20d": avg_vol,
    }


def evaluate_symbol(
    *,
    closes: list[float],
    highs: list[float],
    lows: list[float],
    volumes: list[Optional[float]],
    rank_1y: Optional[float] = None,
    rank_benchmark: Optional[float] = None,
    benchmark_6m_pct: Optional[float] = None,
) -> dict[str, Any]:
    """Evaluate template / proximity / EMA for one ascending OHLCV series.

    Pure function — no DB. Used by tests with synthetic bars.
    """
    n = len(closes)
    end = n - 1
    if n == 0:
        return {
            "criteria": {k: {"pass": False, "value": None} for k in CRITERION_KEYS},
            "criteria_passed": 0,
            "criteria_total": 8,
            "stage": STAGE_NOT,
            "proximity": _proximity_bucket(0.0, None, today_high=None, high_idx=None, end_idx=-1),
            "ema": {"state": "insufficient", "ema20": None, "ema50": None, "ema100": None, "ema200": None},
            "volume": {"relvol": None, "volume_up_day_ratio": None, "avg_volume_20d": None},
            "sma": {},
            "close": None,
            "bars": 0,
        }

    close = closes[end]
    sma50 = _sma_at(closes, end, SMA_50)
    sma150 = _sma_at(closes, end, SMA_150)
    sma200 = _sma_at(closes, end, SMA_200)
    sma200_prev = _sma_at(closes, end - RISING_LOOKBACK, SMA_200) if end >= RISING_LOOKBACK else None

    high_52w, low_52w, high_idx = _trailing_high_low(highs, lows, end, WINDOW_52W)

    # Criterion values
    c1 = (
        sma150 is not None
        and sma200 is not None
        and close > sma150
        and close > sma200
    )
    c2 = sma150 is not None and sma200 is not None and sma150 > sma200
    c3 = (
        sma200 is not None
        and sma200_prev is not None
        and sma200 > sma200_prev
    )
    c4 = (
        sma50 is not None
        and sma150 is not None
        and sma200 is not None
        and sma50 > sma150
        and sma50 > sma200
    )
    c5 = sma50 is not None and close > sma50
    c6 = low_52w is not None and low_52w > 0 and close >= low_52w * (1.0 + PCT_ABOVE_LOW)
    c7 = high_52w is not None and high_52w > 0 and close >= high_52w * (1.0 - WITHIN_25)
    rs_candidates = [r for r in (rank_1y, rank_benchmark) if r is not None]
    rs_max = max(rs_candidates) if rs_candidates else None
    ret_6m_pct = (
        (closes[-1] / closes[-1 - BENCH_LOOKBACK] - 1.0) * 100.0
        if len(closes) > BENCH_LOOKBACK and closes[-1 - BENCH_LOOKBACK]
        else None
    )
    beats_bench = (
        True
        if benchmark_6m_pct is None
        else (ret_6m_pct is not None and ret_6m_pct > benchmark_6m_pct)
    )
    c8 = rs_max is not None and rs_max >= RS_MIN and beats_bench

    criteria: dict[str, dict[str, Any]] = {
        "price_above_150_and_200": {
            "pass": c1,
            "value": {
                "close": close,
                "sma150": sma150,
                "sma200": sma200,
            },
        },
        "sma150_above_sma200": {
            "pass": c2,
            "value": {"sma150": sma150, "sma200": sma200},
        },
        "sma200_rising_1m": {
            "pass": c3,
            "value": {
                "sma200": sma200,
                "sma200_1m_ago": sma200_prev,
                "lookback_sessions": RISING_LOOKBACK,
            },
        },
        "sma50_above_150_and_200": {
            "pass": c4,
            "value": {"sma50": sma50, "sma150": sma150, "sma200": sma200},
        },
        "price_above_sma50": {
            "pass": c5,
            "value": {"close": close, "sma50": sma50},
        },
        "price_30pct_above_52w_low": {
            "pass": c6,
            "value": {
                "close": close,
                "low_52w": low_52w,
                "pct_above_low": (
                    round((close / low_52w - 1.0) * 100.0, 4) if low_52w and low_52w > 0 else None
                ),
            },
        },
        "within_25pct_of_52w_high": {
            "pass": c7,
            "value": {
                "close": close,
                "high_52w": high_52w,
                "pct_of_high": (
                    round(close / high_52w * 100.0, 4) if high_52w and high_52w > 0 else None
                ),
            },
        },
        "rs_rank_ge_70": {
            "pass": c8,
            "value": {
                "rank_1y": rank_1y,
                "rank_benchmark": rank_benchmark,
                "rs_proxy": rs_max,
                "threshold": RS_MIN,
                "return_6m_pct": None if ret_6m_pct is None else round(ret_6m_pct, 2),
                "benchmark_6m_pct": None if benchmark_6m_pct is None else round(benchmark_6m_pct, 2),
                "beats_benchmark": beats_bench,
            },
        },
    }
    passed = sum(1 for k in CRITERION_KEYS if criteria[k]["pass"])
    if passed >= 8:
        stage = STAGE_MET
    elif passed >= 6:
        stage = STAGE_NEAR
    else:
        stage = STAGE_NOT

    proximity = _proximity_bucket(
        close,
        high_52w,
        today_high=highs[end] if end >= 0 else None,
        high_idx=high_idx,
        end_idx=end,
    )
    proximity["low_52w"] = low_52w

    e20s = _ema_series(closes, 20)
    e50s = _ema_series(closes, 50)
    e100s = _ema_series(closes, 100)
    e200s = _ema_series(closes, 200)
    e20, e50, e100, e200 = e20s[end], e50s[end], e100s[end], e200s[end]
    ema = {
        "state": _ema_state(close, e20, e50, e100, e200),
        "ema20": e20,
        "ema50": e50,
        "ema100": e100,
        "ema200": e200,
    }
    volume = _volume_metrics(closes, volumes, end)

    return {
        "criteria": criteria,
        "criteria_passed": passed,
        "criteria_total": 8,
        "stage": stage,
        "proximity": proximity,
        "ema": ema,
        "volume": volume,
        "sma": {"sma50": sma50, "sma150": sma150, "sma200": sma200},
        "close": close,
        "bars": n,
    }


def _load_symbol_series(
    db: Session,
    symbols: list[str],
) -> dict[str, dict[str, list]]:
    """Batch-load ascending OHLCV for symbols (yahoo source preferred, else any)."""
    if not symbols:
        return {}
    rows = db.execute(
        select(
            OhlcvDaily.symbol,
            OhlcvDaily.trade_date,
            OhlcvDaily.open,
            OhlcvDaily.high,
            OhlcvDaily.low,
            OhlcvDaily.close,
            OhlcvDaily.volume,
            OhlcvDaily.source,
        )
        .where(OhlcvDaily.symbol.in_(symbols))
        .where(OhlcvDaily.close.isnot(None))
        .order_by(OhlcvDaily.symbol, OhlcvDaily.trade_date, OhlcvDaily.source)
    ).all()

    # Prefer yahoo when duplicate (symbol, date); keep first yahoo then fall back
    by_sym: dict[str, dict[date, tuple]] = {s: {} for s in symbols}
    for sym, td, o, h, lo, c, v, src in rows:
        bucket = by_sym.setdefault(sym, {})
        existing = bucket.get(td)
        if existing is None:
            bucket[td] = (o, h, lo, c, v, src)
        elif existing[5] != "yahoo" and src == "yahoo":
            bucket[td] = (o, h, lo, c, v, src)

    out: dict[str, dict[str, list]] = {}
    for sym, by_date in by_sym.items():
        if not by_date:
            continue
        dates = sorted(by_date.keys())
        closes: list[float] = []
        highs: list[float] = []
        lows: list[float] = []
        volumes: list[Optional[float]] = []
        trade_dates: list[date] = []
        for td in dates:
            o, h, lo, c, v, _src = by_date[td]
            if c is None:
                continue
            closes.append(float(c))
            highs.append(float(h if h is not None else c))
            lows.append(float(lo if lo is not None else c))
            volumes.append(float(v) if v is not None else None)
            trade_dates.append(td)
        if closes:
            out[sym] = {
                "closes": closes,
                "highs": highs,
                "lows": lows,
                "volumes": volumes,
                "dates": trade_dates,
            }
    return out


def _universe_symbols(db: Session, scope: Scope) -> list[str]:
    if scope == "watchlist":
        raw = db.scalars(select(WatchlistItem.symbol)).all()
        syms = sorted({(s or "").strip().upper() for s in raw if s and str(s).strip()})
        return syms
    raw = db.scalars(select(OhlcvDaily.symbol).distinct()).all()
    return sorted({(s or "").strip().upper() for s in raw if s and str(s).strip()})


def _benchmark_6m_pct(db: Session) -> Optional[float]:
    """Nifty 50 6-month return in percent from stored candles (None if unavailable)."""
    try:
        closes = _load_symbol_series(db, [BENCHMARK_SYMBOL]).get(BENCHMARK_SYMBOL, {}).get("closes") or []
    except Exception:  # noqa: BLE001 - optional input, never block the scan
        return None
    if len(closes) <= BENCH_LOOKBACK or not closes[-1 - BENCH_LOOKBACK]:
        return None
    return (closes[-1] / closes[-1 - BENCH_LOOKBACK] - 1.0) * 100.0


def _momentum_ranks(db: Session, symbols: list[str]) -> dict[str, tuple[Optional[float], Optional[float]]]:
    if not symbols:
        return {}
    rows = db.execute(
        select(StockMomentum.symbol, StockMomentum.rank_1y, StockMomentum.rank_benchmark).where(
            StockMomentum.symbol.in_(symbols)
        )
    ).all()
    return {r[0]: (r[1], r[2]) for r in rows}


def scan_trend_template(
    db: Session,
    *,
    mode: Mode = "template",
    min_criteria: int = 7,
    limit: int = 100,
    scope: Scope = "watchlist",
) -> dict[str, Any]:
    """Scan symbols and return mode-filtered ranked results."""
    t0 = time.perf_counter()
    mode_norm: Mode = mode if mode in ("template", "near-high", "ema") else "template"
    scope_norm: Scope = scope if scope in ("watchlist", "all") else "watchlist"
    min_c = max(0, min(8, int(min_criteria)))
    lim = max(1, min(500, int(limit)))

    symbols = _universe_symbols(db, scope_norm)
    series_map = _load_symbol_series(db, symbols)
    ranks = _momentum_ranks(db, list(series_map.keys()))
    bench_6m = _benchmark_6m_pct(db)

    results: list[dict[str, Any]] = []
    skipped = 0
    for sym, series in series_map.items():
        if len(series["closes"]) < SMA_50:
            skipped += 1
            continue
        r1y, rbench = ranks.get(sym, (None, None))
        ev = evaluate_symbol(
            closes=series["closes"],
            highs=series["highs"],
            lows=series["lows"],
            volumes=series["volumes"],
            rank_1y=r1y,
            rank_benchmark=rbench,
            benchmark_6m_pct=bench_6m,
        )
        as_of = series["dates"][-1].isoformat() if series["dates"] else None
        row = {
            "symbol": sym,
            "as_of": as_of,
            "close": ev["close"],
            "criteria_passed": ev["criteria_passed"],
            "criteria_total": ev["criteria_total"],
            "criteria": ev["criteria"],
            "stage": ev["stage"],
            "proximity_bucket": ev["proximity"].get("bucket"),
            "pct_of_high": ev["proximity"].get("pct_of_high"),
            "pct_below_high": ev["proximity"].get("pct_below_high"),
            "days_since_high": ev["proximity"].get("days_since_high"),
            "high_52w": ev["proximity"].get("high_52w"),
            "low_52w": ev["proximity"].get("low_52w"),
            "ema_state": ev["ema"]["state"],
            "ema20": ev["ema"]["ema20"],
            "ema50": ev["ema"]["ema50"],
            "ema100": ev["ema"]["ema100"],
            "ema200": ev["ema"]["ema200"],
            "relvol": ev["volume"]["relvol"],
            "volume_up_day_ratio": ev["volume"]["volume_up_day_ratio"],
            "sma50": ev["sma"].get("sma50"),
            "sma150": ev["sma"].get("sma150"),
            "sma200": ev["sma"].get("sma200"),
            "bars": ev["bars"],
        }
        results.append(row)

    # Mode filters
    if mode_norm == "template":
        filtered = [r for r in results if r["criteria_passed"] >= min_c]
        filtered.sort(
            key=lambda r: (-r["criteria_passed"], -(r["pct_of_high"] or 0), r["symbol"])
        )
    elif mode_norm == "near-high":
        filtered = [r for r in results if (r["pct_of_high"] or 0) >= NEAR_HIGH_MIN_PCT_OF_HIGH]
        filtered.sort(
            key=lambda r: (
                -(r["pct_of_high"] or 0),
                r["days_since_high"] if r["days_since_high"] is not None else 10_000,
                r["symbol"],
            )
        )
    else:  # ema
        pref = {"aligned_bull": 0, "partial_bull": 1, "mixed": 2, "bearish": 3, "insufficient": 4}
        filtered = [r for r in results if r["ema_state"] in ("aligned_bull", "partial_bull")]
        filtered.sort(
            key=lambda r: (
                pref.get(r["ema_state"], 9),
                -(r["relvol"] or 0),
                -(r["criteria_passed"] or 0),
                r["symbol"],
            )
        )

    # Counts by stage / bucket / ema across full evaluated set
    by_stage: dict[str, int] = {STAGE_MET: 0, STAGE_NEAR: 0, STAGE_NOT: 0}
    by_bucket: dict[str, int] = {}
    by_ema: dict[str, int] = {}
    for r in results:
        by_stage[r["stage"]] = by_stage.get(r["stage"], 0) + 1
        b = r["proximity_bucket"] or "unknown"
        by_bucket[b] = by_bucket.get(b, 0) + 1
        e = r["ema_state"] or "unknown"
        by_ema[e] = by_ema.get(e, 0) + 1

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    returned = filtered[:lim]
    return {
        "mode": mode_norm,
        "scope": scope_norm,
        "min_criteria": min_c,
        "limit": lim,
        "universe_count": len(symbols),
        "evaluated": len(results),
        "skipped_short_history": skipped,
        "match_count": len(filtered),
        "returned": len(returned),
        "by_stage": by_stage,
        "by_proximity_bucket": by_bucket,
        "by_ema_state": by_ema,
        "results": returned,
        "rules": RULES,
        "meta": {
            "computed_at": datetime.now(timezone.utc).isoformat(),
            "elapsed_ms": elapsed_ms,
            "advisory_only": True,
            "source": "ohlcv_daily + stock_momentum ranks",
            "note": (
                "Stage-2 template uses SMA DMAs; RS ≥70 uses local momentum ranks "
                "(not IBD). Near-high buckets are Chartink-style proximity scans."
            ),
        },
    }
