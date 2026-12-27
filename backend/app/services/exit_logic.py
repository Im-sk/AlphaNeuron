"""Exit Logic / Thesis-break framework (Portfolio Intelligence Engine §21).

Never triggers EXIT from a single bad quarter. Requires MULTIPLE independent
signals; structural deterioration must be present for ``Approaching Exit``.

===========================================================================
RULE BOOK (also echoed in API ``rules``)
===========================================================================

Exit states (per holding):
  Healthy           0–1 triggered signals
  Watch             exactly 2 triggered signals
  Approaching Exit  ≥3 triggered signals AND ≥1 structural signal

Structural signals (count toward the structural requirement):
  structural_growth_deterioration
  repeated_earnings_misses
  margin_collapse
  balance_sheet_deterioration
  persistent_negative_cash_conversion

Situational (non-structural) signals:
  governance_concern
  better_replacement
  phase_late_cycle_risk

Signal thresholds
-----------------
structural_growth_deterioration (structural)
  • portfolio_score_snapshots growth_visibility history (≥3 points):
      oldest→newest drop ≥ 8 pts  OR  first-half mean − last-half mean ≥ 8
  • AND/OR current sales_growth or profit_growth ≤ 0 (negative)
    or both decelerated to < 2% (soft deceleration when history sparse)
  Severity: high if GV drop ≥ 15 or growth ≤ −5; else medium

repeated_earnings_misses (structural)
  • Fed from cached quarterly statements (financial_statement_quarter, refreshed weekly for
    holdings): YoY net-income growth per quarter, last up to 3 points. Fires (medium) when it
    declined across ≥2 consecutive quarters AND the latest is negative. Quarters whose
    year-ago profit was ≤0 are skipped. Without quarterly rows it is listed under
    signals_unavailable.
  • NEVER derived from the GV series (would double-count the evidence already
    used by structural_growth_deterioration).

GV history policy: filtered by account_scope and clipped to snapshots on/after the
latest SCORE_RECALIBRATION_BOUNDARIES date; <2 such snapshots → GV signal listed
under signals_unavailable as ``insufficient_post_recalibration_history``.

margin_collapse (structural)
  • Requires a prior operating_margin or net_profit_margin observation
    (historical row). Drop ≥ 3 percentage points vs prior → trigger.
  • Without prior history → signals_unavailable (absolute low margin alone
    does NOT fire — one print is not a collapse)

balance_sheet_deterioration (structural)
  • debt_to_equity normalized: if raw > 10 treat as percent → /100
  • Trigger when normalized D/E ≥ 1.5 (elevated) or ≥ 2.5 (severe→high)
  • Rising D/E requires prior observation; without prior only absolute fires

persistent_negative_cash_conversion (structural)
  • Requires CFO and PAT fields. Not present in current schema → always
    listed under signals_unavailable

governance_concern (situational)
  • institutional_momentum.pledged_pct ≥ 25  OR  pledged_change ≥ 5
  • OR promoter_change ≤ −1.0 pp (material promoter holding decline)
  Severity: high if pledged ≥ 50 or promoter_change ≤ −3; else medium

better_replacement (situational)
  • Holding appears in compute_replacement_queue(...) with gap_to_median > 10
  • Queue built read-only from HoldingThesisState + weights (no optimizer write)

phase_late_cycle_risk (situational)
  • stock_unified_snapshot.phase_label in {Euphoric, Post-Mania}
    AND risk_label == High

Always-unavailable candidate signals (no data source):
  order_book_deterioration, major_customer_loss, management_guidance_cuts,
  long_term_tam_deterioration, competitive_advantage_erosion

Confidence
----------
  base = (# evaluable signals with data) / (# candidate signal types = 8)
  −0.1 when any structural signal used a soft proxy
  floored at 0.15

Never raise — missing tables/rows degrade to Healthy + data_gaps.
===========================================================================
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Holding,
    HoldingThesisState,
    InstitutionalMomentum,
    PortfolioOptimizerSettings,
    PortfolioScoreSnapshot,
    ScreenerCache,
    StockFundamentals,
    StockUnifiedSnapshot,
)
from ..schemas.common import PortfolioOptimizerHoldingScore
from .portfolio import _resolve_account_ids
from .portfolio_optimizer import _default_target_holdings, compute_replacement_queue
from .units import normalize_pct
from .symbols import plain_symbol

logger = logging.getLogger(__name__)

# ── Scoring-version boundaries ───────────────────────────────────────────────
# GV trend checks use only snapshots on/after the latest boundary (list + history of changes: pie_config.py).
from .pie_config import SCORE_RECALIBRATION_BOUNDARIES  # noqa: E402 - tests patch it on this module
MIN_POST_BOUNDARY_GV_SNAPSHOTS = 2
GV_UNAVAILABLE_REASON = "insufficient_post_recalibration_history"

RULES: dict[str, Any] = {
    "never_exit_on_one_quarter": True,
    "states": {
        "Healthy": "0–1 triggered signals",
        "Watch": "exactly 2 triggered signals",
        "Approaching Exit": "≥3 triggered signals AND ≥1 structural",
    },
    "signals_required": {
        "Approaching Exit": {
            "min_signals": 3,
            "min_structural": 1,
        },
        "Watch": {"min_signals": 2},
        "Healthy": {"max_signals": 1},
    },
    "structural_signals": [
        "structural_growth_deterioration",
        "repeated_earnings_misses",
        "margin_collapse",
        "balance_sheet_deterioration",
        "persistent_negative_cash_conversion",
    ],
    "thresholds": {
        "gv_drop_pts": 8,
        "gv_drop_high_pts": 15,
        "growth_negative": 0.0,
        "growth_soft_decel_pct": 2.0,
        "margin_drop_pp": 3.0,
        "debt_to_equity_elevated": 1.5,
        "debt_to_equity_severe": 2.5,
        "pledged_pct": 25.0,
        "pledged_pct_high": 50.0,
        "pledged_change_pp": 5.0,
        "promoter_decline_pp": -1.0,
        "promoter_decline_high_pp": -3.0,
        "replacement_gap_to_median": 10.0,
        "late_cycle_phases": ["Euphoric", "Post-Mania"],
        "late_cycle_risk": "High",
    },
    "score_recalibration_boundaries": [d.isoformat() for d in SCORE_RECALIBRATION_BOUNDARIES],
    "gv_history_policy": (
        "GV history is filtered by account_scope and clipped to snapshots on/after "
        f"the latest recalibration boundary; <{MIN_POST_BOUNDARY_GV_SNAPSHOTS} such "
        f"snapshots → GV signal unavailable ({GV_UNAVAILABLE_REASON})"
    ),
    "independence": (
        "repeated_earnings_misses never reuses the GV series; it needs an independent "
        "profit_growth/margin/earnings history"
    ),
    "display": "Why this is approaching EXIT — never bare SELL",
}

_ALWAYS_UNAVAILABLE = [
    "order_book_deterioration",
    "major_customer_loss",
    "management_guidance_cuts",
    "long_term_tam_deterioration",
    "competitive_advantage_erosion",
]

_STRUCTURAL = set(RULES["structural_signals"])

# Candidate signal types we attempt to evaluate (8)
_CANDIDATE_NAMES = [
    "structural_growth_deterioration",
    "repeated_earnings_misses",
    "margin_collapse",
    "balance_sheet_deterioration",
    "persistent_negative_cash_conversion",
    "governance_concern",
    "better_replacement",
    "phase_late_cycle_risk",
]


_plain = plain_symbol


def _signal(
    name: str,
    severity: str,
    evidence: dict[str, Any],
    why: str,
    *,
    structural: bool | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "severity": severity,
        "structural": bool(_STRUCTURAL.__contains__(name) if structural is None else structural),
        "evidence": evidence,
        "why": why,
    }


def _account_scope(accounts_param: Optional[str]) -> str:
    """Mirror of portfolio_optimizer._account_scope (how snapshots are keyed)."""
    return (accounts_param or "all").strip().lower() or "all"


def _latest_boundary() -> Optional[date]:
    return max(SCORE_RECALIBRATION_BOUNDARIES) if SCORE_RECALIBRATION_BOUNDARIES else None


def _gv_history(
    db: Session,
    symbol: str,
    account_scope: str = "all",
    *,
    clip_to_boundary: bool = True,
) -> list[tuple[str, float]]:
    """GV history for one symbol in one account scope.

    With ``clip_to_boundary`` only snapshots on/after the latest recalibration
    boundary are returned (comparable scoring version).
    """
    q = select(PortfolioScoreSnapshot).where(
        PortfolioScoreSnapshot.symbol == symbol,
        PortfolioScoreSnapshot.account_scope == account_scope,
    )
    boundary = _latest_boundary() if clip_to_boundary else None
    if boundary is not None:
        q = q.where(PortfolioScoreSnapshot.score_date >= boundary)
    rows = db.scalars(q.order_by(PortfolioScoreSnapshot.score_date.asc())).all()
    out: list[tuple[str, float]] = []
    for r in rows:
        if r.growth_visibility is None:
            continue
        out.append((r.score_date.isoformat(), float(r.growth_visibility)))
    return out


def _pick_fundamentals(
    db: Session, symbol: str
) -> tuple[Optional[float], Optional[float], Optional[float], Optional[float], Optional[float], list[str]]:
    """Return (pg, sg, opm, npm, dte, sources_used).

    Prefer stock_unified_snapshot (already canonical), then stock_fundamentals,
    then screener_cache — normalising non-unified values via units.normalize_pct.
    """
    sources: list[str] = []
    fund = db.get(StockFundamentals, symbol)
    sc = db.get(ScreenerCache, symbol)
    uni = db.get(StockUnifiedSnapshot, symbol)

    def _from_candidates(
        field: str,
        uni_val: Optional[float],
        fund_val: Optional[float],
        sc_val: Optional[float],
    ) -> Optional[float]:
        # Unified is already canonical PERCENT / plain D/E.
        if uni_val is not None:
            return float(uni_val)
        if fund_val is not None:
            src = (getattr(fund, "source", None) or "fundamentals") if fund else "fundamentals"
            return normalize_pct(fund_val, field, src)
        if sc_val is not None:
            return normalize_pct(sc_val, field, "screener_cache")
        return None

    pg = _from_candidates(
        "profit_growth",
        uni.profit_growth if uni else None,
        fund.profit_growth if fund else None,
        sc.profit_growth if sc else None,
    )
    sg = _from_candidates(
        "sales_growth",
        uni.sales_growth if uni else None,
        fund.sales_growth if fund else None,
        sc.sales_growth if sc else None,
    )
    opm = _from_candidates(
        "operating_margin",
        uni.operating_margin if uni else None,
        fund.operating_margin if fund else None,
        sc.operating_margin if sc else None,
    )
    npm = _from_candidates(
        "net_profit_margin",
        uni.net_profit_margin if uni else None,
        fund.net_profit_margin if fund else None,
        sc.net_profit_margin if sc else None,
    )
    dte = _from_candidates(
        "debt_to_equity",
        uni.debt_to_equity if uni else None,
        fund.debt_to_equity if fund else None,
        sc.debt_to_equity if sc else None,
    )
    if uni:
        sources.append("stock_unified_snapshot")
    if fund:
        sources.append("stock_fundamentals")
    if sc:
        sources.append("screener_cache")
    return pg, sg, opm, npm, dte, sources


def _eval_structural_growth(
    gv_hist: list[tuple[str, float]],
    pg: Optional[float],
    sg: Optional[float],
) -> tuple[Optional[dict], Optional[str]]:
    thr = RULES["thresholds"]
    reasons: list[str] = []
    evidence: dict[str, Any] = {
        "gv_history": [{"date": d, "growth_visibility": v} for d, v in gv_hist],
        "profit_growth_pct": pg,
        "sales_growth_pct": sg,
    }
    gv_drop = None
    half_drop = None
    if len(gv_hist) >= 3:
        oldest, newest = gv_hist[0][1], gv_hist[-1][1]
        gv_drop = round(oldest - newest, 2)
        mid = len(gv_hist) // 2
        first_avg = sum(v for _, v in gv_hist[:mid]) / max(mid, 1)
        last_avg = sum(v for _, v in gv_hist[mid:]) / max(len(gv_hist) - mid, 1)
        half_drop = round(first_avg - last_avg, 2)
        evidence["gv_drop_oldest_to_newest"] = gv_drop
        evidence["gv_half_mean_drop"] = half_drop
        if gv_drop >= thr["gv_drop_pts"] or half_drop >= thr["gv_drop_pts"]:
            reasons.append(
                f"Growth Visibility fell {gv_drop} pts across score history "
                f"(half-mean drop {half_drop})"
            )
    elif len(gv_hist) > 0:
        evidence["gv_history_note"] = "fewer than 3 GV snapshots — trend not conclusive alone"

    growth_bad = False
    if pg is not None and pg <= thr["growth_negative"]:
        growth_bad = True
        reasons.append(f"profit_growth {pg}% ≤ 0")
    if sg is not None and sg <= thr["growth_negative"]:
        growth_bad = True
        reasons.append(f"sales_growth {sg}% ≤ 0")
    soft = False
    if (
        not growth_bad
        and pg is not None
        and sg is not None
        and pg < thr["growth_soft_decel_pct"]
        and sg < thr["growth_soft_decel_pct"]
        and (gv_drop is not None and gv_drop >= thr["gv_drop_pts"])
    ):
        soft = True
        reasons.append(
            f"both profit_growth ({pg}%) and sales_growth ({sg}%) < "
            f"{thr['growth_soft_decel_pct']}% with GV declining"
        )

    if not reasons:
        if len(gv_hist) < 3 and pg is None and sg is None:
            return None, "structural_growth_deterioration (insufficient GV/growth history)"
        return None, None

    # Need GV trend OR negative growth — soft path only with GV drop already in reasons
    has_gv = any("Growth Visibility" in r for r in reasons)
    has_neg = growth_bad or soft
    if not has_gv and not has_neg:
        return None, None
    if soft and not has_gv and not growth_bad:
        return None, None

    sev = "medium"
    if (gv_drop is not None and gv_drop >= thr["gv_drop_high_pts"]) or (
        pg is not None and pg <= -5
    ) or (sg is not None and sg <= -5):
        sev = "high"
    return (
        _signal(
            "structural_growth_deterioration",
            sev,
            evidence,
            "; ".join(reasons),
        ),
        None,
    )


def _eval_earnings_misses(
    gv_hist: list[tuple[str, float]],
    pg: Optional[float],
    pg_history: Optional[list[float]] = None,
) -> tuple[Optional[dict], Optional[str]]:
    """Repeated misses need an INDEPENDENT profit_growth/earnings series.

    The GV series already feeds structural_growth_deterioration, so it is never
    reused here (would double-count correlated evidence). ``gv_hist`` is accepted
    only for signature compatibility and ignored.
    """
    _ = gv_hist
    hist = [float(x) for x in (pg_history or []) if x is not None]
    # Quarterly YoY series (financial_statement_quarter) is a complete series on its own: Yahoo gives
    # only ~6-7 quarters, i.e. 2-3 YoY points, so 2 consecutive declines ending negative is the bar.
    # Without it, the legacy single-row pg alone can never reach the 3-point rule.
    quarterly = bool(hist)
    if not quarterly and pg is not None:
        hist = [float(pg)]
    min_points = 2 if quarterly else 3
    if len(hist) >= min_points and hist[-1] < 0 and all(b < a for a, b in zip(hist, hist[1:])):
        return (
            _signal(
                "repeated_earnings_misses",
                "medium",
                {"profit_growth_history_pct": hist, "profit_growth_pct": hist[-1]},
                f"Profit growth declined across {len(hist)} observations "
                f"({' → '.join(f'{x:g}%' for x in hist)}) and is now negative",
            ),
            None,
        )
    return None, (
        "repeated_earnings_misses (no independent profit_growth/margin/earnings "
        "history; GV series not reused to avoid double-counting)"
    )


def _eval_margin_collapse(
    opm: Optional[float], npm: Optional[float]
) -> tuple[Optional[dict], Optional[str]]:
    # Single-row stores only — no prior margin history available
    _ = opm, npm
    return None, "margin_collapse (no prior operating/net margin history to compare)"


def _eval_balance_sheet(dte: Optional[float]) -> tuple[Optional[dict], Optional[str]]:
    thr = RULES["thresholds"]
    if dte is None:
        return None, "balance_sheet_deterioration (debt_to_equity missing)"
    if dte >= thr["debt_to_equity_elevated"]:
        sev = "high" if dte >= thr["debt_to_equity_severe"] else "medium"
        return (
            _signal(
                "balance_sheet_deterioration",
                sev,
                {
                    "debt_to_equity_normalized": dte,
                    "threshold_elevated": thr["debt_to_equity_elevated"],
                    "rising_vs_prior": None,
                    "note": "No prior D/E row — absolute level only",
                },
                f"Debt/Equity {dte:.2f} ≥ {thr['debt_to_equity_elevated']} "
                "(elevated leverage; rising trend unavailable)",
            ),
            None,
        )
    return None, None


def _eval_cash_conversion() -> tuple[Optional[dict], Optional[str]]:
    return None, "persistent_negative_cash_conversion (CFO/PAT fields not in schema)"


def _eval_governance(inst: Optional[InstitutionalMomentum]) -> tuple[Optional[dict], Optional[str]]:
    thr = RULES["thresholds"]
    if inst is None:
        return None, "governance_concern (institutional_momentum missing)"
    reasons: list[str] = []
    evidence: dict[str, Any] = {
        "pledged_pct": inst.pledged_pct,
        "pledged_change": inst.pledged_change,
        "promoter_holding": inst.promoter_holding,
        "promoter_change": inst.promoter_change,
    }
    sev = "medium"
    if inst.pledged_pct is not None and float(inst.pledged_pct) >= thr["pledged_pct"]:
        reasons.append(f"promoter pledge {inst.pledged_pct}% ≥ {thr['pledged_pct']}%")
        if float(inst.pledged_pct) >= thr["pledged_pct_high"]:
            sev = "high"
    if inst.pledged_change is not None and float(inst.pledged_change) >= thr["pledged_change_pp"]:
        reasons.append(f"pledge change +{inst.pledged_change} pp")
    if inst.promoter_change is not None and float(inst.promoter_change) <= thr["promoter_decline_pp"]:
        reasons.append(f"promoter holding change {inst.promoter_change} pp")
        if float(inst.promoter_change) <= thr["promoter_decline_high_pp"]:
            sev = "high"
    if not reasons:
        # Data present but no breach — evaluable, not unavailable
        return None, None
    return (
        _signal("governance_concern", sev, evidence, "; ".join(reasons)),
        None,
    )


def _eval_phase(uni: Optional[StockUnifiedSnapshot]) -> tuple[Optional[dict], Optional[str]]:
    thr = RULES["thresholds"]
    if uni is None:
        return None, "phase_late_cycle_risk (stock_unified_snapshot missing)"
    phase = (uni.phase_label or "").strip()
    risk = (uni.risk_label or "").strip()
    evidence = {"phase_label": phase or None, "risk_label": risk or None}
    if not phase and not risk:
        return None, "phase_late_cycle_risk (phase_label/risk_label missing)"
    if phase in thr["late_cycle_phases"] and risk == thr["late_cycle_risk"]:
        return (
            _signal(
                "phase_late_cycle_risk",
                "high",
                evidence,
                f"Phase {phase} with risk {risk} — late-cycle / euphoria risk",
            ),
            None,
        )
    return None, None


def _replacement_set(
    db: Session, accounts_param: Optional[str], symbols: list[str]
) -> dict[str, dict]:
    """Build replacement queue read-only via compute_replacement_queue."""
    try:
        scope = (accounts_param or "all").strip().lower() or "all"
        settings = db.scalars(
            select(PortfolioOptimizerSettings).where(
                PortfolioOptimizerSettings.account_scope == scope
            )
        ).first()
        target = settings.target_holdings if settings else _default_target_holdings()

        account_ids = _resolve_account_ids(db, accounts_param)
        holdings = []
        if account_ids:
            holdings = db.scalars(
                select(Holding).where(Holding.account_id.in_(account_ids))
            ).all()
        # Aggregate qty for weight proxy
        qty: dict[str, float] = {}
        for h in holdings:
            sym = _plain(h.symbol)
            qty[sym] = qty.get(sym, 0.0) + float(h.quantity or 0)

        thesis_rows = db.scalars(
            select(HoldingThesisState).where(HoldingThesisState.account_scope == scope)
        ).all()
        by_sym = {_plain(r.symbol): r for r in thesis_rows}

        # Prefer thesis-state symbols that are current holdings; fall back to all holdings
        universe = sorted(set(symbols) | set(qty.keys()) | set(by_sym.keys()))
        if not universe:
            return {}

        total_qty = sum(qty.values()) or 1.0
        scored: list[PortfolioOptimizerHoldingScore] = []
        for sym in universe:
            t = by_sym.get(sym)
            w = (qty.get(sym, 0.0) / total_qty) * 100.0 if qty else 0.0
            scored.append(
                PortfolioOptimizerHoldingScore(
                    symbol=sym,
                    weight_pct=round(w, 2),
                    capital_allocation_score=(
                        float(t.capital_allocation_score)
                        if t and t.capital_allocation_score is not None
                        else 0.0
                    ),
                    thesis_health=t.thesis_health if t else None,
                    thesis_label=t.thesis_label if t else None,
                )
            )
        queue = compute_replacement_queue(scored, int(target))
        return {
            _plain(item["symbol"]): item
            for item in queue
            if item.get("gap_to_median") is not None
            and float(item["gap_to_median"]) > RULES["thresholds"]["replacement_gap_to_median"]
        }
    except Exception as exc:  # noqa: BLE001 — never raise from exit logic
        logger.warning("replacement queue build failed: %s", exc)
        return {}


def _classify(triggered: list[dict]) -> tuple[str, dict[str, Any]]:
    n = len(triggered)
    n_struct = sum(1 for s in triggered if s.get("structural"))
    req = {
        "Approaching Exit": "≥3 independent signals of which ≥1 structural",
        "Watch": "2 signals",
        "Healthy": "0–1 signals",
    }
    if n >= 3 and n_struct >= 1:
        return "Approaching Exit", {
            "rule": req["Approaching Exit"],
            "triggered_count": n,
            "structural_count": n_struct,
        }
    if n == 2:
        return "Watch", {
            "rule": req["Watch"],
            "triggered_count": n,
            "structural_count": n_struct,
        }
    return "Healthy", {
        "rule": req["Healthy"],
        "triggered_count": n,
        "structural_count": n_struct,
        "note": (
            "≥3 signals but none structural — capped at Watch→Healthy band"
            if n >= 3 and n_struct == 0
            else None
        ),
    }


def _why_text(symbol: str, state: str, triggered: list[dict]) -> str:
    if state == "Healthy":
        if not triggered:
            return (
                f"{symbol} shows no multi-signal thesis break. "
                "Exit requires multiple confirming signals — one weak print is not enough."
            )
        names = ", ".join(s["name"] for s in triggered)
        return (
            f"{symbol} has a single watchpoint ({names}) but does not meet the "
            "multi-signal threshold. Thesis remains intact pending further confirmation."
        )
    bits = [s["why"] for s in triggered if s.get("why")]
    joined = "; ".join(bits) if bits else "multiple deterioration signals"
    if state == "Approaching Exit":
        return (
            f"Why this is approaching EXIT: {joined}. "
            f"{len(triggered)} independent signals fired "
            f"({sum(1 for s in triggered if s.get('structural'))} structural). "
            "This is a thesis-break watchlist — not a one-quarter SELL."
        )
    return (
        f"Why this is on EXIT WATCH: {joined}. "
        f"{len(triggered)} signals present — one more independent (preferably structural) "
        "signal would elevate to Approaching Exit."
    )


def _confidence(
    evaluable: int, unavailable: list[str], used_proxy: bool
) -> float:
    total = len(_CANDIDATE_NAMES)
    base = evaluable / total if total else 0.0
    if used_proxy:
        base -= 0.1
    # Penalise heavy unavailability lightly
    if len(unavailable) >= 5:
        base -= 0.05
    return round(max(0.15, min(1.0, base)), 3)


def evaluate_symbol_exit(
    db: Session,
    symbol: str,
    *,
    accounts_param: Optional[str] = "all",
    replacement_map: Optional[dict[str, dict]] = None,
) -> dict[str, Any]:
    """Evaluate exit thesis-break state for one symbol. Never raises."""
    sym = _plain(symbol)
    data_gaps: list[str] = []
    signals_unavailable: list[str] = list(_ALWAYS_UNAVAILABLE)
    triggered: list[dict] = []
    used_proxy = False
    evaluable = 0

    try:
        scope = _account_scope(accounts_param)
        gv_hist = _gv_history(db, sym, scope)
        pg, sg, opm, npm, dte, sources = _pick_fundamentals(db, sym)
        if not sources:
            data_gaps.append("no_fundamentals_or_unified_row")
        inst = db.get(InstitutionalMomentum, sym)
        uni = db.get(StockUnifiedSnapshot, sym)

        # 1 structural growth
        gv_ok = len(gv_hist) >= MIN_POST_BOUNDARY_GV_SNAPSHOTS
        if not gv_ok:
            signals_unavailable.append(
                f"structural_growth_deterioration:gv_trend ({GV_UNAVAILABLE_REASON})"
            )
            data_gaps.append(GV_UNAVAILABLE_REASON)
            gv_hist = []  # no GV evidence; growth-only evidence may still fire
        sig, unavail = _eval_structural_growth(gv_hist, pg, sg)
        if unavail and sig is None and "insufficient" in (unavail or ""):
            signals_unavailable.append(unavail)
        else:
            evaluable += 1
            if sig:
                triggered.append(sig)

        # 2 earnings misses
        try:
            from .financials_quarterly import quarterly_yoy_profit_growth
            q_hist = quarterly_yoy_profit_growth(db, sym)[-3:]
        except Exception as exc:  # noqa: BLE001
            logger.debug("quarterly profit-growth history unavailable for %s: %s", sym, exc)
            q_hist = []
        sig, unavail = _eval_earnings_misses(gv_hist, pg, q_hist)
        if unavail and sig is None:
            signals_unavailable.append(unavail)
        else:
            evaluable += 1
            if sig:
                triggered.append(sig)

        # 3 margin
        sig, unavail = _eval_margin_collapse(opm, npm)
        if unavail:
            signals_unavailable.append(unavail)
        else:
            evaluable += 1
            if sig:
                triggered.append(sig)

        # 4 balance sheet
        sig, unavail = _eval_balance_sheet(dte)
        if unavail and sig is None:
            signals_unavailable.append(unavail)
        else:
            evaluable += 1
            if sig:
                triggered.append(sig)

        # 5 cash conversion
        sig, unavail = _eval_cash_conversion()
        if unavail:
            signals_unavailable.append(unavail)
        else:
            evaluable += 1

        # 6 governance
        sig, unavail = _eval_governance(inst)
        if unavail and sig is None:
            signals_unavailable.append(unavail)
        else:
            evaluable += 1
            if sig:
                triggered.append(sig)

        # 7 better replacement
        rmap = replacement_map if replacement_map is not None else _replacement_set(
            db, accounts_param, [sym]
        )
        evaluable += 1
        if sym in rmap:
            item = rmap[sym]
            triggered.append(
                _signal(
                    "better_replacement",
                    "medium",
                    {
                        "gap_to_median": item.get("gap_to_median"),
                        "capital_allocation_score": item.get("capital_allocation_score"),
                        "note": item.get("note"),
                    },
                    (
                        f"Replacement queue: gap-to-median allocation "
                        f"{item.get('gap_to_median')} — materially weaker slot"
                    ),
                )
            )

        # 8 phase late-cycle
        sig, unavail = _eval_phase(uni)
        if unavail and sig is None:
            signals_unavailable.append(unavail)
        else:
            evaluable += 1
            if sig:
                triggered.append(sig)

        # Cap: ≥3 non-structural → treat as Watch (handled in _classify)
        if len(triggered) >= 3 and sum(1 for s in triggered if s.get("structural")) == 0:
            # Force classification path: temporarily note in data_gaps
            data_gaps.append(
                "multiple_situational_signals_without_structural_—_not_Approaching_Exit"
            )

        state, signals_required = _classify(triggered)
        # Re-classify edge: ≥3 with 0 structural → Watch (override Healthy from note path)
        if len(triggered) >= 3 and sum(1 for s in triggered if s.get("structural")) == 0:
            state = "Watch"
            signals_required = {
                "rule": "≥3 signals but 0 structural — Watch (Approaching Exit needs ≥1 structural)",
                "triggered_count": len(triggered),
                "structural_count": 0,
            }

        conf = _confidence(evaluable, signals_unavailable, used_proxy)
        why = _why_text(sym, state, triggered)

        return {
            "symbol": sym,
            "exit_state": state,
            "signals_triggered": triggered,
            "signals_required": signals_required,
            "signals_unavailable": sorted(set(signals_unavailable)),
            "why_text": why,
            "confidence": conf,
            "data_gaps": data_gaps,
            "rules": RULES,
            "as_of": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:  # noqa: BLE001
        logger.exception("exit logic failed for %s: %s", sym, exc)
        return {
            "symbol": sym,
            "exit_state": "Healthy",
            "signals_triggered": [],
            "signals_required": {
                "rule": "degraded — evaluation error",
                "triggered_count": 0,
                "structural_count": 0,
            },
            "signals_unavailable": sorted(set(signals_unavailable + _ALWAYS_UNAVAILABLE)),
            "why_text": (
                f"{sym}: exit evaluation degraded gracefully "
                f"({type(exc).__name__}). No EXIT inferred."
            ),
            "confidence": 0.15,
            "data_gaps": [f"evaluation_error:{type(exc).__name__}"],
            "rules": RULES,
            "as_of": datetime.now(timezone.utc).isoformat(),
        }


def evaluate_portfolio_exit(
    db: Session,
    accounts_param: Optional[str] = "all",
) -> dict[str, Any]:
    """Evaluate exit logic for all current holdings. Never raises."""
    try:
        account_ids = _resolve_account_ids(db, accounts_param)
        if not account_ids:
            return {
                "account_scope": (accounts_param or "all").strip().lower() or "all",
                "holdings_count": 0,
                "items": [],
                "rules": RULES,
                "data_gaps": ["no_accounts"],
                "as_of": datetime.now(timezone.utc).isoformat(),
            }
        holdings = db.scalars(
            select(Holding).where(Holding.account_id.in_(account_ids))
        ).all()
        symbols = sorted({_plain(h.symbol) for h in holdings})
        rmap = _replacement_set(db, accounts_param, symbols)
        items = [
            evaluate_symbol_exit(
                db, sym, accounts_param=accounts_param, replacement_map=rmap
            )
            for sym in symbols
        ]
        severity_rank = {"Approaching Exit": 0, "Watch": 1, "Healthy": 2}
        sev_rank = {"high": 0, "medium": 1, "low": 2}

        def _sort_key(it: dict) -> tuple:
            trig = it.get("signals_triggered") or []
            worst = min((sev_rank.get(s.get("severity", "low"), 9) for s in trig), default=9)
            return (
                severity_rank.get(it.get("exit_state", "Healthy"), 9),
                worst,
                -len(trig),
                it.get("symbol", ""),
            )

        items.sort(key=_sort_key)
        return {
            "account_scope": (accounts_param or "all").strip().lower() or "all",
            "holdings_count": len(symbols),
            "items": items,
            "rules": RULES,
            "data_gaps": [],
            "as_of": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:  # noqa: BLE001
        logger.exception("portfolio exit logic failed: %s", exc)
        return {
            "account_scope": (accounts_param or "all").strip().lower() or "all",
            "holdings_count": 0,
            "items": [],
            "rules": RULES,
            "data_gaps": [f"evaluation_error:{type(exc).__name__}"],
            "as_of": datetime.now(timezone.utc).isoformat(),
        }
