"""Canon library score — Phase 1 deterministic rule pack (§12.9).

Composite of auditable sub-scores aligned to classic frameworks. No LLM / RAG.
Never raises — missing data → gaps + lower confidence, not exceptions.

===========================================================================
RULE BOOK (also echoed in API ``rules``)
===========================================================================

Weights (sum = 1.0):
  value_quality   0.22   Graham / Buffett-style checklist
  piotroski       0.20   Piotroski F-Score (via quality_scores.get_quality_scores)
  stage_trend     0.22   Weinstein / Minervini stage & trend
  breakout_base   0.18   Breakout / base structure
  growth_momentum 0.18   Existing momentum_score + growth_visibility

Bands (overall 0–100):
  Strong ≥ 75 | Good ≥ 60 | Mixed ≥ 45 | Weak ≥ 25 | Insufficient < 25
  (or overall None → Insufficient)

Value / quality checklist (equal weight among evaluable checks):
  pe_attractive       PE ≤ 15 → 100; ≤ 25 → 70; ≤ 40 → 40; else 15
  pb_attractive       PB ≤ 1.5 → 100; ≤ 3 → 65; ≤ 5 → 35; else 10  (if PB avail)
  earnings_stability  NI YoY growth stdev across ≥3 years (lower better)
  debt_equity         D/E ≤ 0.5 → 100; ≤ 1.0 → 70; ≤ 1.5 → 40; else 10
  current_ratio       CR ≥ 2 → 100; ≥ 1.5 → 80; ≥ 1 → 50; else 15
  roe_quality         ROE ≥ 20 → 100; ≥ 15 → 80; ≥ 10 → 50; else 20
  dividend_record     ≥3 dividend actions in lookback OR yield ≥ 1% → 100;
                      ≥1 action or yield > 0 → 60; else 20 when evaluable

Piotroski: passed/evaluable × 100; channel weight scaled by tests_evaluable/9
(so partial coverage is down-weighted; composite renormalises over channels).

Stage / trend (Weinstein Stage 2 / Minervini trend template):
  price > SMA(150) ≈ 30-week MA
  price > SMA(200)
  SMA(150) > SMA(200)
  SMA(200) slope > 0 over 20 bars
  base tightness: 20-bar (H−L)/mid ≤ 12% → tight

Breakout / base:
  dist_from_52w_high pct (near highs better for breakout setups)
  volume dry-up then expansion (recent 10 vs prior 30; tip 5 vs dry-up)
  range contraction: 10-bar range vs 40-bar range ≤ 0.55

Growth / momentum:
  0.6·momentum_score + 0.4·growth_visibility (reweight when one missing)

Presets (shortlist tags, all that match):
  Graham-style value     value_quality ≥ 70 and PE ≤ 25 (when PE known)
  Quality compounder     piotroski ≥ 70 and ROE ≥ 15
  Stage 2 breakout       stage_trend ≥ 70 and breakout_base ≥ 65
  Weinstein Stage 2      stage_trend ≥ 75 and price>SMA150>SMA200
  Growth momentum        growth_momentum ≥ 70
"""

from __future__ import annotations

import logging
import statistics
from datetime import date, timedelta
from typing import Any, Literal, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    CorporateAction,
    Holding,
    OhlcvDaily,
    StockFundamentals,
    StockUnifiedSnapshot,
    WatchlistItem,
)
from ..models_financials import FinancialStatementYear, ensure_table
from .quality_scores import get_quality_scores
from .unified_snapshot import _all_symbols, get_unified
from .units import normalize_pct
from .symbols import plain_symbol
from .price_math import sma
from app.services.numeric import safe_float

logger = logging.getLogger(__name__)

Scope = Literal["watchlist", "holdings", "all"]

# ── Module constants (echoed as ``rules``) ──────────────────────────────────
WEIGHT_VALUE_QUALITY = 0.22
WEIGHT_PIOTROSKI = 0.20
WEIGHT_STAGE_TREND = 0.22
WEIGHT_BREAKOUT_BASE = 0.18
WEIGHT_GROWTH_MOMENTUM = 0.18

BAND_STRONG = 75.0
BAND_GOOD = 60.0
BAND_MIXED = 45.0
BAND_WEAK = 25.0

SMA_30W = 150  # trading days ≈ 30 weeks
SMA_200 = 200
SLOPE_LOOKBACK = 20
BASE_TIGHT_PCT = 12.0
VOL_DRYUP_RATIO = 0.75
VOL_EXPANSION_RATIO = 1.25
RANGE_CONTRACTION_RATIO = 0.55
DIVIDEND_LOOKBACK_YEARS = 5
MIN_PIOTROSKI_TESTS = 5
OHLCV_MIN_BARS = 60
OHLCV_FETCH_BARS = 320

PRESET_GRAHAM = "Graham-style value"
PRESET_QUALITY = "Quality compounder"
PRESET_STAGE2_BO = "Stage 2 breakout"
PRESET_WEINSTEIN = "Weinstein Stage 2"
PRESET_GROWTH = "Growth momentum"

RULES: dict[str, Any] = {
    "version": "canon_score_v1",
    "phase": 1,
    "weights": {
        "value_quality": WEIGHT_VALUE_QUALITY,
        "piotroski": WEIGHT_PIOTROSKI,
        "stage_trend": WEIGHT_STAGE_TREND,
        "breakout_base": WEIGHT_BREAKOUT_BASE,
        "growth_momentum": WEIGHT_GROWTH_MOMENTUM,
    },
    "bands": {
        "Strong": BAND_STRONG,
        "Good": BAND_GOOD,
        "Mixed": BAND_MIXED,
        "Weak": BAND_WEAK,
    },
    "thresholds": {
        "sma_30w_bars": SMA_30W,
        "sma_200_bars": SMA_200,
        "slope_lookback": SLOPE_LOOKBACK,
        "base_tight_pct": BASE_TIGHT_PCT,
        "vol_dryup_ratio": VOL_DRYUP_RATIO,
        "vol_expansion_ratio": VOL_EXPANSION_RATIO,
        "range_contraction_ratio": RANGE_CONTRACTION_RATIO,
        "dividend_lookback_years": DIVIDEND_LOOKBACK_YEARS,
        "min_piotroski_tests": MIN_PIOTROSKI_TESTS,
        "pe_attractive_full": 15,
        "pe_attractive_partial": 25,
        "pb_attractive_full": 1.5,
        "de_attractive_full": 0.5,
        "roe_attractive_full": 15,
        "current_ratio_full": 1.5,
    },
    "presets": [
        PRESET_GRAHAM,
        PRESET_QUALITY,
        PRESET_STAGE2_BO,
        PRESET_WEINSTEIN,
        PRESET_GROWTH,
    ],
    "disclaimer": (
        "Ideas from literature ≠ endorsement or guaranteed returns. "
        "Deterministic Phase-1 rule pack only — no LLM/RAG."
    ),
}


_plain = plain_symbol


_safe_float = safe_float


def _round(v: Optional[float], nd: int = 2) -> Optional[float]:
    f = _safe_float(v)
    if f is None:
        return None
    return round(f, nd)


def _clamp100(v: Optional[float]) -> Optional[float]:
    f = _safe_float(v)
    if f is None:
        return None
    return max(0.0, min(100.0, f))


_sma = sma


def _band(overall: Optional[float]) -> str:
    if overall is None:
        return "Insufficient"
    if overall >= BAND_STRONG:
        return "Strong"
    if overall >= BAND_GOOD:
        return "Good"
    if overall >= BAND_MIXED:
        return "Mixed"
    if overall >= BAND_WEAK:
        return "Weak"
    return "Insufficient"


def resolve_scope_symbols(db: Session, scope: Scope) -> list[str]:
    scope_n = (scope or "all").strip().lower()
    if scope_n == "watchlist":
        return sorted(
            {_plain(s) for s in db.scalars(select(WatchlistItem.symbol)).all() if s}
        )
    if scope_n == "holdings":
        return sorted(
            {_plain(h.symbol) for h in db.scalars(select(Holding)).all() if h.symbol}
        )
    try:
        return [_plain(s) for s in _all_symbols(db)]
    except Exception:  # noqa: BLE001
        logger.exception("canon_score resolve_scope all failed")
        return []


def _load_ohlcv(db: Session, symbol: str) -> list[tuple[date, float, float, float, float]]:
    """Return ascending (trade_date, open, high, low, close, volume-as-close-tuple).

    Actually returns (date, high, low, close, volume).
    """
    rows = list(
        db.execute(
            select(OhlcvDaily)
            .where(OhlcvDaily.symbol == symbol)
            .order_by(OhlcvDaily.trade_date.desc())
            .limit(OHLCV_FETCH_BARS)
        )
        .scalars()
        .all()
    )
    out: list[tuple[date, float, float, float, float]] = []
    for r in reversed(rows):
        c = _safe_float(r.close if r.close is not None else r.adjusted_close)
        if c is None or c <= 0:
            continue
        h = _safe_float(r.high) or c
        lo = _safe_float(r.low) or c
        vol = _safe_float(r.volume) or 0.0
        out.append((r.trade_date, h, lo, c, vol))
    return out


def _load_fundamentals_bundle(
    db: Session, symbol: str, unified: Optional[StockUnifiedSnapshot]
) -> dict[str, Any]:
    """Pull PE/PB/ROE/D/E/yield from unified → stock_fundamentals fallback."""
    src = None
    pe = roe = de = bv = price = div_yield = profit_growth = None
    if unified is not None:
        # Unified values are canonical percent already; fundamentals_source ("screener")
        # describes the upstream feed, not the stored scale - see turnaround_detector.
        src = "unified"
        pe = _safe_float(unified.pe)
        roe = normalize_pct(_safe_float(unified.roe), "roe", src)
        de = normalize_pct(_safe_float(unified.debt_to_equity), "debt_to_equity", src)
        bv = _safe_float(unified.book_value)
        price = _safe_float(unified.last_price)
        profit_growth = normalize_pct(
            _safe_float(unified.profit_growth), "profit_growth", src
        )

    fund = db.get(StockFundamentals, symbol)
    if fund is not None:
        fsrc = fund.source or "stock_fundamentals"
        if pe is None:
            pe = _safe_float(fund.pe)
            src = src or fsrc
        if roe is None:
            roe = normalize_pct(_safe_float(fund.roe), "roe", fsrc)
        if de is None:
            de = normalize_pct(
                _safe_float(fund.debt_to_equity), "debt_to_equity", fsrc
            )
        if bv is None:
            bv = _safe_float(fund.book_value)
        if div_yield is None:
            div_yield = normalize_pct(
                _safe_float(fund.dividend_yield), "dividend_yield", fsrc
            )
        if profit_growth is None:
            profit_growth = normalize_pct(
                _safe_float(fund.profit_growth), "profit_growth", fsrc
            )

    pb = None
    if price is not None and bv is not None and bv > 0:
        pb = price / bv

    return {
        "pe": pe,
        "pb": pb,
        "roe": roe,
        "debt_to_equity": de,
        "book_value": bv,
        "last_price": price,
        "dividend_yield": div_yield,
        "profit_growth": profit_growth,
        "momentum_score": _safe_float(getattr(unified, "momentum_score", None))
        if unified
        else None,
        "growth_visibility": _safe_float(getattr(unified, "growth_visibility", None))
        if unified
        else None,
        "fundamentals_source": src,
    }


def _current_ratio_from_statements(db: Session, symbol: str) -> Optional[float]:
    try:
        ensure_table(db)
        row = db.execute(
            select(FinancialStatementYear)
            .where(FinancialStatementYear.symbol == symbol)
            .order_by(FinancialStatementYear.fiscal_year.desc())
            .limit(1)
        ).scalar_one_or_none()
        if row is None:
            return None
        ca = _safe_float(row.current_assets)
        cl = _safe_float(row.current_liabilities)
        if ca is None or cl is None or cl == 0:
            return None
        return ca / cl
    except Exception:  # noqa: BLE001
        logger.exception("canon_score current_ratio %s", symbol)
        return None


def _earnings_stability(
    db: Session, symbol: str, profit_growth: Optional[float]
) -> tuple[Optional[float], dict[str, Any], list[str]]:
    """Score 0–100 from NI YoY growth volatility; fallback to single profit_growth."""
    gaps: list[str] = []
    evidence: dict[str, Any] = {}
    try:
        ensure_table(db)
        rows = list(
            db.execute(
                select(FinancialStatementYear)
                .where(FinancialStatementYear.symbol == symbol)
                .order_by(FinancialStatementYear.fiscal_year.asc())
            )
            .scalars()
            .all()
        )
        nis: list[tuple[int, float]] = []
        for r in rows:
            ni = _safe_float(r.net_income)
            fy = int(r.fiscal_year) if r.fiscal_year is not None else None
            if ni is None or fy is None:
                continue
            nis.append((fy, ni))
        evidence["fiscal_years"] = [fy for fy, _ in nis]
        if len(nis) >= 3:
            growths: list[float] = []
            for i in range(1, len(nis)):
                prev = nis[i - 1][1]
                cur = nis[i][1]
                if prev == 0:
                    continue
                growths.append((cur - prev) / abs(prev) * 100.0)
            evidence["ni_yoy_growth_pct"] = [_round(g, 1) for g in growths]
            if len(growths) >= 2:
                stdev = statistics.pstdev(growths)
                evidence["ni_growth_stdev"] = _round(stdev, 2)
                # Lower volatility → higher score; also reward mostly-positive growth
                pos_share = sum(1 for g in growths if g > 0) / len(growths)
                vol_score = max(0.0, min(100.0, 100.0 - stdev * 1.5))
                score = 0.7 * vol_score + 0.3 * (pos_share * 100.0)
                return _clamp100(score), evidence, gaps
        gaps.append("earnings_stability_need_3y_ni")
    except Exception:  # noqa: BLE001
        logger.exception("canon_score earnings_stability %s", symbol)
        gaps.append("earnings_stability_error")

    if profit_growth is not None:
        evidence["profit_growth_proxy"] = _round(profit_growth, 2)
        # Soft proxy: positive growth decent, negative weak
        if profit_growth >= 15:
            return 75.0, evidence, gaps
        if profit_growth >= 5:
            return 55.0, evidence, gaps
        if profit_growth >= 0:
            return 40.0, evidence, gaps
        return 20.0, evidence, gaps
    gaps.append("missing_earnings_stability")
    return None, evidence, gaps


def _dividend_record(
    db: Session, symbol: str, dividend_yield: Optional[float]
) -> tuple[Optional[float], dict[str, Any], list[str]]:
    gaps: list[str] = []
    evidence: dict[str, Any] = {"dividend_yield": _round(dividend_yield, 3)}
    try:
        cutoff = date.today() - timedelta(days=365 * DIVIDEND_LOOKBACK_YEARS)
        actions = list(
            db.execute(
                select(CorporateAction)
                .where(CorporateAction.symbol == symbol)
                .where(CorporateAction.action_date >= cutoff)
            )
            .scalars()
            .all()
        )
        divs = [
            a
            for a in actions
            if (a.action_type or "").strip().lower() in ("dividend", "div", "cash_dividend")
        ]
        evidence["dividend_actions_count"] = len(divs)
        evidence["dividend_lookback_years"] = DIVIDEND_LOOKBACK_YEARS
        if divs:
            evidence["last_dividend_date"] = max(a.action_date for a in divs).isoformat()
            if len(divs) >= 3:
                return 100.0, evidence, gaps
            return 60.0, evidence, gaps
    except Exception:  # noqa: BLE001
        logger.exception("canon_score dividend_record %s", symbol)
        gaps.append("dividend_actions_error")

    if dividend_yield is not None:
        if dividend_yield >= 1.0:
            return 100.0, evidence, gaps
        if dividend_yield > 0:
            return 60.0, evidence, gaps
        return 20.0, evidence, gaps

    gaps.append("missing_dividend_record")
    return None, evidence, gaps


def _score_value_quality(
    db: Session, symbol: str, fund: dict[str, Any]
) -> dict[str, Any]:
    gaps: list[str] = []
    checks: dict[str, Optional[float]] = {}
    evidence: dict[str, Any] = {}

    pe = fund.get("pe")
    evidence["pe"] = _round(pe, 2)
    if pe is not None and pe > 0:
        if pe <= 15:
            checks["pe_attractive"] = 100.0
        elif pe <= 25:
            checks["pe_attractive"] = 70.0
        elif pe <= 40:
            checks["pe_attractive"] = 40.0
        else:
            checks["pe_attractive"] = 15.0
    else:
        gaps.append("missing_pe")

    pb = fund.get("pb")
    evidence["pb"] = _round(pb, 2)
    if pb is not None and pb > 0:
        if pb <= 1.5:
            checks["pb_attractive"] = 100.0
        elif pb <= 3.0:
            checks["pb_attractive"] = 65.0
        elif pb <= 5.0:
            checks["pb_attractive"] = 35.0
        else:
            checks["pb_attractive"] = 10.0
    else:
        gaps.append("missing_pb")

    stab, stab_ev, stab_gaps = _earnings_stability(
        db, symbol, fund.get("profit_growth")
    )
    evidence["earnings_stability"] = stab_ev
    gaps.extend(stab_gaps)
    checks["earnings_stability"] = stab

    de = fund.get("debt_to_equity")
    evidence["debt_to_equity"] = _round(de, 3)
    if de is not None:
        if de <= 0.5:
            checks["debt_equity"] = 100.0
        elif de <= 1.0:
            checks["debt_equity"] = 70.0
        elif de <= 1.5:
            checks["debt_equity"] = 40.0
        else:
            checks["debt_equity"] = 10.0
    else:
        gaps.append("missing_debt_to_equity")

    cr = _current_ratio_from_statements(db, symbol)
    evidence["current_ratio"] = _round(cr, 3)
    if cr is not None:
        if cr >= 2.0:
            checks["current_ratio"] = 100.0
        elif cr >= 1.5:
            checks["current_ratio"] = 80.0
        elif cr >= 1.0:
            checks["current_ratio"] = 50.0
        else:
            checks["current_ratio"] = 15.0
    else:
        gaps.append("missing_current_ratio")

    roe = fund.get("roe")
    evidence["roe"] = _round(roe, 2)
    if roe is not None:
        if roe >= 20:
            checks["roe_quality"] = 100.0
        elif roe >= 15:
            checks["roe_quality"] = 80.0
        elif roe >= 10:
            checks["roe_quality"] = 50.0
        else:
            checks["roe_quality"] = 20.0
    else:
        gaps.append("missing_roe")

    div_score, div_ev, div_gaps = _dividend_record(
        db, symbol, fund.get("dividend_yield")
    )
    evidence["dividend"] = div_ev
    gaps.extend(div_gaps)
    checks["dividend_record"] = div_score

    evaluable = [v for v in checks.values() if v is not None]
    score = _clamp100(sum(evaluable) / len(evaluable)) if evaluable else None
    evidence["checks"] = {k: _round(v, 1) for k, v in checks.items()}
    evidence["checks_evaluable"] = len(evaluable)

    return {
        "key": "value_quality",
        "label": "Value / Quality",
        "framework": "Graham / Buffett",
        "score": _round(score, 1),
        "weight": WEIGHT_VALUE_QUALITY,
        "evidence": evidence,
        "data_gaps": gaps,
    }


def _score_piotroski(db: Session, symbol: str) -> dict[str, Any]:
    """Piotroski via ``get_quality_scores`` (read-only statements).

    Uses ``allow_network=False`` so list scans stay DB-only (no Yahoo I/O).
    """
    gaps: list[str] = []
    evidence: dict[str, Any] = {}
    score: Optional[float] = None
    weight = WEIGHT_PIOTROSKI
    try:
        qs = get_quality_scores(db, symbol, allow_network=False)

        pio = qs.get("piotroski") or {}
        raw = pio.get("score")
        tests_eval = int(pio.get("tests_evaluable") or 0)
        evidence["piotroski_raw"] = raw
        evidence["max_score"] = pio.get("max_score", 9)
        evidence["tests_evaluable"] = tests_eval
        evidence["tests"] = pio.get("tests")
        evidence["fiscal_years_used"] = qs.get("fiscal_years_used")
        for g in qs.get("data_gaps") or []:
            # Skip EV gaps introduced by the disabled Yahoo probe
            if g in ("enterprise_value", "ebitda") or g.startswith("ev_"):
                continue
            if g not in gaps:
                gaps.append(g)
        if raw is not None and tests_eval > 0:
            # Score = share of EVALUABLE tests passed; channel weight is scaled
            # by tests_evaluable/9 (composite renormalises across channels), so a
            # thin 3/9 Piotroski cannot carry the full 20% weight.
            score = (float(raw) / float(tests_eval)) * 100.0
            weight = WEIGHT_PIOTROSKI * min(tests_eval, 9) / 9.0
            if tests_eval < 9:
                gaps.append("piotroski_partial_tests")
            if tests_eval < MIN_PIOTROSKI_TESTS and "piotroski_partial_tests" not in gaps:
                gaps.append("piotroski_partial_tests")
        else:
            gaps.append("missing_piotroski")
    except Exception:  # noqa: BLE001
        logger.exception("canon_score piotroski %s", symbol)
        gaps.append("piotroski_error")

    return {
        "key": "piotroski",
        "label": "Piotroski F-Score",
        "framework": "Piotroski",
        "score": _round(_clamp100(score), 1),
        "weight": weight,
        "evidence": evidence,
        "data_gaps": gaps,
    }


def _score_stage_trend(
    bars: list[tuple[date, float, float, float, float]],
) -> dict[str, Any]:
    gaps: list[str] = []
    evidence: dict[str, Any] = {}
    closes = [b[3] for b in bars]
    if len(closes) < OHLCV_MIN_BARS:
        gaps.append("ohlcv_insufficient_for_stage")
        return {
            "key": "stage_trend",
            "label": "Stage / Trend",
            "framework": "Weinstein / Minervini",
            "score": None,
            "weight": WEIGHT_STAGE_TREND,
            "evidence": evidence,
            "data_gaps": gaps,
        }

    last = closes[-1]
    sma150 = _sma(closes, SMA_30W)
    sma200 = _sma(closes, SMA_200)
    evidence["last_close"] = _round(last, 2)
    evidence["sma_150"] = _round(sma150, 2)
    evidence["sma_200"] = _round(sma200, 2)

    components: list[float] = []

    if sma150 is not None:
        above150 = last > sma150
        evidence["price_above_sma150"] = above150
        components.append(100.0 if above150 else 20.0)
        evidence["pct_above_sma150"] = _round((last / sma150 - 1.0) * 100.0, 2)
    else:
        gaps.append("missing_sma150")

    if sma200 is not None:
        above200 = last > sma200
        evidence["price_above_sma200"] = above200
        components.append(100.0 if above200 else 15.0)
    else:
        gaps.append("missing_sma200")

    if sma150 is not None and sma200 is not None:
        stacked = sma150 > sma200
        evidence["sma150_above_sma200"] = stacked
        components.append(100.0 if stacked else 25.0)
    else:
        gaps.append("missing_ma_stack")

    # SMA200 slope
    if len(closes) >= SMA_200 + SLOPE_LOOKBACK:
        sma_now = _sma(closes, SMA_200)
        sma_prev = _sma(closes[: -SLOPE_LOOKBACK], SMA_200)
        if sma_now is not None and sma_prev is not None and sma_prev != 0:
            slope_pct = (sma_now / sma_prev - 1.0) * 100.0
            evidence["sma200_slope_pct"] = _round(slope_pct, 3)
            components.append(100.0 if slope_pct > 0 else 20.0)
        else:
            gaps.append("missing_sma200_slope")
    else:
        gaps.append("missing_sma200_slope")

    # Base tightness — last 20 bars range vs mid
    window = bars[-20:] if len(bars) >= 20 else bars
    hi = max(b[1] for b in window)
    lo = min(b[2] for b in window)
    mid = (hi + lo) / 2.0 if hi + lo else None
    if mid and mid > 0:
        tight_pct = (hi - lo) / mid * 100.0
        evidence["base_tightness_pct"] = _round(tight_pct, 2)
        if tight_pct <= BASE_TIGHT_PCT:
            components.append(100.0)
        elif tight_pct <= BASE_TIGHT_PCT * 1.5:
            components.append(65.0)
        elif tight_pct <= BASE_TIGHT_PCT * 2.5:
            components.append(40.0)
        else:
            components.append(15.0)
    else:
        gaps.append("missing_base_tightness")

    score = _clamp100(sum(components) / len(components)) if components else None
    evidence["components_evaluable"] = len(components)
    return {
        "key": "stage_trend",
        "label": "Stage / Trend",
        "framework": "Weinstein / Minervini",
        "score": _round(score, 1),
        "weight": WEIGHT_STAGE_TREND,
        "evidence": evidence,
        "data_gaps": gaps,
    }


def _score_breakout_base(
    bars: list[tuple[date, float, float, float, float]],
) -> dict[str, Any]:
    gaps: list[str] = []
    evidence: dict[str, Any] = {}
    if len(bars) < OHLCV_MIN_BARS:
        gaps.append("ohlcv_insufficient_for_breakout")
        return {
            "key": "breakout_base",
            "label": "Breakout / Base",
            "framework": "Breakout / base structure",
            "score": None,
            "weight": WEIGHT_BREAKOUT_BASE,
            "evidence": evidence,
            "data_gaps": gaps,
        }

    closes = [b[3] for b in bars]
    vols = [b[4] for b in bars]
    last = closes[-1]
    look = bars[-252:] if len(bars) >= 252 else bars
    high_52w = max(b[1] for b in look)
    evidence["high_52w"] = _round(high_52w, 2)
    evidence["last_close"] = _round(last, 2)

    components: list[float] = []

    if high_52w > 0:
        dist_pct = (high_52w - last) / high_52w * 100.0  # 0 = at high
        evidence["dist_from_52w_high_pct"] = _round(dist_pct, 2)
        # Near highs (0–5%) or slight extension above (negative) score high
        if dist_pct <= 0:
            components.append(95.0)  # at/above high
        elif dist_pct <= 5:
            components.append(100.0)
        elif dist_pct <= 12:
            components.append(75.0)
        elif dist_pct <= 25:
            components.append(45.0)
        else:
            components.append(15.0)
    else:
        gaps.append("missing_52w_high")

    # Volume dry-up then expansion
    if len(vols) >= 45:
        prior = vols[-40:-10]
        dry = vols[-15:-5]
        tip = vols[-5:]
        avg_prior = sum(prior) / len(prior) if prior else 0
        avg_dry = sum(dry) / len(dry) if dry else 0
        avg_tip = sum(tip) / len(tip) if tip else 0
        evidence["vol_prior_avg"] = _round(avg_prior, 0)
        evidence["vol_dryup_avg"] = _round(avg_dry, 0)
        evidence["vol_tip_avg"] = _round(avg_tip, 0)
        dryup = avg_prior > 0 and avg_dry <= avg_prior * VOL_DRYUP_RATIO
        expand = avg_dry > 0 and avg_tip >= avg_dry * VOL_EXPANSION_RATIO
        evidence["volume_dryup"] = dryup
        evidence["volume_expansion"] = expand
        if dryup and expand:
            components.append(100.0)
        elif dryup or expand:
            components.append(60.0)
        else:
            components.append(30.0)
    else:
        gaps.append("missing_volume_pattern")

    # Range contraction
    if len(bars) >= 40:
        recent = bars[-10:]
        prior_r = bars[-40:-10]
        r_hi = max(b[1] for b in recent)
        r_lo = min(b[2] for b in recent)
        p_hi = max(b[1] for b in prior_r)
        p_lo = min(b[2] for b in prior_r)
        r_range = r_hi - r_lo
        p_range = p_hi - p_lo
        if p_range > 0:
            ratio = r_range / p_range
            evidence["range_contraction_ratio"] = _round(ratio, 3)
            if ratio <= RANGE_CONTRACTION_RATIO:
                components.append(100.0)
            elif ratio <= 0.75:
                components.append(65.0)
            elif ratio <= 1.0:
                components.append(40.0)
            else:
                components.append(20.0)
        else:
            gaps.append("missing_range_contraction")
    else:
        gaps.append("missing_range_contraction")

    score = _clamp100(sum(components) / len(components)) if components else None
    evidence["components_evaluable"] = len(components)
    return {
        "key": "breakout_base",
        "label": "Breakout / Base",
        "framework": "Breakout / base structure",
        "score": _round(score, 1),
        "weight": WEIGHT_BREAKOUT_BASE,
        "evidence": evidence,
        "data_gaps": gaps,
    }


def _score_growth_momentum(fund: dict[str, Any]) -> dict[str, Any]:
    gaps: list[str] = []
    mom = fund.get("momentum_score")
    gv = fund.get("growth_visibility")
    evidence = {
        "momentum_score": _round(mom, 1),
        "growth_visibility": _round(gv, 1),
        "blend": "0.6·momentum + 0.4·growth_visibility",
    }
    parts: list[tuple[float, float]] = []
    if mom is not None:
        parts.append((0.6, float(mom)))
    else:
        gaps.append("missing_momentum_score")
    if gv is not None:
        parts.append((0.4, float(gv)))
    else:
        gaps.append("missing_growth_visibility")

    score: Optional[float] = None
    if parts:
        wsum = sum(w for w, _ in parts)
        score = sum(w * v for w, v in parts) / wsum if wsum else None

    return {
        "key": "growth_momentum",
        "label": "Growth / Momentum",
        "framework": "Momentum + Growth Visibility",
        "score": _round(_clamp100(score), 1),
        "weight": WEIGHT_GROWTH_MOMENTUM,
        "evidence": evidence,
        "data_gaps": gaps,
    }


def _derive_presets(
    sub: dict[str, dict[str, Any]], fund: dict[str, Any]
) -> list[str]:
    tags: list[str] = []
    vq = sub.get("value_quality") or {}
    pio = sub.get("piotroski") or {}
    st = sub.get("stage_trend") or {}
    bo = sub.get("breakout_base") or {}
    gm = sub.get("growth_momentum") or {}

    vq_s = _safe_float(vq.get("score"))
    pe = fund.get("pe")
    if vq_s is not None and vq_s >= 70 and (pe is None or pe <= 25):
        tags.append(PRESET_GRAHAM)

    pio_s = _safe_float(pio.get("score"))
    roe = fund.get("roe")
    if pio_s is not None and pio_s >= 70 and roe is not None and roe >= 15:
        tags.append(PRESET_QUALITY)

    st_s = _safe_float(st.get("score"))
    bo_s = _safe_float(bo.get("score"))
    if st_s is not None and bo_s is not None and st_s >= 70 and bo_s >= 65:
        tags.append(PRESET_STAGE2_BO)

    st_ev = st.get("evidence") or {}
    if (
        st_s is not None
        and st_s >= 75
        and st_ev.get("price_above_sma150")
        and st_ev.get("sma150_above_sma200")
    ):
        tags.append(PRESET_WEINSTEIN)

    gm_s = _safe_float(gm.get("score"))
    if gm_s is not None and gm_s >= 70:
        tags.append(PRESET_GROWTH)

    return tags


def _confidence(sub_scores: list[dict[str, Any]], gaps: list[str]) -> str:
    present = sum(1 for s in sub_scores if s.get("score") is not None)
    if present >= 5 and len(gaps) <= 3:
        return "High"
    if present >= 3:
        return "Medium"
    return "Low"


def compute_canon_score(db: Session, symbol: str) -> dict[str, Any]:
    """Compute Phase-1 canon library score for one symbol. Never raises."""
    plain = _plain(symbol)
    empty = {
        "symbol": plain,
        "overall": None,
        "band": "Insufficient",
        "sub_scores": [],
        "presets": [],
        "data_gaps": ["compute_failed"],
        "confidence": "Low",
        "rules": RULES,
    }
    try:
        unified = get_unified(db, plain)
        fund = _load_fundamentals_bundle(db, plain, unified)
        bars = _load_ohlcv(db, plain)

        vq = _score_value_quality(db, plain, fund)
        pio = _score_piotroski(db, plain)
        st = _score_stage_trend(bars)
        bo = _score_breakout_base(bars)
        gm = _score_growth_momentum(fund)

        subs = [vq, pio, st, bo, gm]
        by_key = {s["key"]: s for s in subs}

        weighted: list[tuple[float, float]] = []
        for s in subs:
            sc = _safe_float(s.get("score"))
            w = float(s.get("weight") or 0)
            if sc is not None and w > 0:
                weighted.append((w, sc))

        overall: Optional[float] = None
        if weighted:
            wsum = sum(w for w, _ in weighted)
            overall = sum(w * v for w, v in weighted) / wsum if wsum else None
            overall = _clamp100(overall)

        gaps: list[str] = []
        for s in subs:
            for g in s.get("data_gaps") or []:
                if g not in gaps:
                    gaps.append(g)

        presets = _derive_presets(by_key, fund)
        # Strip per-sub data_gaps from public sub_scores (keep top-level)
        public_subs = []
        for s in subs:
            public_subs.append(
                {
                    "key": s["key"],
                    "label": s["label"],
                    "framework": s["framework"],
                    "score": s["score"],
                    "weight": s["weight"],
                    "evidence": s.get("evidence") or {},
                }
            )

        return {
            "symbol": plain,
            "overall": _round(overall, 1),
            "band": _band(overall),
            "sub_scores": public_subs,
            "presets": presets,
            "data_gaps": gaps,
            "confidence": _confidence(public_subs, gaps),
            "rules": RULES,
        }
    except Exception:  # noqa: BLE001
        logger.exception("canon_score compute failed for %s", plain)
        return empty


def list_canon_scores(
    db: Session,
    *,
    scope: Scope = "watchlist",
    preset: Optional[str] = None,
    min_score: Optional[float] = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Batch canon scores for a scope. Never raises."""
    try:
        scope_n: Scope = scope if scope in ("watchlist", "holdings", "all") else "watchlist"
        limit_n = max(1, min(int(limit or 50), 500))
        min_s = _safe_float(min_score)
        preset_n = (preset or "").strip() or None

        symbols = resolve_scope_symbols(db, scope_n)
        items: list[dict[str, Any]] = []
        for sym in symbols:
            row = compute_canon_score(db, sym)
            ov = _safe_float(row.get("overall"))
            if min_s is not None:
                if ov is None or ov < min_s:
                    continue
            if preset_n:
                tags = row.get("presets") or []
                if preset_n not in tags and not any(
                    preset_n.lower() in str(t).lower() for t in tags
                ):
                    continue
            items.append(
                {
                    "symbol": row["symbol"],
                    "overall": row.get("overall"),
                    "band": row.get("band"),
                    "presets": row.get("presets") or [],
                    "confidence": row.get("confidence"),
                    "sub_scores": [
                        {
                            "key": s.get("key"),
                            "score": s.get("score"),
                            "framework": s.get("framework"),
                        }
                        for s in (row.get("sub_scores") or [])
                    ],
                }
            )

        items.sort(
            key=lambda r: (
                r.get("overall") is not None,
                r.get("overall") if r.get("overall") is not None else -1,
            ),
            reverse=True,
        )
        truncated = items[:limit_n]
        return {
            "scope": scope_n,
            "preset": preset_n,
            "min_score": min_s,
            "limit": limit_n,
            "count": len(truncated),
            "total_scanned": len(symbols),
            "items": truncated,
            "rules": RULES,
        }
    except Exception:  # noqa: BLE001
        logger.exception("canon_score list failed")
        return {
            "scope": scope,
            "preset": preset,
            "min_score": min_score,
            "limit": limit,
            "count": 0,
            "total_scanned": 0,
            "items": [],
            "rules": RULES,
            "data_gaps": ["list_failed"],
        }
