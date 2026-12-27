"""Turnaround / Re-rating Detector — deterministic rule engine (NO AI).

Source framework (``new ideas/turnaround thesis`` master score + financial /
governance / valuation / momentum / risk sections; KPI §12.13 phase/EGR/FRGS
as catalysts). Scores are fully reproducible from stored DB fields.

=============================================================================
RULES & THRESHOLDS (also echoed in API ``rules``)
=============================================================================

Master weight blend (thesis Part 2):
  governance 25% | financial_inflection 20% | special_situation 15%
  valuation 15% | business_relevance 10% | momentum 5% | risk_penalty 10%

Financial inflection (improvement rate > absolute quality):
  margin_inflection     — Δ operating/gross/EBIT margin ≥ +1.0 pp YoY
                          OR snapshot operating_margin ≥ 8% with sales_growth > 0
  earnings_acceleration — profit_growth ≥ sales_growth + 5 pp AND profit_growth ≥ 10%
                          OR revenue YoY acceleration ≥ +5 pp (3 fiscal years)
  operating_leverage    — profit_growth ≥ 1.2 × sales_growth when both > 0
  debt_reduction        — long_term_debt YoY decline ≥ 15% OR Δ(LTD/TA) < 0
                          OR debt_to_equity ≤ 0.5 with falling leverage signal
  ocf_quality           — OCF > 0 AND OCF ≥ net_income (anti-fraud)
  pat_recovery          — NI > 0 current; bonus if prior NI ≤ 0 (loss→profit)

Governance / ownership (highest weight historically):
  promoter_buying       — promoter_change ≥ +0.5 pp QoQ
  institutional_buying  — (fii_change + dii_change) ≥ +0.5 pp OR
                          institutional_score ≥ 60
  pledge_improving      — pledged_change < 0 OR pledged_pct ≤ 5%
  pledge_risk (penalty) — pledged_pct > 30% (−), > 40% (heavy −)

Valuation / price lag (fundamentals ahead of price):
  valuation_undemanding — PE ≤ 25 OR PEG ≤ 1.5 OR egr_label ∈ {strong, healthy}
  price_early           — pct below 52w high ≥ 15% OR rank_52w ≤ 70 (percentile 0–100)
  price_lag             — financial triggers ≥ 2 AND price_early AND
                          return_1y is None or return_1y < profit_growth

Momentum confirmation (low weight — never dominate):
  momentum_confirm      — ema_alignment ≥ 0.7 (0.7=20>50 EMA, 1.0=20>50>200) OR return_3m ≥ 5%
  volume_confirm        — relative_volume ≥ 1.2

Special / catalyst proxies (full event NLP not in DB):
  rerating_phase_early  — phase_label ∈ {weak, emerging, recognition}
                          OR nms_band ∈ {weak, emerging, recognition}
  debt_restructure_proxy— LTD reduced ≥ 30% YoY (Suzlon-style proxy)
  business_relevance    — sector matches theme keywords (power, defence,
                          capital goods, railways, chemicals, healthcare, …)

Risk penalties (subtracted, capped):
  ocf_negative          — OCF < 0 → −20 component
  debt_rising           — LTD YoY increase ≥ 10% → −15
  pledge_risk           — pledged > 40% → −25; > 30% → −12
  late_priced_flag      — nms_band/phase euphoric OR (pct_below_52w < 5 AND PE > 40)
  dilution              — shares outstanding up YoY → −10

Score bands → stage (task vocabulary):
  Late / priced in     — late_priced_flag OR (score ≥ 55 AND pct_below_52w < 5
                          AND PE > 35)
  Re-rating underway   — score ≥ 70 AND momentum confirm AND ≥2 inflection
                          hits AND NOT late
  Confirming           — score ≥ 55 AND ≥ 3 fin/gov triggers AND ≥2 inflection
  Early turnaround     — score ≥ 40 AND ≥ 2 triggers AND ≥1 inflection hit
  No signal            — otherwise (incl. score < 40 / no inflection)

Inflection keys (change/recovery, not absolute quality):
  margin_inflection, earnings_acceleration, operating_leverage, debt_reduction,
  pat_recovery, promoter_buying, institutional_buying, pledge_improving,
  price_lag, debt_restructure_proxy

Price gate (2026-12-21, scanner_rank.gated_turnaround_stage — applied after the stage above):
  price_state Falling (stage 4, or < EMA50 with 1M <= -8 %) → Confirming / Re-rating become
                        "Early turnaround" (fundamentals ahead of price, wait)
  price_state Confirmed (> EMA50 and > EMA220) + Confirming + score >= 65 → "Re-rating underway"
  fundamental_stage keeps the pre-gate stage; trend_3m is attached for the 3M chart.

Confidence:
  High   — ≥ 8 criteria evaluable, statements present, shareholding present
  Medium — ≥ 5 evaluable
  Low    — else

NOT implementable (no local data / NLP): promoter quality reputation,
board/CEO/CFO change, auditor resign/qualified remarks, M&A/demerger/PLI/
order-book/litigation events, earnings-transcript NLP, peer relative PE/PB,
commodity-cycle filter, insider Form filings beyond shareholding deltas.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Holding,
    InstitutionalMomentum,
    OhlcvDaily,
    ShareholdingHistory,
    StockFundamentals,
    StockUnifiedSnapshot,
    WatchlistItem,
)
from ..models_financials import FinancialStatementYear
from .units import normalize_pct
from .symbols import plain_symbol
from app.services.numeric import safe_div, safe_float

logger = logging.getLogger(__name__)

STAGES = (
    "No signal",
    "Early turnaround",
    "Confirming",
    "Re-rating underway",
    "Late / priced in",
)

STAGE_PRIORITY = {
    "Re-rating underway": 0,
    "Confirming": 1,
    "Early turnaround": 2,
    "Late / priced in": 3,
    "No signal": 4,
}

DEFAULT_MIN_SCORE = 60
DEFAULT_LIMIT = 50

# ── Thresholds (single source of truth; mirrored in RULES_DOC) ─────────────
MARGIN_DELTA_PP = 1.0
EARNINGS_ACCEL_GAP_PP = 5.0
MIN_PROFIT_GROWTH_PCT = 10.0
REV_ACCEL_PP = 5.0
OP_LEVERAGE_MULT = 1.2
DEBT_REDUCE_PCT = 15.0
DEBT_RESTRUCTURE_PCT = 30.0
DEBT_RISING_PCT = 10.0
PROMOTER_BUY_PP = 0.5
INST_BUY_PP = 0.5
INST_SCORE_MIN = 60.0
PLEDGE_OK_MAX = 5.0
PLEDGE_WARN = 30.0
PLEDGE_HEAVY = 40.0
PE_CHEAP_MAX = 25.0
PEG_CHEAP_MAX = 1.5
PE_LATE_MIN = 35.0
PE_EUPHORIC = 40.0
PCT_BELOW_52W_EARLY = 15.0
PCT_BELOW_52W_LATE = 5.0
RANK_52W_EARLY = 70.0  # rank_52w is a 0–100 percentile
EMA_ALIGN_CONFIRM = 0.7  # ema_alignment: 1.0 full bull, 0.7 20>50, 0.3 20<50, 0 bear
RET_3M_CONFIRM = 5.0
RVOL_CONFIRM = 1.2
OP_MARGIN_FLOOR = 8.0

POSITIVE_SECTOR_THEMES = (
    "power",
    "capital goods",
    "defence",
    "defense",
    "railway",
    "railways",
    "manufacturing",
    "electronics",
    "energy",
    "renewable",
    "data center",
    "automation",
    "chemical",
    "specialty",
    "healthcare",
    "pharma",
    "infrastructure",
    "engineering",
    "industrials",
    "electrical",
    "semi",
)

WEIGHTS = {
    "governance": 0.25,
    "financial_inflection": 0.20,
    "special_situation": 0.15,
    "valuation": 0.15,
    "business_relevance": 0.10,
    "momentum": 0.05,
    "risk_penalty": 0.10,
}

RULES_DOC: dict[str, Any] = {
    "weights": dict(WEIGHTS),
    "thresholds": {
        "margin_delta_pp": MARGIN_DELTA_PP,
        "earnings_accel_gap_pp": EARNINGS_ACCEL_GAP_PP,
        "min_profit_growth_pct": MIN_PROFIT_GROWTH_PCT,
        "revenue_accel_pp": REV_ACCEL_PP,
        "operating_leverage_mult": OP_LEVERAGE_MULT,
        "debt_reduce_pct": DEBT_REDUCE_PCT,
        "debt_restructure_pct": DEBT_RESTRUCTURE_PCT,
        "debt_rising_pct": DEBT_RISING_PCT,
        "promoter_buy_pp": PROMOTER_BUY_PP,
        "institutional_buy_pp": INST_BUY_PP,
        "institutional_score_min": INST_SCORE_MIN,
        "pledge_ok_max": PLEDGE_OK_MAX,
        "pledge_warn": PLEDGE_WARN,
        "pledge_heavy": PLEDGE_HEAVY,
        "pe_cheap_max": PE_CHEAP_MAX,
        "peg_cheap_max": PEG_CHEAP_MAX,
        "pe_late_min": PE_LATE_MIN,
        "pct_below_52w_early": PCT_BELOW_52W_EARLY,
        "pct_below_52w_late": PCT_BELOW_52W_LATE,
        "rank_52w_early": RANK_52W_EARLY,
        "ema_alignment_confirm": EMA_ALIGN_CONFIRM,
        "return_3m_confirm_pct": RET_3M_CONFIRM,
        "relative_volume_confirm": RVOL_CONFIRM,
        "operating_margin_floor_pct": OP_MARGIN_FLOOR,
    },
    "stages": list(STAGES),
    "stage_logic": {
        "Late / priced in": (
            "late_priced_flag OR (score≥55 AND pct_below_52w<5 AND PE>35)"
        ),
        "Re-rating underway": (
            "score≥70 AND momentum confirm AND ≥2 inflection hits AND NOT late"
        ),
        "Confirming": "score≥55 AND ≥3 fin/gov triggers AND ≥2 inflection hits",
        "Early turnaround": "score≥40 AND ≥2 triggers AND ≥1 inflection hit",
        "No signal": "else / score<40 / no inflection",
    },
    "not_implementable": [
        "promoter_quality_reputation",
        "board_ceo_cfo_change",
        "auditor_resignation_qualified_remarks",
        "ma_demerger_pli_orderbook_litigation_events",
        "earnings_transcript_nlp",
        "peer_relative_valuation",
        "commodity_cycle_filter",
        "insider_form_filings_beyond_shareholding",
    ],
}


def _all_symbols(db: Session) -> list[str]:
    """Watchlist ∪ holdings universe (same as unified_snapshot._all_symbols)."""
    wl = {s.strip().upper() for s in db.scalars(select(WatchlistItem.symbol)).all() if s}
    hl = {h.symbol.strip().upper() for h in db.scalars(select(Holding)).all() if h.symbol}
    return sorted(wl | hl)


def _f(v: Any) -> Optional[float]:
    return safe_float(v, reject_nan=False, reject_inf=False)


_safe_div = safe_div


def _pct_change(cur: Optional[float], prior: Optional[float]) -> Optional[float]:
    if cur is None or prior is None or prior == 0:
        return None
    return (cur - prior) / abs(prior) * 100.0


def _norm_growth(v: Optional[float], source: Optional[str]) -> Optional[float]:
    if v is None:
        return None
    return normalize_pct(v, "sales_growth", source or "unified")


def _norm_margin(v: Optional[float], field: str, source: Optional[str]) -> Optional[float]:
    if v is None:
        return None
    return normalize_pct(v, field, source or "unified")


def _theme_hit(sector: Optional[str]) -> bool:
    if not sector:
        return False
    s = sector.lower()
    return any(t in s for t in POSITIVE_SECTOR_THEMES)


def _crit(
    key: str,
    label: str,
    triggered: bool,
    *,
    evidence: dict[str, Any],
    category: str,
    weight_hint: float = 1.0,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "triggered": triggered,
        "category": category,
        "weight_hint": weight_hint,
        "evidence": evidence,
    }


def _price_vs_52w(
    db: Session, symbol: str, last_price: Optional[float]
) -> dict[str, Optional[float]]:
    """pct_below_52w_high and drawdown from 52w high using ohlcv_daily (~1y)."""
    tip = date.today()
    start = tip - timedelta(days=400)
    rows = list(
        db.execute(
            select(OhlcvDaily)
            .where(
                OhlcvDaily.symbol == symbol,
                OhlcvDaily.trade_date >= start,
            )
            .order_by(OhlcvDaily.trade_date.desc())
            .limit(280)
        ).scalars().all()
    )
    if not rows:
        return {"high_52w": None, "pct_below_52w_high": None, "bars": 0.0}

    highs = [float(r.high) for r in rows if r.high is not None]
    closes = [float(r.close) for r in rows if r.close is not None]
    if not highs:
        return {"high_52w": None, "pct_below_52w_high": None, "bars": float(len(rows))}

    high_52w = max(highs)
    px = last_price
    if px is None and closes:
        px = closes[0]
    pct_below = None
    if px is not None and high_52w > 0:
        pct_below = max(0.0, (high_52w - px) / high_52w * 100.0)
    return {
        "high_52w": round(high_52w, 4),
        "pct_below_52w_high": round(pct_below, 2) if pct_below is not None else None,
        "bars": float(len(rows)),
    }


def _load_statements(db: Session, symbol: str) -> list[FinancialStatementYear]:
    try:
        return list(
            db.execute(
                select(FinancialStatementYear)
                .where(FinancialStatementYear.symbol == symbol)
                .order_by(FinancialStatementYear.fiscal_year.desc())
            ).scalars().all()
        )
    except Exception as exc:  # noqa: BLE001 — table may be absent in empty test DBs
        logger.debug("financial_statement_year read failed for %s: %s", symbol, exc)
        return []


def _statement_metrics(rows: list[FinancialStatementYear]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "fiscal_years": [],
        "gross_margin_delta_pp": None,
        "ebit_margin_delta_pp": None,
        "revenue_yoy_pct": None,
        "revenue_accel_pp": None,
        "ltd_change_pct": None,
        "leverage_delta": None,
        "ocf": None,
        "ni": None,
        "ni_prior": None,
        "shares_diluted": None,
        "gross_margin_increasing": None,
        "leverage_decreasing": None,
        "ocf_positive": None,
        "accruals_ok": None,
    }
    if not rows:
        return out

    ranked = sorted(rows, key=lambda r: int(r.fiscal_year or 0), reverse=True)
    out["fiscal_years"] = [int(r.fiscal_year) for r in ranked[:3]]
    cur = ranked[0]
    prior = ranked[1] if len(ranked) > 1 else None
    older = ranked[2] if len(ranked) > 2 else None

    ni_c = _f(cur.net_income)
    ni_p = _f(prior.net_income) if prior else None
    ocf_c = _f(cur.operating_cash_flow)
    ta_c = _f(cur.total_assets)
    ta_p = _f(prior.total_assets) if prior else None
    ltd_c = _f(cur.long_term_debt)
    ltd_p = _f(prior.long_term_debt) if prior else None
    rev_c = _f(cur.revenue)
    rev_p = _f(prior.revenue) if prior else None
    rev_o = _f(older.revenue) if older else None
    gp_c = _f(cur.gross_profit)
    gp_p = _f(prior.gross_profit) if prior else None
    ebit_c = _f(cur.ebit)
    ebit_p = _f(prior.ebit) if prior else None
    sh_c = _f(cur.shares_outstanding)
    sh_p = _f(prior.shares_outstanding) if prior else None

    out["ocf"] = ocf_c
    out["ni"] = ni_c
    out["ni_prior"] = ni_p
    out["ocf_positive"] = (ocf_c > 0) if ocf_c is not None else None
    out["accruals_ok"] = (ocf_c >= ni_c) if ocf_c is not None and ni_c is not None else None

    gm_c = _safe_div(gp_c, rev_c)
    gm_p = _safe_div(gp_p, rev_p)
    if gm_c is not None and gm_p is not None:
        out["gross_margin_delta_pp"] = round((gm_c - gm_p) * 100.0, 3)
        out["gross_margin_increasing"] = gm_c > gm_p

    em_c = _safe_div(ebit_c, rev_c)
    em_p = _safe_div(ebit_p, rev_p)
    if em_c is not None and em_p is not None:
        out["ebit_margin_delta_pp"] = round((em_c - em_p) * 100.0, 3)

    out["revenue_yoy_pct"] = (
        round(_pct_change(rev_c, rev_p), 3) if _pct_change(rev_c, rev_p) is not None else None
    )
    yoy1 = _pct_change(rev_c, rev_p)
    yoy0 = _pct_change(rev_p, rev_o)
    if yoy1 is not None and yoy0 is not None:
        out["revenue_accel_pp"] = round(yoy1 - yoy0, 3)

    out["ltd_change_pct"] = (
        round(_pct_change(ltd_c, ltd_p), 3) if _pct_change(ltd_c, ltd_p) is not None else None
    )
    lev_c = _safe_div(ltd_c if ltd_c is not None else 0.0, ta_c) if ta_c else None
    lev_p = _safe_div(ltd_p if ltd_p is not None else 0.0, ta_p) if ta_p else None
    if lev_c is not None and lev_p is not None:
        out["leverage_delta"] = round(lev_c - lev_p, 5)
        out["leverage_decreasing"] = lev_c < lev_p

    if sh_c is not None and sh_p is not None:
        out["shares_diluted"] = sh_c > sh_p * 1.01  # >1% share count increase

    return out


def evaluate_symbol(
    db: Session,
    symbol: str,
    *,
    snap: Optional[StockUnifiedSnapshot] = None,
    inst: Optional[InstitutionalMomentum] = None,
    fund: Optional[StockFundamentals] = None,
) -> dict[str, Any]:
    """Score one symbol. Read-only. Never writes."""
    plain = plain_symbol(symbol)
    if snap is None:
        snap = db.get(StockUnifiedSnapshot, plain)
    if inst is None:
        inst = db.get(InstitutionalMomentum, plain)
    if fund is None:
        fund = db.get(StockFundamentals, plain)

    missing: list[str] = []
    criteria: list[dict[str, Any]] = []

    if snap is None:
        missing.append("stock_unified_snapshot")

    # ── Snapshot fields (canonical percent where applicable) ───────────────
    # Snapshot values are already canonical percent (unified_snapshot normalises Screener
    # ratios when it is built) even though fundamentals_source still says "screener".
    # Normalising them again with the Screener ratio rule multiplied them by 100 a second
    # time (e.g. 21.9 % margin -> 2191 %). Only raw StockFundamentals rows use their source.
    src = "unified" if snap is not None else ((fund.source if fund else None) or "stock_fundamentals")
    op_m = _norm_margin(
        snap.operating_margin if snap else (fund.operating_margin if fund else None),
        "operating_margin",
        src,
    )
    npm = _norm_margin(
        snap.net_profit_margin if snap else (fund.net_profit_margin if fund else None),
        "net_profit_margin",
        src,
    )
    sales_g = _norm_growth(
        snap.sales_growth if snap else (fund.sales_growth if fund else None), src
    )
    profit_g = _norm_growth(
        snap.profit_growth if snap else (fund.profit_growth if fund else None), src
    )
    dte = snap.debt_to_equity if snap else (fund.debt_to_equity if fund else None)
    if dte is not None:
        dte = normalize_pct(dte, "debt_to_equity", src)
    pe = _f(snap.pe if snap else (fund.pe if fund else None))
    peg = _f(snap.peg if snap else (fund.peg if fund else None))
    sector = snap.sector if snap else None
    last_price = _f(snap.last_price if snap else None)
    rank_52w = _f(snap.rank_52w if snap else None)
    ema_al = _f(snap.ema_alignment if snap else None)
    ret_3m = _f(snap.return_3m if snap else None)
    ret_1y = _f(snap.return_1y if snap else None)
    rvol = _f(snap.relative_volume if snap else None)
    nms = _f(snap.nms if snap else None)
    nms_band = (snap.nms_band if snap else None) or None
    egr_ratio = _f(snap.egr_ratio if snap else None)
    egr_label = (snap.egr_label if snap else None) or None
    frgs = _f(snap.frgs if snap else None)
    phase_label = (snap.phase_label if snap else None) or None
    risk_label = (snap.risk_label if snap else None) or None

    if op_m is None and npm is None:
        missing.append("margins")
    if sales_g is None and profit_g is None:
        missing.append("growth")
    if pe is None and peg is None and egr_label is None:
        missing.append("valuation")

    # Institutional / shareholding
    prom_chg = _f(inst.promoter_change if inst else None)
    fii_chg = _f(inst.fii_change if inst else None)
    dii_chg = _f(inst.dii_change if inst else None)
    inst_score = _f(inst.institutional_score if inst else None)
    pledged = _f(inst.pledged_pct if inst else None)
    pledged_chg = _f(inst.pledged_change if inst else None)
    prom_hold = _f(
        (inst.promoter_holding if inst else None)
        or (snap.promoter_holding if snap else None)
    )
    if inst is None:
        # Fallback: latest shareholding history row
        try:
            sh = db.execute(
                select(ShareholdingHistory)
                .where(ShareholdingHistory.symbol == plain)
                .order_by(ShareholdingHistory.quarter.desc())
                .limit(1)
            ).scalar_one_or_none()
            if sh:
                prom_chg = prom_chg if prom_chg is not None else _f(sh.promoter_change)
                fii_chg = fii_chg if fii_chg is not None else _f(sh.fii_change)
                dii_chg = dii_chg if dii_chg is not None else _f(sh.dii_change)
                pledged = pledged if pledged is not None else _f(sh.pledged_pct)
                pledged_chg = (
                    pledged_chg if pledged_chg is not None else _f(sh.pledged_change)
                )
                prom_hold = prom_hold if prom_hold is not None else _f(sh.promoter_holding)
            else:
                missing.append("shareholding")
        except Exception:  # noqa: BLE001
            missing.append("shareholding")
    if prom_chg is None and fii_chg is None and dii_chg is None:
        if "shareholding" not in missing:
            missing.append("ownership_changes")

    stmts = _load_statements(db, plain)
    sm = _statement_metrics(stmts)
    if not stmts:
        missing.append("financial_statement_year")

    px52 = _price_vs_52w(db, plain, last_price)
    pct_below = px52.get("pct_below_52w_high")
    if pct_below is None and rank_52w is None:
        missing.append("price_52w")

    # ── Criteria evaluation ────────────────────────────────────────────────
    # Margin inflection
    margin_delta = sm.get("ebit_margin_delta_pp")
    if margin_delta is None:
        margin_delta = sm.get("gross_margin_delta_pp")
    margin_trig = False
    if margin_delta is not None and margin_delta >= MARGIN_DELTA_PP:
        margin_trig = True
    elif op_m is not None and op_m >= OP_MARGIN_FLOOR and sales_g is not None and sales_g > 0:
        margin_trig = True
    elif sm.get("gross_margin_increasing") is True:
        margin_trig = True
    criteria.append(
        _crit(
            "margin_inflection",
            "Margin inflection",
            margin_trig,
            category="financial",
            weight_hint=1.2,
            evidence={
                "operating_margin_pct": op_m,
                "net_profit_margin_pct": npm,
                "ebit_or_gross_margin_delta_pp": margin_delta,
                "gross_margin_increasing": sm.get("gross_margin_increasing"),
            },
        )
    )

    # Earnings acceleration
    earn_trig = False
    if (
        profit_g is not None
        and sales_g is not None
        and profit_g >= sales_g + EARNINGS_ACCEL_GAP_PP
        and profit_g >= MIN_PROFIT_GROWTH_PCT
    ):
        earn_trig = True
    accel = sm.get("revenue_accel_pp")
    if accel is not None and accel >= REV_ACCEL_PP:
        earn_trig = True
    criteria.append(
        _crit(
            "earnings_acceleration",
            "Earnings / revenue acceleration",
            earn_trig,
            category="financial",
            weight_hint=1.2,
            evidence={
                "profit_growth_pct": profit_g,
                "sales_growth_pct": sales_g,
                "revenue_accel_pp": accel,
                "revenue_yoy_pct": sm.get("revenue_yoy_pct"),
            },
        )
    )

    # Operating leverage
    oplev = False
    if (
        profit_g is not None
        and sales_g is not None
        and sales_g > 0
        and profit_g > 0
        and profit_g >= sales_g * OP_LEVERAGE_MULT
    ):
        oplev = True
    criteria.append(
        _crit(
            "operating_leverage",
            "Operating leverage (profit > 1.2× sales growth)",
            oplev,
            category="financial",
            evidence={
                "profit_growth_pct": profit_g,
                "sales_growth_pct": sales_g,
                "mult_required": OP_LEVERAGE_MULT,
            },
        )
    )

    # Debt reduction
    ltd_chg = sm.get("ltd_change_pct")
    debt_trig = False
    if ltd_chg is not None and ltd_chg <= -DEBT_REDUCE_PCT:
        debt_trig = True
    if sm.get("leverage_decreasing") is True:
        debt_trig = True
    if dte is not None and dte <= 0.5 and sm.get("leverage_decreasing") is True:
        debt_trig = True
    criteria.append(
        _crit(
            "debt_reduction",
            f"Debt reduction (≥{DEBT_REDUCE_PCT:.0f}% LTD decline or falling leverage)",
            debt_trig,
            category="financial",
            weight_hint=1.3,
            evidence={
                "ltd_change_pct": ltd_chg,
                "leverage_decreasing": sm.get("leverage_decreasing"),
                "debt_to_equity": dte,
            },
        )
    )

    # OCF quality
    ocf_ok = sm.get("ocf_positive") is True and sm.get("accruals_ok") is not False
    if sm.get("ocf_positive") is True and sm.get("accruals_ok") is True:
        ocf_ok = True
    elif sm.get("ocf_positive") is True and sm.get("accruals_ok") is None:
        ocf_ok = True
    else:
        ocf_ok = False
    criteria.append(
        _crit(
            "ocf_quality",
            "Cash-flow quality (OCF>0, OCF≥PAT when both known)",
            ocf_ok,
            category="financial",
            evidence={
                "ocf": sm.get("ocf"),
                "net_income": sm.get("ni"),
                "ocf_positive": sm.get("ocf_positive"),
                "accruals_ok": sm.get("accruals_ok"),
            },
        )
    )

    # PAT recovery — require inflection (loss→profit) or material NI growth, not merely NI>0
    ni = sm.get("ni")
    ni_p = sm.get("ni_prior")
    loss_to_profit = bool(ni is not None and ni > 0 and ni_p is not None and ni_p <= 0)
    ni_growth = _pct_change(ni, ni_p)
    pat_trig = loss_to_profit or (
        ni is not None and ni > 0 and ni_p is not None and ni_p > 0 and (ni_growth or 0) >= 20.0
    )
    criteria.append(
        _crit(
            "pat_recovery",
            "PAT recovery (loss→profit or NI ≥+20% YoY)",
            pat_trig,
            category="financial",
            weight_hint=1.3,
            evidence={
                "net_income": ni,
                "net_income_prior": ni_p,
                "loss_to_profit": loss_to_profit,
                "ni_growth_pct": round(ni_growth, 2) if ni_growth is not None else None,
            },
        )
    )

    # Promoter buying
    prom_trig = prom_chg is not None and prom_chg >= PROMOTER_BUY_PP
    criteria.append(
        _crit(
            "promoter_buying",
            f"Promoter buying (≥+{PROMOTER_BUY_PP} pp QoQ)",
            prom_trig,
            category="governance",
            weight_hint=1.4,
            evidence={"promoter_change_pp": prom_chg, "promoter_holding_pct": prom_hold},
        )
    )

    # Institutional buying
    inst_delta = None
    if fii_chg is not None or dii_chg is not None:
        inst_delta = (fii_chg or 0.0) + (dii_chg or 0.0)
    inst_trig = False
    if inst_delta is not None and inst_delta >= INST_BUY_PP:
        inst_trig = True
    if inst_score is not None and inst_score >= INST_SCORE_MIN:
        inst_trig = True
    criteria.append(
        _crit(
            "institutional_buying",
            "Institutional buying (FII+DII or score)",
            inst_trig,
            category="governance",
            weight_hint=1.2,
            evidence={
                "fii_change_pp": fii_chg,
                "dii_change_pp": dii_chg,
                "fii_dii_delta_pp": inst_delta,
                "institutional_score": inst_score,
            },
        )
    )

    # Pledge improving — only declining pledge (low-but-static is not a turnaround signal)
    pledge_ok = pledged_chg is not None and pledged_chg < 0
    criteria.append(
        _crit(
            "pledge_improving",
            "Promoter pledge declining QoQ",
            pledge_ok,
            category="governance",
            evidence={"pledged_pct": pledged, "pledged_change_pp": pledged_chg},
        )
    )

    # Valuation undemanding
    egr_ok = (egr_label or "").lower() in {"strong", "healthy"}
    val_trig = False
    if pe is not None and pe > 0 and pe <= PE_CHEAP_MAX:
        val_trig = True
    if peg is not None and peg > 0 and peg <= PEG_CHEAP_MAX:
        val_trig = True
    if egr_ok:
        val_trig = True
    criteria.append(
        _crit(
            "valuation_undemanding",
            f"Valuation undemanding (PE≤{PE_CHEAP_MAX:.0f} / PEG≤{PEG_CHEAP_MAX} / EGR)",
            val_trig,
            category="valuation",
            weight_hint=1.2,
            evidence={
                "pe": pe,
                "peg": peg,
                "egr_label": egr_label,
                "egr_ratio": egr_ratio,
                "frgs": frgs,
            },
        )
    )

    # Price early vs 52w
    price_early = False
    if pct_below is not None and pct_below >= PCT_BELOW_52W_EARLY:
        price_early = True
    if rank_52w is not None and rank_52w <= RANK_52W_EARLY:
        price_early = True
    criteria.append(
        _crit(
            "price_early",
            f"Price still early (≥{PCT_BELOW_52W_EARLY:.0f}% below 52w high or rank≤{RANK_52W_EARLY:.0f})",
            price_early,
            category="valuation",
            weight_hint=1.3,
            evidence={
                "pct_below_52w_high": pct_below,
                "rank_52w": rank_52w,
                "high_52w": px52.get("high_52w"),
                "last_price": last_price,
            },
        )
    )

    # Price lag (fundamentals ahead of price)
    fin_hits_preview = sum(
        1
        for c in criteria
        if c["category"] == "financial" and c["triggered"]
    )
    lag_trig = (
        fin_hits_preview >= 2
        and price_early
        and (ret_1y is None or profit_g is None or ret_1y < profit_g)
    )
    criteria.append(
        _crit(
            "price_lag",
            "Price lagging improving fundamentals",
            lag_trig,
            category="valuation",
            evidence={
                "financial_triggers": fin_hits_preview,
                "price_early": price_early,
                "return_1y_pct": ret_1y,
                "profit_growth_pct": profit_g,
            },
        )
    )

    # Momentum
    mom_trig = False
    if ema_al is not None and ema_al >= EMA_ALIGN_CONFIRM:
        mom_trig = True
    # return_3m may be fraction or percent — treat abs>2 as percent already
    ret_3m_pct = ret_3m
    if ret_3m is not None and abs(ret_3m) <= 1.5:
        ret_3m_pct = ret_3m * 100.0
    if ret_3m_pct is not None and ret_3m_pct >= RET_3M_CONFIRM:
        mom_trig = True
    criteria.append(
        _crit(
            "momentum_confirm",
            "Momentum confirmation (EMA align or +3M return)",
            mom_trig,
            category="momentum",
            evidence={"ema_alignment": ema_al, "return_3m_pct": ret_3m_pct},
        )
    )

    vol_trig = rvol is not None and rvol >= RVOL_CONFIRM
    criteria.append(
        _crit(
            "volume_confirm",
            f"Volume confirmation (rvol≥{RVOL_CONFIRM})",
            vol_trig,
            category="momentum",
            evidence={"relative_volume": rvol},
        )
    )

    # Special / catalyst proxies
    phase_l = (phase_label or "").lower()
    band_l = (nms_band or "").lower()
    early_phase = phase_l in {"weak", "emerging", "recognition"} or band_l in {
        "weak",
        "emerging",
        "recognition",
    }
    criteria.append(
        _crit(
            "rerating_phase_early",
            "Rerating phase still early (NMS/phase)",
            early_phase,
            category="special",
            evidence={
                "phase_label": phase_label,
                "nms_band": nms_band,
                "nms": nms,
                "risk_label": risk_label,
            },
        )
    )

    restructure = ltd_chg is not None and ltd_chg <= -DEBT_RESTRUCTURE_PCT
    criteria.append(
        _crit(
            "debt_restructure_proxy",
            f"Debt restructure proxy (LTD ≤−{DEBT_RESTRUCTURE_PCT:.0f}% YoY)",
            restructure,
            category="special",
            weight_hint=1.5,
            evidence={"ltd_change_pct": ltd_chg},
        )
    )

    theme = _theme_hit(sector)
    criteria.append(
        _crit(
            "business_relevance",
            "Business relevance theme sector",
            theme,
            category="business",
            evidence={"sector": sector},
        )
    )

    # Risk flags (not scored as positive triggers)
    late_flag = False
    if band_l in {"euphoric_risk", "late_momentum"} or phase_l in {
        "euphoric_risk",
        "late_momentum",
        "euphoric",
    }:
        late_flag = True
    if (
        pct_below is not None
        and pct_below < PCT_BELOW_52W_LATE
        and pe is not None
        and pe > PE_EUPHORIC
    ):
        late_flag = True

    pledge_risk = pledged is not None and pledged > PLEDGE_WARN
    debt_rising = ltd_chg is not None and ltd_chg >= DEBT_RISING_PCT
    ocf_neg = sm.get("ocf_positive") is False
    diluted = sm.get("shares_diluted") is True

    criteria.append(
        _crit(
            "late_priced_flag",
            "Late / already priced-in risk flag",
            late_flag,
            category="risk",
            evidence={
                "nms_band": nms_band,
                "phase_label": phase_label,
                "pct_below_52w_high": pct_below,
                "pe": pe,
            },
        )
    )
    criteria.append(
        _crit(
            "pledge_risk",
            f"Elevated promoter pledge (>{PLEDGE_WARN:.0f}%)",
            pledge_risk,
            category="risk",
            evidence={"pledged_pct": pledged},
        )
    )
    criteria.append(
        _crit(
            "debt_rising",
            f"Debt rising (≥{DEBT_RISING_PCT:.0f}% LTD YoY)",
            debt_rising,
            category="risk",
            evidence={"ltd_change_pct": ltd_chg},
        )
    )
    criteria.append(
        _crit(
            "ocf_negative",
            "Negative operating cash flow",
            ocf_neg,
            category="risk",
            evidence={"ocf": sm.get("ocf")},
        )
    )
    criteria.append(
        _crit(
            "dilution",
            "Share dilution YoY",
            diluted,
            category="risk",
            evidence={"shares_diluted": sm.get("shares_diluted")},
        )
    )

    # ── Component scores 0–100 ─────────────────────────────────────────────
    def _cat_score(cat: str, keys: Optional[set[str]] = None) -> float:
        if cat == "risk":
            return 0.0
        items = [c for c in criteria if c["category"] == cat]
        if keys is not None:
            items = [c for c in items if c["key"] in keys]
        if not items:
            return 15.0  # low baseline when category unevaluable
        wsum = 0.0
        score = 0.0
        for c in items:
            w = float(c.get("weight_hint") or 1.0)
            wsum += w
            if c["triggered"]:
                score += 100.0 * w
            else:
                # slight credit only when evidence present but rule not met
                has_ev = any(
                    v is not None and v is not False
                    for v in (c.get("evidence") or {}).values()
                )
                score += (12.0 if has_ev else 5.0) * w
        return max(0.0, min(100.0, score / wsum if wsum else 15.0))

    gov = _cat_score("governance")
    fin = _cat_score("financial")
    special = _cat_score("special")
    val = _cat_score("valuation")
    biz = _cat_score("business")
    mom = _cat_score("momentum")

    # Risk penalty component: 100 = no risk, 0 = max risk
    risk_score = 100.0
    if ocf_neg:
        risk_score -= 20
    if debt_rising:
        risk_score -= 15
    if pledged is not None and pledged > PLEDGE_HEAVY:
        risk_score -= 25
    elif pledge_risk:
        risk_score -= 12
    if late_flag:
        risk_score -= 20
    if diluted:
        risk_score -= 10
    if (risk_label or "").lower() in {"high", "elevated"}:
        risk_score -= 8
    risk_score = max(0.0, min(100.0, risk_score))

    components = {
        "governance": round(gov, 1),
        "financial_inflection": round(fin, 1),
        "special_situation": round(special, 1),
        "valuation": round(val, 1),
        "business_relevance": round(biz, 1),
        "momentum": round(mom, 1),
        "risk_penalty": round(risk_score, 1),
    }

    raw = (
        WEIGHTS["governance"] * gov
        + WEIGHTS["financial_inflection"] * fin
        + WEIGHTS["special_situation"] * special
        + WEIGHTS["valuation"] * val
        + WEIGHTS["business_relevance"] * biz
        + WEIGHTS["momentum"] * mom
        + WEIGHTS["risk_penalty"] * risk_score
    )
    score = int(round(max(0.0, min(100.0, raw))))

    positive = [
        c
        for c in criteria
        if c["triggered"] and c["category"] != "risk"
    ]
    risk_triggered = [c for c in criteria if c["triggered"] and c["category"] == "risk"]
    fin_gov_hits = sum(
        1
        for c in positive
        if c["category"] in {"financial", "governance"}
    )
    # Inflection-style keys (change / recovery) — absolute quality alone is not enough
    inflection_keys = {
        "margin_inflection",
        "earnings_acceleration",
        "operating_leverage",
        "debt_reduction",
        "pat_recovery",
        "promoter_buying",
        "institutional_buying",
        "pledge_improving",
        "price_lag",
        "debt_restructure_proxy",
    }
    inflection_hits = sum(1 for c in positive if c["key"] in inflection_keys)
    any_hits = len(positive)

    # Stage
    stage = "No signal"
    late_stage = late_flag or (
        score >= 55
        and pct_below is not None
        and pct_below < PCT_BELOW_52W_LATE
        and pe is not None
        and pe > PE_LATE_MIN
    )
    if late_stage and (score >= 40 or late_flag):
        stage = "Late / priced in"
    elif score >= 70 and mom_trig and inflection_hits >= 2 and not late_flag:
        stage = "Re-rating underway"
    elif score >= 55 and fin_gov_hits >= 3 and inflection_hits >= 2:
        stage = "Confirming"
    elif score >= 40 and any_hits >= 2 and inflection_hits >= 1:
        stage = "Early turnaround"
    else:
        stage = "No signal"

    # Confidence
    evaluable = 0
    for c in criteria:
        if c["category"] == "risk":
            continue
        ev = c.get("evidence") or {}
        if any(v is not None for v in ev.values() if not isinstance(v, bool)):
            evaluable += 1
        elif any(isinstance(v, bool) for v in ev.values()):
            evaluable += 1
    has_stmt = bool(stmts)
    has_own = inst is not None or prom_chg is not None or fii_chg is not None
    if evaluable >= 8 and has_stmt and has_own:
        confidence = "High"
    elif evaluable >= 5:
        confidence = "Medium"
    else:
        confidence = "Low"

    triggered = [
        {
            "key": c["key"],
            "label": c["label"],
            "category": c["category"],
            "evidence": c["evidence"],
        }
        for c in positive
    ]
    missing_criteria = [
        c["key"]
        for c in criteria
        if c["category"] != "risk"
        and not c["triggered"]
        and not any(
            v is not None
            for v in (c.get("evidence") or {}).values()
            if not isinstance(v, bool)
        )
    ]
    # Also surface data-gap labels
    for g in missing:
        if g not in missing_criteria:
            missing_criteria.append(g)

    return {
        "symbol": plain,
        "stage": stage,
        "score": score,
        "confidence": confidence,
        "components": components,
        "triggered_criteria": triggered,
        "risk_flags": [
            {
                "key": c["key"],
                "label": c["label"],
                "evidence": c["evidence"],
            }
            for c in risk_triggered
        ],
        "missing_criteria": missing_criteria,
        "all_criteria": criteria,
        "sector": sector,
        "last_price": last_price,
        "pe": pe,
        "pct_below_52w_high": pct_below,
        "rank_52w": rank_52w,
        "phase_label": phase_label,
        "nms_band": nms_band,
        "egr_label": egr_label,
        "frgs": frgs,
        "sales_growth_pct": sales_g,
        "profit_growth_pct": profit_g,
        "operating_margin_pct": op_m,
        "debt_to_equity": dte,
        "fiscal_years": sm.get("fiscal_years") or [],
    }


def _price_metrics(db: Session, symbols: list[str]) -> dict[str, Any]:
    """Live price metrics for the price gate + 3M chart (empty on failure → no gating)."""
    try:
        from .momentum import get_watchlist_metrics

        return {m.symbol: m for m in get_watchlist_metrics(db, symbols)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("turnaround price metrics unavailable: %s", type(exc).__name__)
        return {}


def _apply_price_gate(row: dict[str, Any], m: Any) -> dict[str, Any]:
    from . import scanner_rank as sr

    state = sr.turnaround_price_state(m) if m is not None else None
    row["fundamental_stage"] = row.get("stage")
    row["price_state"] = state
    row["stage"] = sr.gated_turnaround_stage(row.get("stage") or "No signal", row.get("score") or 0, state)
    row["trend_3m"] = list(getattr(m, "trend_3m", None) or [])
    row["return_3m_pct"] = getattr(m, "return_3m_pct", None)
    row["return_1m_pct"] = getattr(m, "return_1m_pct", None)
    return row


def scan_turnaround(
    db: Session,
    *,
    symbols: Optional[list[str]] = None,
    min_score: int = DEFAULT_MIN_SCORE,
    limit: int = DEFAULT_LIMIT,
    include_no_signal: bool = False,
) -> dict[str, Any]:
    """Scan watchlist∪holdings (or explicit symbols). Read-only."""
    universe = (
        sorted({s.strip().upper() for s in symbols if s})
        if symbols
        else _all_symbols(db)
    )
    if not universe:
        return {
            "params": {
                "min_score": min_score,
                "limit": limit,
                "symbols": symbols,
            },
            "rules": RULES_DOC,
            "universe_count": 0,
            "candidate_count": 0,
            "returned": 0,
            "by_stage": {s: 0 for s in STAGES},
            "candidates": [],
            "meta": {
                "computed_at": datetime.now(timezone.utc).isoformat(),
                "advisory_only": True,
                "note": "Empty universe — add watchlist or holdings symbols.",
            },
        }

    snaps = {
        r.symbol: r
        for r in db.execute(
            select(StockUnifiedSnapshot).where(StockUnifiedSnapshot.symbol.in_(universe))
        ).scalars().all()
    }
    insts = {
        r.symbol: r
        for r in db.execute(
            select(InstitutionalMomentum).where(InstitutionalMomentum.symbol.in_(universe))
        ).scalars().all()
    }
    funds = {
        r.symbol: r
        for r in db.execute(
            select(StockFundamentals).where(StockFundamentals.symbol.in_(universe))
        ).scalars().all()
    }

    prices = _price_metrics(db, universe)
    results: list[dict[str, Any]] = []
    by_stage = {s: 0 for s in STAGES}
    for sym in universe:
        try:
            row = evaluate_symbol(
                db,
                sym,
                snap=snaps.get(sym),
                inst=insts.get(sym),
                fund=funds.get(sym),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("turnaround evaluate failed for %s: %s", sym, exc)
            continue
        row = _apply_price_gate(row, prices.get(sym))
        st = row.get("stage") or "No signal"
        by_stage[st] = by_stage.get(st, 0) + 1
        if st == "No signal" and not include_no_signal and (row.get("score") or 0) < min_score:
            continue
        if (row.get("score") or 0) < min_score and st == "No signal":
            continue
        if (row.get("score") or 0) < min_score and st not in {
            "Early turnaround",
            "Confirming",
            "Re-rating underway",
            "Late / priced in",
        }:
            continue
        # Keep staged names even if slightly below min_score only when stage != No signal
        if (row.get("score") or 0) < min_score:
            continue
        # Trim heavy all_criteria from list payload
        slim = {k: v for k, v in row.items() if k != "all_criteria"}
        results.append(slim)

    results.sort(
        key=lambda r: (
            STAGE_PRIORITY.get(r.get("stage") or "", 9),
            -(r.get("score") or 0),
            r.get("symbol") or "",
        )
    )
    limited = results[: max(1, limit)]

    return {
        "params": {
            "min_score": min_score,
            "limit": limit,
            "symbols": symbols,
            "universe": "watchlist+holdings" if not symbols else "explicit",
        },
        "rules": RULES_DOC,
        "universe_count": len(universe),
        "candidate_count": len(results),
        "returned": len(limited),
        "by_stage": by_stage,
        "candidates": limited,
        "meta": {
            "computed_at": datetime.now(timezone.utc).isoformat(),
            "advisory_only": True,
            "engine": "turnaround_detector_v1",
            "note": (
                "Rule-based turnaround / re-rating radar. Not advice. "
                "Event NLP and auditor/board catalysts are not in local data."
            ),
        },
    }


def get_turnaround_symbol(db: Session, symbol: str) -> dict[str, Any]:
    """Detail payload for one symbol (includes full criteria list + rules)."""
    row = _apply_price_gate(evaluate_symbol(db, symbol), _price_metrics(db, [symbol]).get(symbol))
    return {
        "rules": RULES_DOC,
        "result": row,
        "meta": {
            "computed_at": datetime.now(timezone.utc).isoformat(),
            "advisory_only": True,
            "engine": "turnaround_detector_v1",
        },
    }
