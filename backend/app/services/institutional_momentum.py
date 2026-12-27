"""Institutional Accumulation Momentum scoring engine.

Consumes the reconciled shareholding history produced by
`services.shareholding` and turns it into:

- per-bucket scores (FII / DII / promoter / retail) on a 0–100 scale
- a composite institutional score that feeds into the overall momentum engine
- a smoothed score (previous * 0.7 + new * 0.3) for stability
- categorical signals describing the accumulation regime

The engine deliberately considers BOTH the latest quarter-on-quarter change AND
the trailing 4-quarter trend (cumulative delta + persistence streak), so a
stock with sustained multi-quarter FII accumulation is recognised as bullish
even if a single recent quarter shows a small DII trim. This mirrors how
institutional accumulation actually plays out in real names like Clean Science:
FIIs build positions across many quarters, DIIs sometimes book partial profits,
but the long-term ownership trend is the dominant signal.

The trend metrics are persisted as a JSON payload inside the existing
`institutional_momentum.signals_json` column so we don't have to extend the
schema — every consumer (API, tooltip, audit) reads the same canonical
structure.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .market_calendar import current_session_date
from ..models import DeliveryMetric, InstitutionalMomentum, StockMomentum
from .shareholding import QuarterRow, ShareholdingSnapshot, get_shareholding

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Trend metrics over trailing N quarters
# ---------------------------------------------------------------------------


_BUCKET_FIELDS = (
    "promoter_holding",
    "fii_holding",
    "dii_holding",
    "mutual_fund_holding",
    "retail_holding",
    "insurance_holding",
)


@dataclass
class BucketTrend:
    """Trend statistics for a single shareholding bucket."""

    latest_change: Optional[float] = None       # Δ vs previous quarter (pp)
    cumulative_4q: Optional[float] = None       # current holding − holding 4Q ago
    avg_quarterly_change: Optional[float] = None
    pos_streak: int = 0                         # consecutive positive QoQ ending at current
    neg_streak: int = 0
    quarters_observed: int = 0
    direction: str = "flat"                     # "up" / "down" / "flat" / "mixed"


def _compute_bucket_trend(history: list[QuarterRow], field_name: str, *, lookback: int = 4) -> BucketTrend:
    """Compute trend stats from oldest→newest history. `lookback` is in quarters."""
    if not history:
        return BucketTrend()
    values = [getattr(row, field_name, None) for row in history]
    # Only consider the trailing window with at least one numeric anchor on each side.
    window = values[-(lookback + 1):]  # we need lookback+1 points to compute lookback deltas
    numeric_window = [v for v in window if v is not None]
    if len(numeric_window) < 2:
        return BucketTrend()

    current = next((v for v in reversed(window) if v is not None), None)
    earliest = next((v for v in window if v is not None), None)
    cumulative = (current - earliest) if current is not None and earliest is not None else None

    # Per-quarter deltas across the window (skips Nones gracefully).
    deltas: list[float] = []
    last_seen: Optional[float] = None
    for v in window:
        if v is None:
            continue
        if last_seen is not None:
            deltas.append(round(v - last_seen, 4))
        last_seen = v

    latest_change = deltas[-1] if deltas else None
    avg_change = (sum(deltas) / len(deltas)) if deltas else None

    pos_streak = 0
    neg_streak = 0
    for d in reversed(deltas):
        if d > 0.05:
            if neg_streak:
                break
            pos_streak += 1
        elif d < -0.05:
            if pos_streak:
                break
            neg_streak += 1
        else:
            break

    if cumulative is None:
        direction = "flat"
    elif cumulative > 0.5:
        direction = "up"
    elif cumulative < -0.5:
        direction = "down"
    else:
        # Cumulative roughly flat but check whether deltas alternate strongly.
        if any(d > 0.5 for d in deltas) and any(d < -0.5 for d in deltas):
            direction = "mixed"
        else:
            direction = "flat"

    return BucketTrend(
        latest_change=latest_change,
        cumulative_4q=cumulative,
        avg_quarterly_change=avg_change,
        pos_streak=pos_streak,
        neg_streak=neg_streak,
        quarters_observed=len(numeric_window),
        direction=direction,
    )


# ---------------------------------------------------------------------------
# Bucket scoring
# ---------------------------------------------------------------------------


def _score_change_increase_bullish(change: Optional[float]) -> Optional[float]:
    """Latest QoQ score where higher (positive) change == more bullish.

    Used for FII / DII change. Mapping in percentage points:
        > +4   -> 100   "super bullish"
        > +2   ->  85
        > +1   ->  70
        ~  0   ->  55   neutral / drift
        > -1   ->  40
        > -2   ->  25
        else   ->  10
    """
    if change is None:
        return None
    if change >= 4.0:
        return 100.0
    if change >= 2.0:
        return 85.0
    if change >= 1.0:
        return 70.0
    if change >= 0.0:
        return 55.0
    if change >= -1.0:
        return 40.0
    if change >= -2.0:
        return 25.0
    return 10.0


def _score_cumulative_increase_bullish(cumulative_4q: Optional[float]) -> Optional[float]:
    """Trailing-4Q score where bigger cumulative gain == more bullish.

    Calibrated against typical 1-year FII/DII swings on Indian large/mid caps:
    a sustained +5 pp build over a year is materially bullish; +10 pp is rare
    and very strong.
    """
    if cumulative_4q is None:
        return None
    if cumulative_4q >= 8.0:
        return 100.0
    if cumulative_4q >= 5.0:
        return 90.0
    if cumulative_4q >= 3.0:
        return 80.0
    if cumulative_4q >= 1.0:
        return 65.0
    if cumulative_4q >= 0.0:
        return 55.0
    if cumulative_4q >= -1.0:
        return 45.0
    if cumulative_4q >= -3.0:
        return 30.0
    return 15.0


def _score_promoter_change(change: Optional[float]) -> Optional[float]:
    """Promoters: increases bullish, sharp decreases bearish, stable is positive."""
    if change is None:
        return None
    if change >= 1.0:
        return 95.0
    if change >= 0.5:
        return 85.0
    if abs(change) <= 0.5:
        return 70.0  # stable holding == positive signal
    if change >= -1.0:
        return 55.0
    if change >= -2.0:
        return 35.0
    return 10.0


def _score_promoter_cumulative(cumulative_4q: Optional[float]) -> Optional[float]:
    if cumulative_4q is None:
        return None
    if cumulative_4q >= 2.0:
        return 95.0
    if cumulative_4q >= 0.5:
        return 85.0
    if abs(cumulative_4q) <= 1.0:
        return 70.0
    if cumulative_4q >= -2.5:
        return 50.0
    return 20.0


def _score_retail_change(change: Optional[float]) -> Optional[float]:
    """Retail: decreases bullish (institutions accumulating from public)."""
    if change is None:
        return None
    if change <= -2.0:
        return 90.0
    if change <= -0.5:
        return 75.0
    if abs(change) <= 0.5:
        return 55.0
    if change <= 1.0:
        return 40.0
    if change <= 2.0:
        return 25.0
    return 15.0


def _score_retail_cumulative(cumulative_4q: Optional[float]) -> Optional[float]:
    if cumulative_4q is None:
        return None
    if cumulative_4q <= -4.0:
        return 92.0
    if cumulative_4q <= -1.5:
        return 78.0
    if abs(cumulative_4q) <= 1.0:
        return 55.0
    if cumulative_4q <= 3.0:
        return 38.0
    return 18.0


def _persistence_bonus(pos_streak: int, neg_streak: int) -> float:
    """+/− points layered on top of latest+cumulative scoring.

    A 3-quarter run of accumulation should be visibly stronger than a single
    quarter spike, even if magnitudes are similar.
    """
    if pos_streak >= 3:
        return 15.0
    if pos_streak == 2:
        return 8.0
    if neg_streak >= 3:
        return -15.0
    if neg_streak == 2:
        return -7.0
    return 0.0


def _blend_bucket_score(
    *,
    latest_score: Optional[float],
    cumulative_score: Optional[float],
    persistence_pts: float,
) -> Optional[float]:
    """Blend latest + trailing-4Q bucket scores; long-term gets equal weight."""
    if latest_score is None and cumulative_score is None:
        return None
    if latest_score is None:
        base = cumulative_score or 0.0
    elif cumulative_score is None:
        base = latest_score
    else:
        # 45% latest, 45% trailing, 10% persistence-implied through the bonus below.
        base = 0.45 * latest_score + 0.45 * cumulative_score + 0.10 * 50.0
    return max(min(base + persistence_pts, 100.0), 0.0)


# ---------------------------------------------------------------------------
# Signal generation
# ---------------------------------------------------------------------------


@dataclass
class InstitutionalSignals:
    primary: str = "Insufficient Data"
    tags: list[str] = field(default_factory=list)


# Institutional signals that read as "bullish accumulation" to a human and
# therefore must be re-validated against the price tape before they're shown.
# An accumulation signal on a chart that is collapsing 25% in 3 months is the
# textbook "falling knife institutional buyer" trap — we want the UI label to
# tell the user that explicitly instead of looking like a buy idea.
_BULLISH_SIGNALS = {
    "Elite Accumulation Setup",
    "Long-Term Institutional Build-up",
    "Persistent FII Accumulation",
    "Institutional Conviction Setup",
    "Strong Conviction Setup",
    "Institutional Accumulation",
    "Multi-Quarter Smart Money Buying",
    "Smart Money Buying",
}


def _price_context_is_weak(
    *,
    price_rank_3m: Optional[float],
    price_rank_1m: Optional[float],
    return_3m_pct: Optional[float],
    return_6m_pct: Optional[float],
) -> bool:
    """Decide whether the price tape contradicts a bullish accumulation signal.

    Both relative rank AND absolute return are considered: in a bear regime
    every stock can be falling, so rank alone (which is universe-relative) can
    look fine while every chart is broken. We require *either* a deeply weak
    rank *or* a clearly negative 3M/6M absolute return.
    """
    rank_weak = (price_rank_3m is not None and price_rank_3m < 30) or (
        price_rank_1m is not None and price_rank_1m < 25
    )
    abs_weak = (return_3m_pct is not None and return_3m_pct < -10.0) or (
        return_6m_pct is not None and return_6m_pct < -15.0
    )
    return rank_weak and abs_weak


def _generate_signals(
    *,
    fii_trend: BucketTrend,
    dii_trend: BucketTrend,
    promoter_trend: BucketTrend,
    retail_trend: BucketTrend,
    delivery_signal: Optional[str],
    price_rank_3m: Optional[float],
    price_rank_1m: Optional[float],
    return_3m_pct: Optional[float] = None,
    return_6m_pct: Optional[float] = None,
) -> InstitutionalSignals:
    if fii_trend.quarters_observed == 0 and dii_trend.quarters_observed == 0:
        return InstitutionalSignals(primary="Insufficient Data", tags=[])

    fii_latest = fii_trend.latest_change or 0.0
    dii_latest = dii_trend.latest_change or 0.0
    promoter_latest = promoter_trend.latest_change or 0.0
    retail_latest = retail_trend.latest_change or 0.0

    fii_cum = fii_trend.cumulative_4q or 0.0
    dii_cum = dii_trend.cumulative_4q or 0.0
    promoter_cum = promoter_trend.cumulative_4q or 0.0
    retail_cum = retail_trend.cumulative_4q or 0.0

    tags: list[str] = []

    # Persistence-based tags (multi-quarter behaviour)
    if fii_trend.pos_streak >= 3:
        tags.append("Persistent FII Accumulation")
    if dii_trend.pos_streak >= 3:
        tags.append("Persistent DII Accumulation")
    if fii_trend.pos_streak >= 2 or dii_trend.pos_streak >= 2:
        tags.append("Multi-Quarter Smart Money Buying")
    if fii_cum >= 5.0 and dii_cum >= 2.0:
        tags.append("Long-Term Institutional Build-up")
    if fii_cum >= 10.0:
        tags.append("Heavy 1Y FII Accumulation")
    if abs(promoter_cum) <= 1.0 and (fii_cum > 0 or dii_cum > 0):
        tags.append("Promoters Stable + Inst. Buying")
    if promoter_latest >= 0.5:
        tags.append("Promoter Buying")
    if promoter_latest <= -2.0 or promoter_cum <= -3.0:
        tags.append("Promoter Exit Risk")
    if retail_cum <= -3.0:
        tags.append("Retail Exiting (1Y)")
    if fii_latest >= 2.0 or dii_latest >= 2.0:
        tags.append("Smart Money Buying (QoQ)")

    # ── Primary signal: highest-conviction wins. Order matters.

    primary: str
    if (
        fii_latest >= 3.0
        and dii_latest >= 1.0
        and (
            (price_rank_3m is not None and price_rank_3m >= 70.0)
            or (price_rank_1m is not None and price_rank_1m >= 70.0)
            or (delivery_signal in {"Strong Accumulation", "Accumulation"})
        )
    ):
        # Elite setup already requires price confirmation, so it's safe.
        primary = "Elite Accumulation Setup"
    elif fii_cum >= 8.0 and fii_trend.pos_streak >= 2 and abs(promoter_cum) <= 2.0:
        primary = "Long-Term Institutional Build-up"
    elif fii_trend.pos_streak >= 3 and fii_cum >= 3.0:
        primary = "Persistent FII Accumulation"
    elif fii_cum >= 4.0 and abs(promoter_cum) <= 1.5 and retail_cum < 0:
        primary = "Institutional Conviction Setup"
    elif promoter_latest >= 0.5 and fii_latest >= 1.0 and dii_latest >= 1.0:
        primary = "Strong Conviction Setup"
    elif fii_latest > 1.0 and dii_latest > 1.0 and retail_latest < 0:
        primary = "Institutional Accumulation"
    elif fii_latest < -2.0 or fii_cum <= -4.0 or promoter_latest < -2.0:
        primary = "Distribution Risk"
    elif fii_cum < 0 and retail_cum > 1.0:
        primary = "Weak Hands Rally"
    elif fii_trend.pos_streak >= 2 or dii_trend.pos_streak >= 2:
        primary = "Multi-Quarter Smart Money Buying"
    elif fii_latest >= 1.0 or dii_latest >= 1.0:
        primary = "Smart Money Buying"
    elif (
        abs(fii_latest) < 0.5 and abs(dii_latest) < 0.5
        and abs(promoter_latest) < 0.5 and abs(fii_cum) < 1.0
    ):
        primary = "Neutral Holding"
    else:
        primary = "Mixed Signals"

    # ── Price-divergence guard: a bullish accumulation signal printed onto a
    # collapsing chart is the falling-knife trap. We re-label the signal so the
    # UI clearly tells the user the institutional buying is happening *despite*
    # price weakness — and we tag it for downstream consumers.
    if primary in _BULLISH_SIGNALS and primary != "Elite Accumulation Setup":
        if _price_context_is_weak(
            price_rank_3m=price_rank_3m,
            price_rank_1m=price_rank_1m,
            return_3m_pct=return_3m_pct,
            return_6m_pct=return_6m_pct,
        ):
            tags.append("Falling Knife Risk")
            return InstitutionalSignals(
                primary="Inst. Buying vs Price Weakness", tags=tags
            )

    return InstitutionalSignals(primary=primary, tags=tags)


# ---------------------------------------------------------------------------
# Composite scoring
# ---------------------------------------------------------------------------


@dataclass
class InstitutionalScore:
    symbol: str
    quarter: Optional[str] = None
    previous_quarter: Optional[str] = None
    fii_score: Optional[float] = None
    dii_score: Optional[float] = None
    promoter_score: Optional[float] = None
    retail_score: Optional[float] = None
    institutional_score: Optional[float] = None
    smoothed_score: Optional[float] = None
    confidence_score: float = 0.0
    primary_signal: str = "Insufficient Data"
    signal_tags: list[str] = field(default_factory=list)
    fii_trend: BucketTrend = field(default_factory=BucketTrend)
    dii_trend: BucketTrend = field(default_factory=BucketTrend)
    promoter_trend: BucketTrend = field(default_factory=BucketTrend)
    retail_trend: BucketTrend = field(default_factory=BucketTrend)


_BUCKET_WEIGHTS = (
    ("fii_score", 0.40),
    ("dii_score", 0.25),
    ("promoter_score", 0.20),
    ("retail_score", 0.15),
)


def _composite(score: InstitutionalScore) -> Optional[float]:
    factors = [(getattr(score, name), weight) for name, weight in _BUCKET_WEIGHTS]
    used = [(v, w) for v, w in factors if v is not None]
    if not used:
        return None
    total_w = sum(w for _, w in used)
    if total_w <= 0:
        return None
    raw = sum(v * w for v, w in used) / total_w
    return max(min(raw, 100.0), 0.0)


def _pledged_penalty(pledged_pct: Optional[float], pledged_change: Optional[float]) -> float:
    """Cap downward adjustment for high promoter pledge.

    Empirically, promoter pledge above ~50% is associated with downside risk
    (margin calls, financial stress). The penalty is bounded so a high-quality
    name with strong fundamentals isn't pushed into "Bearish" by pledge alone.
    """
    pen = 0.0
    if pledged_pct is not None:
        if pledged_pct >= 75.0:
            pen += 18.0
        elif pledged_pct >= 50.0:
            pen += 12.0
        elif pledged_pct >= 25.0:
            pen += 5.0
    if pledged_change is not None and pledged_change >= 5.0:
        # A sharp QoQ rise in pledge is a worse signal than the absolute level.
        pen += 6.0
    return min(pen, 22.0)


def _long_term_fii_dominance(score: InstitutionalScore) -> Optional[float]:
    """Floor the composite when FII has been accumulating heavily across 1Y.

    Implements the explicit rule: "FII +10 pp over 1Y, DII -1 pp latest quarter
    → still bullish." Without this, a single negative DII quarter could pull
    the composite below ~60 even though the long-term ownership story is
    strongly bullish.
    """
    fii_cum = score.fii_trend.cumulative_4q or 0.0
    fii_streak = score.fii_trend.pos_streak
    if fii_cum >= 10.0:
        floor = 78.0
    elif fii_cum >= 5.0 and fii_streak >= 2:
        floor = 68.0
    elif fii_cum >= 3.0 and fii_streak >= 3:
        floor = 62.0
    else:
        return score.institutional_score
    if score.institutional_score is None:
        return floor
    return max(score.institutional_score, floor)


def _smoothing_base(row: Optional[InstitutionalMomentum]) -> tuple[Optional[float], str]:
    """(score to smooth from, session). The base is the score as it stood before this session."""
    session = current_session_date().isoformat()
    if row is None:
        return None, session
    try:
        stored = json.loads(row.signals_json or "{}").get("smoothing") or {}
    except (ValueError, AttributeError):
        stored = {}
    return (stored.get("base") if stored.get("session") == session else row.smoothed_score), session


def score_institutional(
    db: Session,
    symbols: Iterable[str],
    *,
    snapshots: dict[str, ShareholdingSnapshot] | None = None,
    force_refresh: bool = False,
) -> dict[str, InstitutionalScore]:
    """Compute and persist the institutional accumulation score per symbol.

    Uses BOTH the latest QoQ change and the trailing 4-quarter trend so that
    sustained multi-quarter accumulation dominates short-term noise.
    """
    cleaned = sorted({s.strip().upper() for s in symbols if s and s.strip()})
    if not cleaned:
        return {}

    if snapshots is None:
        snapshots = get_shareholding(db, cleaned, force_refresh=force_refresh)

    momentum_rows = {
        row.symbol: row
        for row in db.scalars(
            select(StockMomentum).where(StockMomentum.symbol.in_(cleaned))
        ).all()
    }
    delivery_rows = {
        row.symbol: row
        for row in db.scalars(
            select(DeliveryMetric).where(DeliveryMetric.symbol.in_(cleaned))
        ).all()
    }
    existing = {
        row.symbol: row
        for row in db.scalars(
            select(InstitutionalMomentum).where(InstitutionalMomentum.symbol.in_(cleaned))
        ).all()
    }

    now = datetime.now(timezone.utc)
    out: dict[str, InstitutionalScore] = {}
    for symbol in cleaned:
        snap = snapshots.get(symbol)
        score = InstitutionalScore(symbol=symbol)
        if snap and snap.history:
            current = snap.current
            previous = snap.previous
            # A quarter from a source that gives no pledge figure does not mean the pledge is gone.
            if current.pledged_pct is None and previous is not None:
                current.pledged_pct = previous.pledged_pct

            # Trailing 4-quarter trend stats per bucket.
            score.fii_trend = _compute_bucket_trend(snap.history, "fii_holding")
            score.dii_trend = _compute_bucket_trend(snap.history, "dii_holding")
            score.promoter_trend = _compute_bucket_trend(snap.history, "promoter_holding")
            score.retail_trend = _compute_bucket_trend(snap.history, "retail_holding")

            # Bucket scores blend latest QoQ + trailing-4Q + persistence bonus.
            score.fii_score = _blend_bucket_score(
                latest_score=_score_change_increase_bullish(score.fii_trend.latest_change),
                cumulative_score=_score_cumulative_increase_bullish(score.fii_trend.cumulative_4q),
                persistence_pts=_persistence_bonus(score.fii_trend.pos_streak, score.fii_trend.neg_streak),
            )
            score.dii_score = _blend_bucket_score(
                latest_score=_score_change_increase_bullish(score.dii_trend.latest_change),
                cumulative_score=_score_cumulative_increase_bullish(score.dii_trend.cumulative_4q),
                persistence_pts=_persistence_bonus(score.dii_trend.pos_streak, score.dii_trend.neg_streak),
            )
            score.promoter_score = _blend_bucket_score(
                latest_score=_score_promoter_change(score.promoter_trend.latest_change),
                cumulative_score=_score_promoter_cumulative(score.promoter_trend.cumulative_4q),
                persistence_pts=_persistence_bonus(score.promoter_trend.pos_streak, score.promoter_trend.neg_streak),
            )
            # For retail the persistence "bonus" is inverted — extended retail
            # exits are bullish for the stock.
            retail_persistence = _persistence_bonus(
                score.retail_trend.neg_streak,  # treat retail-down as positive streak
                score.retail_trend.pos_streak,
            )
            score.retail_score = _blend_bucket_score(
                latest_score=_score_retail_change(score.retail_trend.latest_change),
                cumulative_score=_score_retail_cumulative(score.retail_trend.cumulative_4q),
                persistence_pts=retail_persistence,
            )

            score.institutional_score = _composite(score)
            score.institutional_score = _long_term_fii_dominance(score)
            # Pledged-promoter penalty applied AFTER long-term dominance so a
            # high-pledge name doesn't get inflated by its own FII trend.
            penalty = _pledged_penalty(
                getattr(current, "pledged_pct", None),
                getattr(current, "pledged_change", None),
            )
            if penalty > 0 and score.institutional_score is not None:
                score.institutional_score = max(0.0, score.institutional_score - penalty)
            score.confidence_score = snap.confidence_score
            score.quarter = current.quarter if current else None
            score.previous_quarter = previous.quarter if previous else None

        mrow = momentum_rows.get(symbol)
        # `return_3m` / `return_6m` on StockMomentum are stored as decimals
        # (e.g. -0.23 == -23%); the divergence guard works in *percent*.
        ret_3m_pct = (mrow.return_3m * 100.0) if mrow and mrow.return_3m is not None else None
        ret_6m_pct = (mrow.return_6m * 100.0) if mrow and mrow.return_6m is not None else None
        signals = _generate_signals(
            fii_trend=score.fii_trend,
            dii_trend=score.dii_trend,
            promoter_trend=score.promoter_trend,
            retail_trend=score.retail_trend,
            delivery_signal=(delivery_rows.get(symbol).ai_delivery_signal if symbol in delivery_rows else None),
            price_rank_3m=(mrow.rank_3m if mrow else None),
            price_rank_1m=(mrow.rank_1m if mrow else None),
            return_3m_pct=ret_3m_pct,
            return_6m_pct=ret_6m_pct,
        )

        # Composite-level cap for divergence: even if FII trend is screaming
        # bullish, do not let the institutional contribution to the overall
        # momentum score exceed a moderate level when the chart is in clear
        # downtrend. This prevents accumulation alone from inflating the
        # composite against a falling tape.
        if score.institutional_score is not None and _price_context_is_weak(
            price_rank_3m=(mrow.rank_3m if mrow else None),
            price_rank_1m=(mrow.rank_1m if mrow else None),
            return_3m_pct=ret_3m_pct,
            return_6m_pct=ret_6m_pct,
        ):
            score.institutional_score = min(score.institutional_score, 55.0)
        score.primary_signal = signals.primary
        score.signal_tags = signals.tags

        # One smoothing step per session: recalculating today starts again from the same base.
        previous_smoothed, session = _smoothing_base(existing.get(symbol))
        if score.institutional_score is None:
            score.smoothed_score = previous_smoothed
        elif previous_smoothed is None:
            score.smoothed_score = score.institutional_score
        else:
            score.smoothed_score = round(
                previous_smoothed * 0.7 + score.institutional_score * 0.3, 2
            )

        row = existing.get(symbol)
        if row is None:
            row = InstitutionalMomentum(symbol=symbol)
            db.add(row)
            existing[symbol] = row
        if snap and snap.current is not None:
            current = snap.current
            row.quarter = current.quarter
            row.previous_quarter = score.previous_quarter
            row.promoter_holding = current.promoter_holding
            row.fii_holding = current.fii_holding
            row.dii_holding = current.dii_holding
            row.mutual_fund_holding = current.mutual_fund_holding
            row.retail_holding = current.retail_holding
            row.insurance_holding = current.insurance_holding
            row.pledged_pct = current.pledged_pct
            row.promoter_change = getattr(current, "promoter_change", None)
            row.fii_change = getattr(current, "fii_change", None)
            row.dii_change = getattr(current, "dii_change", None)
            row.mutual_fund_change = getattr(current, "mutual_fund_change", None)
            row.retail_change = getattr(current, "retail_change", None)
            row.pledged_change = getattr(current, "pledged_change", None)
            row.source = snap.source
        row.fii_score = score.fii_score
        row.dii_score = score.dii_score
        row.promoter_score = score.promoter_score
        row.retail_score = score.retail_score
        row.institutional_score = score.institutional_score
        row.smoothed_score = score.smoothed_score
        row.accumulation_signal = score.primary_signal
        # Persist tags + trend payload together so we don't have to add columns
        # to `institutional_momentum`. Backwards-compatible loader below.
        row.signals_json = json.dumps(
            {
                "smoothing": {"session": session, "base": previous_smoothed},
                "tags": score.signal_tags,
                "trend": {
                    "fii": _trend_to_dict(score.fii_trend),
                    "dii": _trend_to_dict(score.dii_trend),
                    "promoter": _trend_to_dict(score.promoter_trend),
                    "retail": _trend_to_dict(score.retail_trend),
                },
            }
        )
        row.confidence_score = score.confidence_score
        row.updated_at = now

        out[symbol] = score
    db.commit()
    return out


def _trend_to_dict(t: BucketTrend) -> dict:
    return {
        "latest_change": t.latest_change,
        "cumulative_4q": t.cumulative_4q,
        "avg_quarterly_change": t.avg_quarterly_change,
        "pos_streak": t.pos_streak,
        "neg_streak": t.neg_streak,
        "quarters_observed": t.quarters_observed,
        "direction": t.direction,
    }


def parse_signals_payload(raw: Optional[str]) -> tuple[list[str], dict]:
    """Backwards-compatible parser for `institutional_momentum.signals_json`.

    Older rows persisted just a list of tags; new rows persist a structured
    object `{tags: [...], trend: {...}}`. Returns `(tags, trend_dict)`.
    """
    if not raw:
        return [], {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return [], {}
    if isinstance(parsed, list):
        return [str(x) for x in parsed], {}
    if isinstance(parsed, dict):
        tags = parsed.get("tags") or []
        trend = parsed.get("trend") or {}
        if not isinstance(tags, list):
            tags = []
        if not isinstance(trend, dict):
            trend = {}
        return [str(t) for t in tags], trend
    return [], {}


def get_institutional_rows(db: Session, symbols: Iterable[str]) -> dict[str, InstitutionalMomentum]:
    cleaned = sorted({s.strip().upper() for s in symbols if s and s.strip()})
    if not cleaned:
        return {}
    return {
        row.symbol: row
        for row in db.scalars(
            select(InstitutionalMomentum).where(InstitutionalMomentum.symbol.in_(cleaned))
        ).all()
    }
