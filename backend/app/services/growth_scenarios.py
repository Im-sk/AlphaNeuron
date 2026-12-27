"""D11 — 5/10-year realistic forward growth scenarios (bear / base / bull) per stock.

Institutional 3-pillar Realistic Forward Earnings Growth model (Damodaran +
Mauboussin + Consensus Fade):

1. **Consensus Forward Growth (with 15% sell-side optimism haircut):**
   - Uses 2-year analyst forward EPS CAGR from Yahoo Finance (``earnings_estimate``
     ``0y`` & ``+1y``, falling back to ``forwardEps / trailingEps - 1``), clamped
     to ``[-20%, +45%]``, and multiplied by ``0.85`` to counter sell-side
     optimism bias (Chan/Karceski/Lakonishok; Damodaran).
2. **Damodaran Fundamental Sustainable Growth (``ROE × Retention``):**
   - ``g_sustainable = clamp(ROE × (1 - payout_ratio), 0%, 30%)``
   - Reality-checks broker hype against the company's actual reinvestment engine.
3. **Trailing Growth + 12% Long-Run India Corporate Earnings Base Rate:**
   - With analyst coverage: ``45% Consensus (haircut) + 30% Sustainable + 15% Trailing + 10% Long-run (12%)``
   - Without analyst coverage: ``45% Sustainable + 35% Trailing + 20% Long-run (12%)``
   - Automatically re-normalizes across available pillars and degrades gracefully.

4. **Distinct Scenario Separation (no Base == Bull collapse):**
   - Bear ``0.60–0.65×`` (cap ``20%``, fades to ``6%``)
   - Base ``1.00×`` (cap ``32%``, fades to ``10%``)
   - Bull ``1.30–1.35×`` (cap ``40%``, fades to ``13%``)

5. **Forward-PE + Quality-Aware Terminal Multiple:**
   - Starts multiple reversion from **Forward PE** when available (markets price
     stocks on forward earnings, not stale trailing PE).
   - Quality-adjusted anchor (``22×`` base, up to ``30×`` for ``ROE ≥ 20%`` &
     ``GV ≥ 70`` compounders; ``18×`` for ``ROE < 12%``).
   - Scenario-differentiated PE clamps: Bear ``[8, 30]``, Base ``[10, 38]``,
     Bull ``[12, 46]``.
"""

from __future__ import annotations

import math
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..models import PriceCache, ScreenerCache, StockFundamentals
from .forward_estimates import get_forward_estimates
from .unified_snapshot import get_unified
from .units import normalize_pct
from .symbols import plain_symbol
from app.services.numeric import clamp

# ── Scenario constants ──────────────────────────────────────────────────────

REVENUE_INDEX_TODAY = 100.0
SALES_GROWTH_CLAMP = (-20.0, 40.0)
PROFIT_GROWTH_CLAMP = (-30.0, 50.0)
CONSENSUS_EPS_CLAMP = (-0.20, 0.45)
CONSENSUS_REV_CLAMP = (-0.15, 0.40)

# Empirical sell-side optimism haircut (Damodaran / Chan-Karceski-Lakonishok)
CONSENSUS_EPS_HAIRCUT = 0.85
CONSENSUS_REV_HAIRCUT = 0.90

# Fundamental sustainable reinvestment growth (ROE * (1 - payout))
DEFAULT_PAYOUT_RATIO = 0.20
SUSTAINABLE_GROWTH_CAP = 0.30

# Long-run India nominal corporate earnings & revenue base rates
LONG_RUN_GROWTH = 0.12
LONG_RUN_REV_GROWTH = 0.10

# Distinct per-scenario starting growth caps (prevents Base == Bull collapse)
SCENARIO_CAGR_CAP = {"bear": 0.20, "base": 0.32, "bull": 0.40}
BULL_CAGR_CAP = SCENARIO_CAGR_CAP["bull"]

# Valuation multiple mean-reversion
PE_ANCHOR = 22.0
PE_REVERSION = 0.50

FADE_YEARS = 10

TERMINAL_REV_GROWTH = {"bear": 0.05, "base": 0.08, "bull": 0.11}
TERMINAL_EPS_GROWTH = {"bear": 0.06, "base": 0.10, "bull": 0.13}

PE_CLAMP = (8.0, 46.0)
PE_SCENARIO_CLAMP: dict[str, tuple[float, float]] = {
    "bear": (8.0, 30.0),
    "base": (10.0, 38.0),
    "bull": (12.0, 46.0),
}

DEFAULT_MULT = {"bear": 0.60, "base": 1.00, "bull": 1.30}
GV_HIGH_MULT = {"bear": 0.65, "base": 1.00, "bull": 1.35}
GV_LOW_MULT = {"bear": 0.50, "base": 1.00, "bull": 1.20}
GV_HIGH_THRESHOLD = 70.0
GV_LOW_THRESHOLD = 40.0

PE_FACTOR = {"bear": 0.75, "base": 0.90, "bull": 1.05}
PE_DEFAULT = {"bear": 18.0, "base": 22.0, "bull": 28.0}

HORIZONS = (5, 10)
SCENARIOS = ("bear", "base", "bull")

_plain = plain_symbol
_clamp = clamp


def _compound_2y(g0: Optional[float], g1: Optional[float]) -> Optional[float]:
    """Compute realistic 2-year forward CAGR from year-0 and year-1 analyst estimates."""
    if g0 is not None and g1 is not None:
        prod = (1.0 + g0) * (1.0 + g1)
        if prod > 0:
            return math.sqrt(prod) - 1.0
        return (g0 + g1) / 2.0
    if g1 is not None:
        return g1
    return g0


def _sustainable_growth(roe_pct: Optional[float], payout_ratio: Optional[float]) -> Optional[float]:
    """Damodaran fundamental growth: ROE × Retention Ratio, clamped to [0%, 30%]."""
    if roe_pct is None or not math.isfinite(roe_pct) or roe_pct <= 0:
        return None
    payout = _clamp(
        payout_ratio if (payout_ratio is not None and math.isfinite(payout_ratio)) else DEFAULT_PAYOUT_RATIO,
        0.0,
        0.90,
    )
    retention = 1.0 - payout
    return _clamp((roe_pct / 100.0) * retention, 0.0, SUSTAINABLE_GROWTH_CAP)


def _weighted_blend(parts: list[tuple[Optional[float], float]]) -> Optional[float]:
    num = 0.0
    den = 0.0
    for val, w in parts:
        if val is not None and math.isfinite(val) and w > 0:
            num += val * w
            den += w
    if den <= 0:
        return None
    return num / den


def _blend_eps_growth(inp: dict[str, Any]) -> tuple[Optional[float], dict[str, Optional[float]]]:
    """3-Pillar Realistic Forward EPS Growth (Consensus + ROE×Retention + Trailing + Long-Run)."""
    # Pillar 1: Analyst forward consensus (2Y CAGR, falling back to forwardEps/trailingEps)
    raw_cons = _compound_2y(
        inp.get("consensus_eps_growth_0y"),
        inp.get("consensus_eps_growth_1y"),
    )
    if raw_cons is None:
        fe = inp.get("forward_eps")
        te = inp.get("trailing_eps") or inp.get("eps")
        if fe is not None and te is not None and te > 0 and fe > 0:
            raw_cons = (fe / te) - 1.0

    cons_haircut: Optional[float] = None
    if raw_cons is not None and math.isfinite(raw_cons):
        cons_clamped = _clamp(raw_cons, *CONSENSUS_EPS_CLAMP)
        cons_haircut = cons_clamped * CONSENSUS_EPS_HAIRCUT if cons_clamped > 0 else cons_clamped

    # Pillar 2: Damodaran sustainable growth (ROE × Retention)
    sust = _sustainable_growth(inp.get("roe"), inp.get("payout_ratio"))

    # Pillar 3: Trailing profit growth (or inferred from sales_growth)
    trailing: Optional[float] = None
    if inp.get("profit_growth") is not None:
        trailing = _clamp(inp["profit_growth"], *PROFIT_GROWTH_CLAMP) / 100.0
    elif inp.get("sales_growth") is not None:
        sg = _clamp(inp["sales_growth"], *SALES_GROWTH_CLAMP) / 100.0
        roe = inp.get("roe")
        trailing = sg * (1.10 if (roe is not None and roe >= 15.0) else 1.0)

    if cons_haircut is None and sust is None and trailing is None:
        return None, {
            "consensus_raw_pct": None,
            "consensus_haircut_pct": None,
            "sustainable_pct": None,
            "trailing_pct": None,
        }

    if cons_haircut is not None:
        blended = _weighted_blend([
            (cons_haircut, 0.45),
            (sust, 0.30),
            (trailing, 0.15),
            (LONG_RUN_GROWTH, 0.10),
        ])
    else:
        blended = _weighted_blend([
            (sust, 0.45),
            (trailing, 0.35),
            (LONG_RUN_GROWTH, 0.20),
        ])

    return blended, {
        "consensus_raw_pct": _round(raw_cons * 100.0, 1) if raw_cons is not None else None,
        "consensus_haircut_pct": _round(cons_haircut * 100.0, 1) if cons_haircut is not None else None,
        "sustainable_pct": _round(sust * 100.0, 1) if sust is not None else None,
        "trailing_pct": _round(trailing * 100.0, 1) if trailing is not None else None,
    }


def _blend_rev_growth(inp: dict[str, Any]) -> Optional[float]:
    raw_cons = _compound_2y(
        inp.get("consensus_rev_growth_0y"),
        inp.get("consensus_rev_growth_1y"),
    )
    cons_haircut: Optional[float] = None
    if raw_cons is not None and math.isfinite(raw_cons):
        c = _clamp(raw_cons, *CONSENSUS_REV_CLAMP)
        cons_haircut = c * CONSENSUS_REV_HAIRCUT if c > 0 else c

    trailing: Optional[float] = None
    if inp.get("sales_growth") is not None:
        trailing = _clamp(inp["sales_growth"], *SALES_GROWTH_CLAMP) / 100.0

    if cons_haircut is None and trailing is None:
        return None
    if cons_haircut is not None:
        return _weighted_blend([
            (cons_haircut, 0.55),
            (trailing, 0.30),
            (LONG_RUN_REV_GROWTH, 0.15),
        ])
    return _weighted_blend([
        (trailing, 0.65),
        (LONG_RUN_REV_GROWTH, 0.35),
    ])


def _faded_factor(g0: float, g_term: float, years: int) -> float:
    """Compound growth factor with g fading linearly g0 -> g_term over FADE_YEARS."""
    factor = 1.0
    for t in range(years):
        frac = min(1.0, t / (FADE_YEARS - 1))
        g = g0 + (g_term - g0) * frac
        factor *= 1.0 + g
    return factor


def _round(v: Optional[float], nd: int = 2) -> Optional[float]:
    if v is None:
        return None
    return round(float(v), nd)


def _lookup_price_cache(db: Session, plain: str) -> Optional[PriceCache]:
    for key in (f"{plain}.NS", f"{plain}.BO", plain):
        row = db.get(PriceCache, key)
        if row is not None:
            return row
    return None


def _load_inputs(
    db: Session,
    symbol: str,
    *,
    allow_live_forward: bool = True,
) -> tuple[dict[str, Any], list[str]]:
    """Merge unified → fundamentals → screener → price_cache + cached forward estimates."""
    plain = _plain(symbol)
    gaps: list[str] = []
    out: dict[str, Any] = {
        "symbol": plain,
        "sales_growth": None,
        "profit_growth": None,
        "eps": None,
        "pe": None,
        "roe": None,
        "last_price": None,
        "growth_visibility": None,
        "forward_eps": None,
        "trailing_eps": None,
        "forward_pe": None,
        "consensus_eps_growth_0y": None,
        "consensus_eps_growth_1y": None,
        "consensus_rev_growth_0y": None,
        "consensus_rev_growth_1y": None,
        "payout_ratio": None,
        "forward_source": None,
        "sources": {},
    }

    unified = get_unified(db, plain)
    fund = db.get(StockFundamentals, plain)
    screener = db.get(ScreenerCache, plain)
    pc = _lookup_price_cache(db, plain)

    _PCT_INPUTS = frozenset({"sales_growth", "profit_growth", "roe"})

    def _pick(field: str, *candidates: tuple[Any, str]) -> None:
        for val, src in candidates:
            if val is not None:
                if field in _PCT_INPUTS:
                    out[field] = normalize_pct(val, field, src)
                else:
                    out[field] = val
                out["sources"][field] = src
                return
        gaps.append(f"missing_{field}")

    _pick(
        "sales_growth",
        (getattr(unified, "sales_growth", None), "unified"),
        (getattr(fund, "sales_growth", None), "fundamentals"),
        (getattr(screener, "sales_growth", None), "screener_cache"),
    )
    _pick(
        "profit_growth",
        (getattr(unified, "profit_growth", None), "unified"),
        (getattr(fund, "profit_growth", None), "fundamentals"),
        (getattr(screener, "profit_growth", None), "screener_cache"),
    )
    _pick(
        "eps",
        (getattr(unified, "eps", None), "unified"),
        (getattr(fund, "eps", None), "fundamentals"),
        (getattr(screener, "eps", None), "screener_cache"),
    )
    _pick(
        "pe",
        (getattr(unified, "pe", None), "unified"),
        (getattr(fund, "pe", None), "fundamentals"),
        (getattr(screener, "pe", None), "screener_cache"),
        (getattr(pc, "pe", None), "price_cache"),
    )
    _pick(
        "roe",
        (getattr(unified, "roe", None), "unified"),
        (getattr(fund, "roe", None), "fundamentals"),
        (getattr(screener, "roe", None), "screener_cache"),
        (getattr(pc, "roe", None), "price_cache"),
    )

    price = getattr(unified, "last_price", None) if unified else None
    if price is None and pc is not None:
        price = pc.price
        if price is not None:
            out["sources"]["last_price"] = "price_cache"
    elif price is not None:
        out["sources"]["last_price"] = "unified"
    else:
        gaps.append("missing_last_price")
    out["last_price"] = price

    gv = getattr(unified, "growth_visibility", None) if unified else None
    if gv is not None:
        out["growth_visibility"] = gv
        out["sources"]["growth_visibility"] = "unified"
    else:
        gaps.append("missing_growth_visibility")

    if unified is None:
        gaps.append("missing_unified_snapshot")

    # Only fetch Yahoo consensus estimates for symbols that exist in our DB (avoids slow calls on bogus test tickers)
    has_any_data = any(
        out[k] is not None for k in ("eps", "pe", "last_price", "sales_growth", "profit_growth")
    )
    if has_any_data:
        fwd = get_forward_estimates(db, plain, allow_live_fetch=allow_live_forward)
        if fwd:
            for k in (
                "forward_eps",
                "trailing_eps",
                "forward_pe",
                "consensus_eps_growth_0y",
                "consensus_eps_growth_1y",
                "consensus_rev_growth_0y",
                "consensus_rev_growth_1y",
                "payout_ratio",
            ):
                out[k] = fwd.get(k)
            out["forward_source"] = fwd.get("source")
            out["sources"]["forward_estimates"] = fwd.get("source") or "yahoo_consensus"
            # Compute clean forward PE from live price & forward EPS when available
            if out["forward_pe"] is None and price and out["forward_eps"] and out["forward_eps"] > 0:
                out["forward_pe"] = price / out["forward_eps"]

    return out, gaps


def _scenario_multipliers(gv: Optional[float]) -> dict[str, float]:
    if gv is None:
        return dict(DEFAULT_MULT)
    if gv >= GV_HIGH_THRESHOLD:
        return dict(GV_HIGH_MULT)
    if gv <= GV_LOW_THRESHOLD:
        return dict(GV_LOW_MULT)
    return dict(DEFAULT_MULT)


def _quality_pe_anchor(roe: Optional[float], gv: Optional[float]) -> float:
    """Mauboussin ROIC-spread anchor: higher quality compounders hold higher terminal PE."""
    anchor = PE_ANCHOR
    if roe is not None and roe >= 20.0:
        anchor += 4.0
    elif roe is not None and roe < 12.0:
        anchor -= 4.0
    if gv is not None and gv >= GV_HIGH_THRESHOLD:
        anchor += 4.0
    return _clamp(anchor, 16.0, 30.0)


def _assumptions_payload(
    inp: dict[str, Any],
    mult: dict[str, float],
    pe_mode: str,
    pillars: dict[str, Optional[float]],
    base_eps_cagr: Optional[float],
    pe_anchor: float,
) -> dict[str, Any]:
    return {
        "revenue_index_today": REVENUE_INDEX_TODAY,
        "sales_growth_clamp_pct": list(SALES_GROWTH_CLAMP),
        "profit_growth_clamp_pct": list(PROFIT_GROWTH_CLAMP),
        "bull_cagr_cap": BULL_CAGR_CAP,
        "scenario_cagr_caps": SCENARIO_CAGR_CAP,
        "scenario_multipliers": mult,
        "gv_modulation": {
            "high_threshold": GV_HIGH_THRESHOLD,
            "low_threshold": GV_LOW_THRESHOLD,
            "applied_growth_visibility": inp.get("growth_visibility"),
        },
        "pe_mode": pe_mode,
        "pe_anchor_used": pe_anchor,
        "pe_factors": PE_FACTOR if pe_mode != "default_band" else None,
        "pe_defaults": PE_DEFAULT if pe_mode == "default_band" else None,
        "growth_pillars": {
            **pillars,
            "blended_base_eps_cagr_pct": _round(base_eps_cagr * 100.0, 1)
            if base_eps_cagr is not None
            else None,
            "consensus_haircut": CONSENSUS_EPS_HAIRCUT,
            "forward_source": inp.get("forward_source") or "fundamental_fallback",
        },
        "formula": {
            "revenue_index": "100 * faded_compound(revenue_cagr -> terminal_rev, years)",
            "eps": "eps0 * faded_compound(eps_cagr -> terminal_eps, years)",
            "price_implied": "future_eps * terminal_pe",
            "upside_pct": "(price_implied / last_price - 1) * 100",
            "forward_growth_blend": (
                "45% Analyst Consensus (0.85x haircut) + 30% Sustainable (ROE x Retention) "
                "+ 15% Trailing + 10% Long-run (12%)"
                if pillars.get("consensus_haircut_pct") is not None
                else "45% Sustainable (ROE x Retention) + 35% Trailing + 20% Long-run (12%)"
            ),
            "pe_reversion": (
                f"Starts from Forward PE (else Trailing PE), reverts 50% over 10y toward quality anchor {pe_anchor:.0f}x, "
                "then applies Bear/Base/Bull multiple bands"
            ),
            "disclaimer": "Institutional 3-pillar realistic forward model (consensus + ROE*Retention + fade). Not investment advice.",
            "growth_path": "Starting forward CAGR fades linearly to terminal growth over 10y",
            "terminal_rev_growth": TERMINAL_REV_GROWTH,
            "terminal_eps_growth": TERMINAL_EPS_GROWTH,
            "terminal_pe_clamp": list(PE_CLAMP),
        },
        "inputs_used": {
            "sales_growth": inp.get("sales_growth"),
            "profit_growth": inp.get("profit_growth"),
            "eps": inp.get("eps"),
            "forward_eps": inp.get("forward_eps"),
            "pe": inp.get("pe"),
            "forward_pe": _round(inp.get("forward_pe"), 2),
            "roe": inp.get("roe"),
            "payout_ratio": inp.get("payout_ratio"),
            "last_price": inp.get("last_price"),
            "growth_visibility": inp.get("growth_visibility"),
            "sources": inp.get("sources") or {},
        },
    }


def _project_one(
    *,
    years: int,
    scenario: str,
    rev_cagr: Optional[float],
    eps_cagr: Optional[float],
    eps0: Optional[float],
    terminal_pe: float,
    last_price: Optional[float],
    rev_terminal: Optional[float] = None,
    eps_terminal: Optional[float] = None,
) -> dict[str, Any]:
    """Project one scenario. If ``*_terminal`` is given, growth fades to it."""
    def _factor(g0: float, g_term: Optional[float]) -> float:
        if g_term is None:
            return (1.0 + g0) ** years
        return _faded_factor(g0, g_term, years)

    revenue_index = None
    if rev_cagr is not None:
        revenue_index = _round(REVENUE_INDEX_TODAY * _factor(rev_cagr, rev_terminal))

    future_eps = None
    if eps0 is not None and eps_cagr is not None and eps0 > 0:
        future_eps = _round(eps0 * _factor(eps_cagr, eps_terminal), 3)

    price_implied = None
    upside_pct = None
    annualized_pct = None
    if future_eps is not None and terminal_pe > 0:
        price_implied = _round(future_eps * terminal_pe)
        if last_price and last_price > 0:
            upside_pct = _round((price_implied / last_price - 1.0) * 100.0, 1)
            annualized_pct = _round(((price_implied / last_price) ** (1.0 / years) - 1.0) * 100.0, 1)

    implied_g = None
    if eps0 is not None and eps0 > 0 and last_price and last_price > 0 and terminal_pe > 0:
        implied_g = _round(((last_price / (eps0 * terminal_pe)) ** (1.0 / years) - 1.0) * 100.0, 1)

    return {
        "scenario": scenario,
        "years": years,
        "market_implied_eps_cagr": implied_g,
        "revenue_cagr": _round(rev_cagr * 100.0, 2) if rev_cagr is not None else None,
        "eps_cagr": _round(eps_cagr * 100.0, 2) if eps_cagr is not None else None,
        "revenue_index": revenue_index,
        "eps": future_eps,
        "terminal_pe": _round(terminal_pe, 2),
        "price_implied": price_implied,
        "upside_pct": upside_pct,
        "annualized_return_pct": annualized_pct,
    }


def build_growth_scenarios(db: Session, symbol: str) -> dict[str, Any]:
    """Compute bear/base/bull projections for 5y and 10y. Never raises."""
    try:
        return _build_growth_scenarios(db, symbol)
    except Exception as exc:  # noqa: BLE001 — degrade gracefully
        plain = _plain(symbol)
        return {
            "symbol": plain,
            "horizons": {},
            "scenarios": {},
            "assumptions": {},
            "data_gaps": [f"internal_error:{type(exc).__name__}"],
            "current": None,
        }


def compute_scenarios(
    inp: dict[str, Any],
    gaps: list[str],
    horizons_years: tuple[int, ...] = HORIZONS,
) -> tuple[
    dict[str, list[dict[str, Any]]],
    dict[str, dict[str, Any]],
    dict[str, float],
    str,
    dict[str, Optional[float]],
    Optional[float],
    float,
]:
    """Pure projection from an inputs dict (no DB). Also used by the backtest."""
    mult = _scenario_multipliers(inp.get("growth_visibility"))

    sales_cagr = _blend_rev_growth(inp)
    profit_cagr, pillars = _blend_eps_growth(inp)

    if inp.get("profit_growth") is None and pillars.get("consensus_haircut_pct") is None and profit_cagr is not None:
        gaps.append("eps_cagr_inferred_from_fundamentals")

    # Prefer Forward PE (markets price on forward earnings) over stale trailing PE
    fwd_pe = inp.get("forward_pe")
    tr_pe = inp.get("pe")
    if fwd_pe is not None and fwd_pe > 0:
        base_pe = float(fwd_pe)
        pe_mode = "scaled_forward_pe"
    elif tr_pe is not None and tr_pe > 0:
        base_pe = float(tr_pe)
        pe_mode = "scaled_current"
    else:
        base_pe = None
        pe_mode = "default_band"
        if "missing_pe" not in gaps:
            gaps.append("missing_pe")

    pe_anchor = _quality_pe_anchor(inp.get("roe"), inp.get("growth_visibility"))

    def _terminal_pes(years: int) -> dict[str, float]:
        if base_pe is None:
            return dict(PE_DEFAULT)
        rev = PE_REVERSION * min(1.0, years / 10.0)
        blended = pe_anchor + (base_pe - pe_anchor) * (1.0 - rev)
        return {
            s: _clamp(blended * PE_FACTOR[s], *PE_SCENARIO_CLAMP[s])
            for s in SCENARIOS
        }

    eps0 = inp.get("eps")
    if eps0 is not None and eps0 <= 0:
        gaps.append("non_positive_eps")
        eps0 = None

    if sales_cagr is None:
        gaps.append("cannot_project_revenue")
    if profit_cagr is None or eps0 is None:
        gaps.append("cannot_project_eps_or_price")

    horizons: dict[str, list[dict[str, Any]]] = {}
    scenarios_flat: dict[str, dict[str, Any]] = {s: {} for s in SCENARIOS}

    for years in horizons_years:
        key = f"{years}y"
        terminal_pes = _terminal_pes(years)
        rows: list[dict[str, Any]] = []
        for scen in SCENARIOS:
            m = mult[scen]
            cap = SCENARIO_CAGR_CAP[scen]
            rev = min(sales_cagr * m, cap) if sales_cagr is not None else None
            eps_g = min(profit_cagr * m, cap) if profit_cagr is not None else None
            row = _project_one(
                years=years,
                scenario=scen,
                rev_cagr=rev,
                eps_cagr=eps_g,
                eps0=eps0,
                terminal_pe=terminal_pes[scen],
                last_price=inp.get("last_price"),
                rev_terminal=TERMINAL_REV_GROWTH[scen],
                eps_terminal=TERMINAL_EPS_GROWTH[scen],
            )
            rows.append(row)
            scenarios_flat[scen][key] = row
        horizons[key] = rows

    return horizons, scenarios_flat, mult, pe_mode, pillars, profit_cagr, pe_anchor


def _build_growth_scenarios(db: Session, symbol: str) -> dict[str, Any]:
    inp, gaps = _load_inputs(db, symbol)
    plain = inp["symbol"]
    (
        horizons,
        scenarios_flat,
        mult,
        pe_mode,
        pillars,
        base_eps_cagr,
        pe_anchor,
    ) = compute_scenarios(inp, gaps)

    return {
        "symbol": plain,
        "current": {
            "sales_growth": inp.get("sales_growth"),
            "profit_growth": inp.get("profit_growth"),
            "eps": inp.get("eps"),
            "forward_eps": _round(inp.get("forward_eps"), 2),
            "pe": inp.get("pe"),
            "forward_pe": _round(inp.get("forward_pe"), 1),
            "roe": inp.get("roe"),
            "last_price": inp.get("last_price"),
            "growth_visibility": inp.get("growth_visibility"),
            "forward_eps_cagr": _round(base_eps_cagr * 100.0, 1)
            if base_eps_cagr is not None
            else None,
            "consensus_eps_growth": pillars.get("consensus_raw_pct"),
            "sustainable_growth": pillars.get("sustainable_pct"),
            "forward_source": inp.get("forward_source") or "fundamental_fallback",
        },
        "horizons": horizons,
        "scenarios": scenarios_flat,
        "assumptions": _assumptions_payload(
            inp, mult, pe_mode, pillars, base_eps_cagr, pe_anchor
        ),
        "data_gaps": gaps,
    }
