"""Live market regime detector (NIFTY-based, DB-only).

Classifies the current market as Risk-On / Neutral / Risk-Off (aliases:
Bull / Sideways / Correction) from signals already stored in the app DB.
Never calls external APIs. Never mutates basket weights — only suggests an
advisory ``basket_weight_tilt``.

===========================================================================
RULE BOOK (also echoed in API ``rules``)
===========================================================================

NIFTY technicals (from ``index_history_cache`` for ``^NSEI``, daily ranges
merged by date; ``index_cache`` last_price used as current if present):

  price_vs_50dma
    +1  last close > SMA(50)
    -1  last close < SMA(50)
     0  SMA unavailable

  price_vs_200dma
    +1  last close > SMA(200)
    -1  last close < SMA(200)
     0  SMA unavailable

  return_1m  (~21 trading sessions)
    +1  return > +2%
    -1  return < -2%
     0  otherwise / unavailable

  return_3m  (~63 trading sessions)
    +1  return > +5%
    -1  return < -5%
     0  otherwise / unavailable

  drawdown_from_52w_high  (peak of last ≤252 closes)
    +1  drawdown > -5%   (near highs)
    -1  drawdown < -12%  (correction depth)
     0  otherwise / unavailable

Breadth (from ``stock_momentum`` tracked universe):

  pct_ema_aligned   share with ema_alignment ≥ 0.7
  pct_pos_return_1m share with return_1m > 0
  pct_near_52w_high share with rank_52w ≥ 70  (percentile near highs)

  breadth_vote (mean of the three shares when ≥1 available)
    +1  mean ≥ 0.55
    -1  mean ≤ 0.40
     0  otherwise / unavailable

MMI (from ``mmi_cache`` latest non-null value — read-only, no scrape):

  mmi_vote
    +1  value ≥ 70  (Extreme Greed → risk appetite)
    -1  value ≤ 30  (Extreme Fear → risk aversion)
     0  otherwise / unavailable

Regime from sum of available votes (missing signals contribute nothing):

  sum ≥ +2  → Risk-On   (alias Bull)
  sum ≤ -2  → Risk-Off  (alias Correction)
  else      → Neutral   (alias Sideways)

Advisory basket_weight_tilt (does NOT change basket math):

  Risk-On:  aggressive +15%, defensive -10%, equity_multiplier 1.10
  Neutral:  aggressive   0%, defensive   0%, equity_multiplier 1.00
  Risk-Off: aggressive -15%, defensive +20%, equity_multiplier 0.85

Confidence = (# signals with a value) / (# expected signals=7), then
penalised −0.15 when NIFTY history is a blocker (no usable closes).

Staleness (history tip from ``index_history_cache`` only — live ``index_cache``
tip does NOT mask age):

  nifty_age_days = (today − latest_history_bar).days
  stale = nifty_age_days > 3
  when age > 3: confidence −= 0.1 × ceil((age − 3) / 3), floored at 0.2
  when age > 5: data_gaps += "nifty_history_stale_<N>d"
===========================================================================
"""

from __future__ import annotations

import json
import logging
import math
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import IndexCache, IndexHistoryCache, MmiCache, StockMomentum
from .price_math import pct_return, sma

logger = logging.getLogger(__name__)

NIFTY_SYMBOL = "^NSEI"
DAILY_RANGE_KEYS = ("1Y", "6M", "3M", "1M")  # prefer longer history; merge all daily

# Thresholds (documented in module docstring + API rules)
SMA_FAST = 50
SMA_SLOW = 200
RET_1M_BARS = 21
RET_3M_BARS = 63
RET_1M_UP = 0.02
RET_1M_DOWN = -0.02
RET_3M_UP = 0.05
RET_3M_DOWN = -0.05
DD_NEAR_HIGH = -0.05
DD_CORRECTION = -0.12
EMA_ALIGN_MIN = 0.7
RANK_52W_NEAR = 70.0
BREADTH_BULL = 0.55
BREADTH_BEAR = 0.40
MMI_GREED = 70.0
MMI_FEAR = 30.0
VOTE_RISK_ON = 2
VOTE_RISK_OFF = -2

# Staleness: history tip older than this (calendar days) starts a confidence cut.
STALE_AFTER_DAYS = 3
STALE_GAP_AFTER_DAYS = 5
STALE_PENALTY_PER_BLOCK = 0.1
STALE_CONFIDENCE_FLOOR = 0.2

# Expected named signal slots for confidence / gaps (5 NIFTY + breadth + MMI).
SIGNAL_SLOTS = (
    "price_vs_50dma",
    "price_vs_200dma",
    "return_1m",
    "return_3m",
    "drawdown_from_52w_high",
    "breadth",
    "mmi",
)

TILT_BY_REGIME: dict[str, dict[str, Any]] = {
    "Risk-On": {
        "aggressive_basket_tilt_pct": 15.0,
        "defensive_basket_tilt_pct": -10.0,
        "equity_multiplier": 1.10,
        "note": "Advisory only — favour aggressive / equity-heavy baskets; do not auto-rebalance.",
    },
    "Neutral": {
        "aggressive_basket_tilt_pct": 0.0,
        "defensive_basket_tilt_pct": 0.0,
        "equity_multiplier": 1.00,
        "note": "Advisory only — no tilt suggested; keep current basket mix.",
    },
    "Risk-Off": {
        "aggressive_basket_tilt_pct": -15.0,
        "defensive_basket_tilt_pct": 20.0,
        "equity_multiplier": 0.85,
        "note": "Advisory only — favour defensive baskets and lower equity exposure; do not auto-rebalance.",
    },
}

ALIAS = {
    "Risk-On": "Bull",
    "Neutral": "Sideways",
    "Risk-Off": "Correction",
}

RULES_DOC: dict[str, Any] = {
    "nifty_price_vs_50dma": {
        "bull": "close > SMA(50) → vote +1",
        "bear": "close < SMA(50) → vote -1",
    },
    "nifty_price_vs_200dma": {
        "bull": "close > SMA(200) → vote +1",
        "bear": "close < SMA(200) → vote -1",
    },
    "nifty_return_1m": {
        "bull": f"return_1m > {RET_1M_UP:.0%} (~{RET_1M_BARS} sessions) → vote +1",
        "bear": f"return_1m < {RET_1M_DOWN:.0%} → vote -1",
    },
    "nifty_return_3m": {
        "bull": f"return_3m > {RET_3M_UP:.0%} (~{RET_3M_BARS} sessions) → vote +1",
        "bear": f"return_3m < {RET_3M_DOWN:.0%} → vote -1",
    },
    "nifty_drawdown_52w": {
        "bull": f"drawdown from 52w high > {DD_NEAR_HIGH:.0%} → vote +1",
        "bear": f"drawdown from 52w high < {DD_CORRECTION:.0%} → vote -1",
    },
    "breadth": {
        "definition": (
            f"mean of: share(ema_alignment≥{EMA_ALIGN_MIN}), "
            f"share(return_1m>0), share(rank_52w≥{RANK_52W_NEAR})"
        ),
        "bull": f"mean ≥ {BREADTH_BULL} → vote +1",
        "bear": f"mean ≤ {BREADTH_BEAR} → vote -1",
    },
    "mmi": {
        "bull": f"MMI ≥ {MMI_GREED:.0f} (Extreme Greed) → vote +1",
        "bear": f"MMI ≤ {MMI_FEAR:.0f} (Extreme Fear) → vote -1",
        "source": "mmi_cache (DB only; no live scrape)",
    },
    "regime": {
        "Risk-On": f"vote_sum ≥ {VOTE_RISK_ON} (alias Bull)",
        "Risk-Off": f"vote_sum ≤ {VOTE_RISK_OFF} (alias Correction)",
        "Neutral": "otherwise (alias Sideways)",
    },
    "basket_weight_tilt": TILT_BY_REGIME,
    "confidence": (
        "filled_signal_slots / 7, then −0.15 if nifty history blocker; "
        f"additionally when nifty_age_days > {STALE_AFTER_DAYS}: "
        f"−{STALE_PENALTY_PER_BLOCK} per each extra {STALE_AFTER_DAYS} calendar days "
        f"(ceil), floored at {STALE_CONFIDENCE_FLOOR}; "
        f"data_gaps nifty_history_stale_<N>d when age > {STALE_GAP_AFTER_DAYS}"
    ),
    "staleness": {
        "nifty_age_days": "calendar days since latest index_history_cache bar (not live tip)",
        "stale": f"true when nifty_age_days > {STALE_AFTER_DAYS}",
        "penalty": (
            f"age>{STALE_AFTER_DAYS} → −{STALE_PENALTY_PER_BLOCK}×ceil((age−{STALE_AFTER_DAYS})"
            f"/{STALE_AFTER_DAYS}), floor {STALE_CONFIDENCE_FLOOR}"
        ),
        "data_gap": f"nifty_history_stale_<N>d when age > {STALE_GAP_AFTER_DAYS}",
    },
}


def _staleness_penalty(age_days: int) -> float:
    """Confidence deduction for stale NIFTY history tip. 0 when age ≤ 3."""
    if age_days <= STALE_AFTER_DAYS:
        return 0.0
    blocks = math.ceil((age_days - STALE_AFTER_DAYS) / float(STALE_AFTER_DAYS))
    return STALE_PENALTY_PER_BLOCK * blocks


_sma = sma


_pct_return = pct_return


def _drawdown_from_high(closes: list[float], lookback: int = 252) -> Optional[float]:
    if not closes:
        return None
    window = closes[-lookback:] if len(closes) >= lookback else closes
    peak = max(window)
    if peak <= 0:
        return None
    return (closes[-1] - peak) / peak


def _vote_compare(value: Optional[float], *, bull_gt: float, bear_lt: float) -> Optional[int]:
    if value is None:
        return None
    if value > bull_gt:
        return 1
    if value < bear_lt:
        return -1
    return 0


def _load_nifty_closes(
    db: Session,
) -> tuple[list[float], list[str], Optional[date], Optional[date]]:
    """Merge daily ``index_history_cache`` rows for NIFTY. No external fetch.

    Returns (closes ascending, data_gaps, as_of_date, history_tip_date).

    ``history_tip_date`` is the latest bar from cache only (before any live
    ``index_cache`` overlay) — used for staleness / confidence penalties.
    """
    gaps: list[str] = []
    by_date: dict[str, float] = {}
    rows = db.scalars(
        select(IndexHistoryCache).where(
            IndexHistoryCache.symbol == NIFTY_SYMBOL,
            IndexHistoryCache.range_key.in_(DAILY_RANGE_KEYS),
        )
    ).all()
    if not rows:
        gaps.append("nifty_index_history_missing")
        return [], gaps, None, None

    for row in rows:
        try:
            raw = json.loads(row.data_json or "[]")
        except (TypeError, ValueError):
            continue
        if not isinstance(raw, list):
            continue
        for p in raw:
            if not isinstance(p, dict):
                continue
            d = p.get("date")
            c = p.get("close")
            if d is None or c is None:
                continue
            try:
                by_date[str(d)[:10]] = float(c)
            except (TypeError, ValueError):
                continue

    if not by_date:
        gaps.append("nifty_index_history_empty")
        return [], gaps, None, None

    ordered_dates = sorted(by_date.keys())
    closes = [by_date[d] for d in ordered_dates]
    history_tip = date.fromisoformat(ordered_dates[-1])
    as_of = history_tip

    # Prefer live index_cache last_price as tip when present (same symbol).
    tip = db.scalar(select(IndexCache).where(IndexCache.symbol == NIFTY_SYMBOL))
    if tip is not None and tip.last_price is not None and tip.last_price > 0:
        today_key = (
            tip.fetched_at.date().isoformat()
            if isinstance(tip.fetched_at, datetime)
            else ordered_dates[-1]
        )
        # Append/overwrite tip without fabricating a long series.
        if today_key >= ordered_dates[-1]:
            by_date[today_key] = float(tip.last_price)
            ordered_dates = sorted(by_date.keys())
            closes = [by_date[d] for d in ordered_dates]
            as_of = date.fromisoformat(ordered_dates[-1])

    return closes, gaps, as_of, history_tip


def _nifty_signals(closes: list[float]) -> tuple[dict[str, Any], list[str], list[int]]:
    gaps: list[str] = []
    votes: list[int] = []
    signals: dict[str, Any] = {}

    last = closes[-1] if closes else None
    sma50 = _sma(closes, SMA_FAST)
    sma200 = _sma(closes, SMA_SLOW)

    # price vs 50 DMA
    if last is None or sma50 is None:
        gaps.append("price_vs_50dma")
        signals["price_vs_50dma"] = {
            "value": None,
            "sma": sma50,
            "last": last,
            "vote": None,
            "threshold": "close > SMA(50) bull / < bear",
        }
    else:
        rel = (last - sma50) / sma50
        vote = 1 if last > sma50 else (-1 if last < sma50 else 0)
        votes.append(vote)
        signals["price_vs_50dma"] = {
            "value": round(rel, 6),
            "sma": round(sma50, 4),
            "last": round(last, 4),
            "vote": vote,
            "threshold": "close > SMA(50) bull / < bear",
        }

    # price vs 200 DMA
    if last is None or sma200 is None:
        gaps.append("price_vs_200dma")
        signals["price_vs_200dma"] = {
            "value": None,
            "sma": sma200,
            "last": last,
            "vote": None,
            "threshold": "close > SMA(200) bull / < bear",
        }
    else:
        rel = (last - sma200) / sma200
        vote = 1 if last > sma200 else (-1 if last < sma200 else 0)
        votes.append(vote)
        signals["price_vs_200dma"] = {
            "value": round(rel, 6),
            "sma": round(sma200, 4),
            "last": round(last, 4),
            "vote": vote,
            "threshold": "close > SMA(200) bull / < bear",
        }

    r1 = _pct_return(closes, RET_1M_BARS)
    v1 = _vote_compare(r1, bull_gt=RET_1M_UP, bear_lt=RET_1M_DOWN)
    if v1 is None:
        gaps.append("return_1m")
    else:
        votes.append(v1)
    signals["return_1m"] = {
        "value": None if r1 is None else round(r1, 6),
        "vote": v1,
        "threshold": f"> {RET_1M_UP:.0%} bull / < {RET_1M_DOWN:.0%} bear (~{RET_1M_BARS} bars)",
    }

    r3 = _pct_return(closes, RET_3M_BARS)
    v3 = _vote_compare(r3, bull_gt=RET_3M_UP, bear_lt=RET_3M_DOWN)
    if v3 is None:
        gaps.append("return_3m")
    else:
        votes.append(v3)
    signals["return_3m"] = {
        "value": None if r3 is None else round(r3, 6),
        "vote": v3,
        "threshold": f"> {RET_3M_UP:.0%} bull / < {RET_3M_DOWN:.0%} bear (~{RET_3M_BARS} bars)",
    }

    dd = _drawdown_from_high(closes, 252)
    vdd = _vote_compare(dd, bull_gt=DD_NEAR_HIGH, bear_lt=DD_CORRECTION)
    # _vote_compare uses > / < ; for drawdown "near high" means dd > -5% i.e. less negative
    # which matches. Correction dd < -12% matches.
    if vdd is None:
        gaps.append("drawdown_from_52w_high")
    else:
        votes.append(vdd)
    signals["drawdown_from_52w_high"] = {
        "value": None if dd is None else round(dd, 6),
        "vote": vdd,
        "threshold": f"> {DD_NEAR_HIGH:.0%} bull / < {DD_CORRECTION:.0%} bear",
    }

    return signals, gaps, votes


def _breadth_signals(db: Session) -> tuple[dict[str, Any], list[str], list[int]]:
    gaps: list[str] = []
    votes: list[int] = []
    rows = db.scalars(select(StockMomentum)).all()
    n = len(rows)
    if n == 0:
        gaps.append("breadth_stock_momentum_empty")
        return (
            {
                "pct_ema_aligned": None,
                "pct_pos_return_1m": None,
                "pct_near_52w_high": None,
                "universe_size": 0,
                "mean_breadth": None,
                "vote": None,
                "threshold": f"mean≥{BREADTH_BULL} bull / ≤{BREADTH_BEAR} bear",
            },
            gaps,
            votes,
        )

    ema_vals = [r.ema_alignment for r in rows if r.ema_alignment is not None]
    ret_vals = [r.return_1m for r in rows if r.return_1m is not None]
    rank_vals = [r.rank_52w for r in rows if r.rank_52w is not None]

    pct_ema = (
        sum(1 for v in ema_vals if v >= EMA_ALIGN_MIN) / len(ema_vals) if ema_vals else None
    )
    pct_ret = sum(1 for v in ret_vals if v > 0) / len(ret_vals) if ret_vals else None
    pct_hi = (
        sum(1 for v in rank_vals if v >= RANK_52W_NEAR) / len(rank_vals) if rank_vals else None
    )

    parts = [p for p in (pct_ema, pct_ret, pct_hi) if p is not None]
    if not parts:
        gaps.append("breadth")
        mean_b = None
        vote = None
    else:
        mean_b = sum(parts) / len(parts)
        if mean_b >= BREADTH_BULL:
            vote = 1
        elif mean_b <= BREADTH_BEAR:
            vote = -1
        else:
            vote = 0
        votes.append(vote)
        if pct_ema is None:
            gaps.append("breadth_ema_alignment")
        if pct_ret is None:
            gaps.append("breadth_return_1m")
        if pct_hi is None:
            gaps.append("breadth_rank_52w")

    signal = {
        "pct_ema_aligned": None if pct_ema is None else round(pct_ema, 4),
        "pct_pos_return_1m": None if pct_ret is None else round(pct_ret, 4),
        "pct_near_52w_high": None if pct_hi is None else round(pct_hi, 4),
        "universe_size": n,
        "mean_breadth": None if mean_b is None else round(mean_b, 4),
        "vote": vote,
        "threshold": (
            f"ema≥{EMA_ALIGN_MIN}; return_1m>0; rank_52w≥{RANK_52W_NEAR}; "
            f"mean≥{BREADTH_BULL} bull / ≤{BREADTH_BEAR} bear"
        ),
    }
    return {"breadth": signal}, gaps, votes


def _mmi_signals(db: Session) -> tuple[dict[str, Any], list[str], list[int]]:
    gaps: list[str] = []
    votes: list[int] = []
    row = db.scalar(
        select(MmiCache)
        .where(MmiCache.value.isnot(None))
        .order_by(MmiCache.fetched_at.desc())
    )
    if row is None or row.value is None:
        gaps.append("mmi")
        return (
            {
                "mmi": {
                    "value": None,
                    "zone": None,
                    "fetched_at": None,
                    "vote": None,
                    "threshold": f"≥{MMI_GREED:.0f} greed bull / ≤{MMI_FEAR:.0f} fear bear",
                }
            },
            gaps,
            votes,
        )

    value = float(row.value)
    if value >= MMI_GREED:
        vote = 1
    elif value <= MMI_FEAR:
        vote = -1
    else:
        vote = 0
    votes.append(vote)
    fetched = row.fetched_at
    if isinstance(fetched, datetime) and fetched.tzinfo is None:
        fetched = fetched.replace(tzinfo=timezone.utc)
    return (
        {
            "mmi": {
                "value": round(value, 4),
                "zone": row.zone,
                "fetched_at": fetched.isoformat() if fetched else None,
                "vote": vote,
                "threshold": f"≥{MMI_GREED:.0f} greed bull / ≤{MMI_FEAR:.0f} fear bear",
            }
        },
        gaps,
        votes,
    )


def detect_regime(db: Session) -> dict[str, Any]:
    """Compute current market regime. Never raises; degrades via data_gaps."""
    data_gaps: list[str] = []
    blockers: list[str] = []
    all_votes: list[int] = []
    signals: dict[str, Any] = {}
    nifty_as_of: Optional[str] = None
    nifty_bars = 0
    history_tip: Optional[date] = None

    try:
        closes, hist_gaps, as_of, history_tip = _load_nifty_closes(db)
        data_gaps.extend(hist_gaps)
        nifty_bars = len(closes)
        nifty_as_of = as_of.isoformat() if as_of else None

        if not closes:
            blockers.append("nifty_history_unavailable")
            # Still fill empty NIFTY signal shells
            empty_n, empty_gaps, _ = _nifty_signals([])
            signals.update(empty_n)
            data_gaps.extend(g for g in empty_gaps if g not in data_gaps)
        else:
            n_sig, n_gaps, n_votes = _nifty_signals(closes)
            signals.update(n_sig)
            data_gaps.extend(n_gaps)
            all_votes.extend(n_votes)
    except Exception as e:  # noqa: BLE001 — never raise to caller
        logger.warning("regime nifty signals failed: %s", e)
        blockers.append("nifty_history_unavailable")
        data_gaps.append(f"nifty_exception:{type(e).__name__}")

    try:
        b_sig, b_gaps, b_votes = _breadth_signals(db)
        signals.update(b_sig)
        data_gaps.extend(b_gaps)
        all_votes.extend(b_votes)
    except Exception as e:  # noqa: BLE001
        logger.warning("regime breadth failed: %s", e)
        data_gaps.append("breadth")
        signals["breadth"] = {"value": None, "vote": None, "error": type(e).__name__}

    try:
        m_sig, m_gaps, m_votes = _mmi_signals(db)
        signals.update(m_sig)
        data_gaps.extend(m_gaps)
        all_votes.extend(m_votes)
    except Exception as e:  # noqa: BLE001
        logger.warning("regime mmi failed: %s", e)
        data_gaps.append("mmi")
        signals["mmi"] = {"value": None, "vote": None, "error": type(e).__name__}

    vote_sum = sum(all_votes)
    if vote_sum >= VOTE_RISK_ON:
        regime = "Risk-On"
    elif vote_sum <= VOTE_RISK_OFF:
        regime = "Risk-Off"
    else:
        regime = "Neutral"

    # Staleness from history-cache tip only (ignore live index_cache overlay).
    nifty_age_days: Optional[int] = None
    stale = False
    if history_tip is not None:
        nifty_age_days = (date.today() - history_tip).days
        if nifty_age_days < 0:
            nifty_age_days = 0
        stale = nifty_age_days > STALE_AFTER_DAYS
        if nifty_age_days > STALE_GAP_AFTER_DAYS:
            data_gaps.append(f"nifty_history_stale_{nifty_age_days}d")

    # Confidence: fraction of SIGNAL_SLOTS that produced a non-null vote
    filled = 0
    for slot in SIGNAL_SLOTS:
        if slot == "breadth":
            v = (signals.get("breadth") or {}).get("vote")
        elif slot == "mmi":
            v = (signals.get("mmi") or {}).get("vote")
        else:
            v = (signals.get(slot) or {}).get("vote")
        if v is not None:
            filled += 1
    confidence = filled / len(SIGNAL_SLOTS)
    if blockers:
        confidence = max(0.0, confidence - 0.15)
    if nifty_age_days is not None and nifty_age_days > STALE_AFTER_DAYS:
        confidence = max(STALE_CONFIDENCE_FLOOR, confidence - _staleness_penalty(nifty_age_days))
    confidence = round(confidence, 3)

    # Deduplicate gaps while preserving order
    seen: set[str] = set()
    uniq_gaps: list[str] = []
    for g in data_gaps:
        if g not in seen:
            seen.add(g)
            uniq_gaps.append(g)

    return {
        "regime": regime,
        "regime_alias": ALIAS[regime],
        "confidence": confidence,
        "vote_sum": vote_sum,
        "votes_cast": len(all_votes),
        "signals": signals,
        "rules": RULES_DOC,
        "basket_weight_tilt": dict(TILT_BY_REGIME[regime]),
        "data_gaps": uniq_gaps,
        "blockers": blockers,
        "meta": {
            "nifty_symbol": NIFTY_SYMBOL,
            "nifty_bars": nifty_bars,
            "nifty_as_of": nifty_as_of,
            "nifty_age_days": nifty_age_days,
            "stale": stale,
            "computed_at": datetime.now(timezone.utc).isoformat(),
            "advisory_only": True,
        },
    }
