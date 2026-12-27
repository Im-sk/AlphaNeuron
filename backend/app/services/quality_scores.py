"""Piotroski F-Score, Altman Z-Score, and EV/EBITDA from stored statements.

Piotroski (9 binary tests, needs current + prior fiscal year):
  1 ROA > 0
  2 OCF > 0
  3 ΔROA > 0
  4 Accruals: OCF > NI
  5 ΔLeverage (LTD/TA) < 0
  6 ΔCurrent ratio > 0
  7 No share dilution
  8 ΔGross margin > 0
  9 ΔAsset turnover > 0

Altman:
  Classic Z (non-financials):
    1.2·WC/TA + 1.4·RE/TA + 3.3·EBIT/TA + 0.6·MVE/TL + 1.0·Sales/TA
  Zones: Safe > 2.99 | Grey 1.81–2.99 | Distress < 1.81
  Z'' (Altman 1995 emerging-markets / when flagged financial but still scored):
    6.56·WC/TA + 3.26·RE/TA + 6.72·EBIT/TA + 1.05·BE/TL
    (book equity ≈ TA − TL). Banks/NBFCs are excluded by default — formulas
    are not meaningful when current assets/liabilities are absent.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models_financials import FinancialStatementYear, ensure_table
from .symbols import plain_symbol
from app.services.numeric import safe_div

logger = logging.getLogger(__name__)

_PIOTROSKI_KEYS = (
    "roa_positive",
    "ocf_positive",
    "roa_increasing",
    "accruals_quality",
    "leverage_decreasing",
    "current_ratio_increasing",
    "no_dilution",
    "gross_margin_increasing",
    "asset_turnover_increasing",
)

_BANK_NBFC_HINTS = (
    "bank",
    "banks",
    "nbfc",
    "non-banking",
    "non banking",
    "financial services",
    "capital markets",
    "insurance",
    "mortgage",
    "credit services",
    "asset management",
)


def is_financial_sector(
    sector: Optional[str] = None,
    industry: Optional[str] = None,
) -> bool:
    blob = f"{sector or ''} {industry or ''}".lower()
    return any(h in blob for h in _BANK_NBFC_HINTS)


_safe_div = safe_div


def _row_get(row: Any, key: str) -> Optional[float]:
    if isinstance(row, dict):
        v = row.get(key)
    else:
        v = getattr(row, key, None)
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def piotroski_f_score(rows: list[Any]) -> dict:
    """Compute Piotroski F-Score from statement rows (newest first or unsorted).

    ``rows`` must contain at least current + prior year objects/dicts with the
    FinancialStatementYear field names. Returns score, per-test results, and
    ``tests_evaluable`` count (of 9).

    Rules (see module docstring):
      * Comparative (YoY) tests require ADJACENT fiscal years (cur == prior+1);
        otherwise they are ``None`` with gap ``non_adjacent_fiscal_years``.
      * ROA / asset turnover use BEGINNING-of-year total assets (prior-year TA
        for each year: NI_t / TA_{t-1}) when the third adjacent year exists;
        else both years fall back to ending total assets (same basis for both,
        gap ``roa_denominator_ending_assets``). ``roa_denominator`` reports which.
      * Leverage (LTD / ending TA): unevaluable when either year's LTD is
        missing. Exception: LTD absent in BOTH years while total liabilities is
        reported in both is treated as debt-free (0 and 0 → delta 0, no point).
    """
    empty = {
        "score": None,
        "tests": {k: None for k in _PIOTROSKI_KEYS},
        "tests_evaluable": 0,
        "fiscal_years_used": [],
        "data_gaps": ["need_current_and_prior_year"],
        "roa_denominator": None,
    }
    if not rows or len(rows) < 2:
        return empty

    ranked = sorted(
        rows,
        key=lambda r: int(_row_get(r, "fiscal_year") or 0),
        reverse=True,
    )
    cur, prior = ranked[0], ranked[1]
    cy = int(_row_get(cur, "fiscal_year") or 0)
    py = int(_row_get(prior, "fiscal_year") or 0)
    fiscal_years_used = [cy, py]
    adjacent = cy - py == 1

    ni_c = _row_get(cur, "net_income")
    ta_c = _row_get(cur, "total_assets")
    ocf_c = _row_get(cur, "operating_cash_flow")
    ltd_c = _row_get(cur, "long_term_debt")
    ca_c = _row_get(cur, "current_assets")
    cl_c = _row_get(cur, "current_liabilities")
    sh_c = _row_get(cur, "shares_outstanding")
    rev_c = _row_get(cur, "revenue")
    gp_c = _row_get(cur, "gross_profit")
    tl_c = _row_get(cur, "total_liabilities")

    ni_p = _row_get(prior, "net_income")
    ta_p = _row_get(prior, "total_assets")
    ltd_p = _row_get(prior, "long_term_debt")
    ca_p = _row_get(prior, "current_assets")
    cl_p = _row_get(prior, "current_liabilities")
    sh_p = _row_get(prior, "shares_outstanding")
    rev_p = _row_get(prior, "revenue")
    gp_p = _row_get(prior, "gross_profit")
    tl_p = _row_get(prior, "total_liabilities")

    gaps: list[str] = []
    if not adjacent:
        gaps.append("non_adjacent_fiscal_years")

    # Beginning-of-year assets: TA of the year before each fiscal year.
    ta_pp: Optional[float] = None
    if adjacent and len(ranked) >= 3:
        third = ranked[2]
        if py - int(_row_get(third, "fiscal_year") or 0) == 1:
            ta_pp = _row_get(third, "total_assets")
    if adjacent and ta_p is not None and ta_pp is not None:
        roa_den = "beginning_total_assets"
        den_c, den_p = ta_p, ta_pp
    else:
        roa_den = "ending_total_assets"
        den_c, den_p = ta_c, ta_p
        if adjacent:
            gaps.append("roa_denominator_ending_assets")

    roa_c_end = _safe_div(ni_c, ta_c)
    roa_c = _safe_div(ni_c, den_c)
    roa_p = _safe_div(ni_p, den_p)
    cr_c = _safe_div(ca_c, cl_c)
    cr_p = _safe_div(ca_p, cl_p)
    gm_c = _safe_div(gp_c, rev_c)
    gm_p = _safe_div(gp_p, rev_p)
    at_c = _safe_div(rev_c, den_c)
    at_p = _safe_div(rev_p, den_p)

    # Leverage: missing LTD is never silently 0.
    if ltd_c is None and ltd_p is None and tl_c is not None and tl_p is not None:
        ltd_c_eff, ltd_p_eff = 0.0, 0.0  # no debt line in either year → debt-free
    else:
        ltd_c_eff, ltd_p_eff = ltd_c, ltd_p
    lev_c = _safe_div(ltd_c_eff, ta_c) if ltd_c_eff is not None else None
    lev_p = _safe_div(ltd_p_eff, ta_p) if ltd_p_eff is not None else None

    tests: dict[str, Optional[bool]] = {k: None for k in _PIOTROSKI_KEYS}

    # Level tests use current year only (valid regardless of adjacency).
    if ni_c is not None and roa_c_end is not None:
        tests["roa_positive"] = ni_c > 0  # sign is denominator-independent (TA > 0)
    else:
        gaps.append("roa")

    if ocf_c is not None:
        tests["ocf_positive"] = ocf_c > 0
    else:
        gaps.append("ocf")

    if ocf_c is not None and ni_c is not None:
        tests["accruals_quality"] = ocf_c > ni_c
    else:
        gaps.append("accruals")

    def _yoy(key: str, gap: str, cv: Any, pv: Any, fn) -> None:
        if not adjacent:
            return
        if cv is not None and pv is not None:
            tests[key] = fn(cv, pv)
        else:
            gaps.append(gap)

    _yoy("roa_increasing", "delta_roa", roa_c, roa_p, lambda c, p: (c - p) > 0)
    _yoy("leverage_decreasing", "delta_leverage", lev_c, lev_p, lambda c, p: (c - p) < 0)
    _yoy("current_ratio_increasing", "delta_current_ratio", cr_c, cr_p, lambda c, p: (c - p) > 0)
    _yoy("no_dilution", "shares", sh_c, sh_p, lambda c, p: c <= p)
    _yoy("gross_margin_increasing", "delta_gross_margin", gm_c, gm_p, lambda c, p: (c - p) > 0)
    _yoy("asset_turnover_increasing", "delta_asset_turnover", at_c, at_p, lambda c, p: (c - p) > 0)

    evaluable = [v for v in tests.values() if v is not None]
    score = sum(1 for v in evaluable if v) if evaluable else None
    return {
        "score": score,
        "max_score": 9,
        "tests": tests,
        "tests_evaluable": len(evaluable),
        "fiscal_years_used": fiscal_years_used,
        "data_gaps": gaps,
        "roa_denominator": roa_den,
    }


def altman_z(
    row: Any,
    market_cap: Optional[float],
    *,
    variant: str = "classic",
    book_equity: Optional[float] = None,
    market_cap_inferred: bool = False,
) -> dict:
    """Classic Altman Z or Z'' variant.

    ``variant``: ``classic`` (manufacturing / non-financials) or ``z_double_prime``
    (Altman 1995 emerging-markets 4-factor; used only when explicitly requested —
    banks/NBFCs should prefer exclusion via ``get_quality_scores``).

    ``market_cap`` MUST be in the same absolute-rupee units as the statement
    values (use :func:`market_cap_rupees`). ``market_cap_inferred`` adds the
    ``market_cap_unit_inferred`` gap.
    """
    ta = _row_get(row, "total_assets")
    ca = _row_get(row, "current_assets")
    cl = _row_get(row, "current_liabilities")
    re = _row_get(row, "retained_earnings")
    ebit = _row_get(row, "ebit")
    tl = _row_get(row, "total_liabilities")
    sales = _row_get(row, "revenue")
    fy = _row_get(row, "fiscal_year")

    gaps: list[str] = []
    wc = None
    if ca is not None and cl is not None:
        wc = ca - cl
    else:
        gaps.append("working_capital")

    x1 = _safe_div(wc, ta)
    x2 = _safe_div(re, ta)
    x3 = _safe_div(ebit, ta)

    if ta is None:
        gaps.append("total_assets")
    if re is None:
        gaps.append("retained_earnings")
    if ebit is None:
        gaps.append("ebit")

    z: Optional[float] = None
    components: dict[str, Optional[float]] = {
        "wc_over_ta": x1,
        "re_over_ta": x2,
        "ebit_over_ta": x3,
    }

    if variant == "z_double_prime":
        # Book equity ≈ TA − TL when not supplied
        be = book_equity
        if be is None and ta is not None and tl is not None:
            be = ta - tl
        x4 = _safe_div(be, tl)
        components["book_equity_over_tl"] = x4
        if tl is None:
            gaps.append("total_liabilities")
        if be is None:
            gaps.append("book_equity")
        if None not in (x1, x2, x3, x4):
            z = 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4  # type: ignore[operator]
    else:
        x4 = _safe_div(market_cap, tl)
        x5 = _safe_div(sales, ta)
        components["mve_over_tl"] = x4
        components["sales_over_ta"] = x5
        if market_cap is None:
            gaps.append("market_cap")
        elif market_cap_inferred:
            gaps.append("market_cap_unit_inferred")
        if x4 is not None and abs(x4) > MVE_TL_EXTREME:
            gaps.append("mve_tl_extreme")
        if tl is None:
            gaps.append("total_liabilities")
        if sales is None:
            gaps.append("revenue")
        if None not in (x1, x2, x3, x4, x5):
            z = 1.2 * x1 + 1.4 * x2 + 3.3 * x3 + 0.6 * x4 + 1.0 * x5  # type: ignore[operator]

    zone: Optional[str] = None
    if z is not None:
        if z > 2.99:
            zone = "Safe"
        elif z >= 1.81:
            zone = "Grey"
        else:
            zone = "Distress"

    return {
        "z": round(z, 4) if z is not None else None,
        "zone": zone,
        "variant": variant,
        "components": components,
        "fiscal_year": int(fy) if fy else None,
        "data_gaps": gaps,
        "zones": {"safe_gt": 2.99, "grey_from": 1.81, "distress_lt": 1.81},
    }


CRORE = 1e7  # 1 crore = 10^7 rupees
MVE_TL_EXTREME = 1000.0  # MVE/TL above this is almost certainly a unit error
# Heuristic boundary (last resort): Screener crore caps top out ~2e7 (Rs 20 lakh cr);
# Yahoo absolute-rupee caps of any listed Indian name are >= ~1e8.
_MCAP_CRORE_MAX = 1e7

_CRORE_SOURCES = frozenset({"screener", "screener_cache"})
_ABSOLUTE_SOURCES = frozenset({"yahoo", "yfinance", "tickertape", "nse", "bse"})

QUALITY_SCORES_VERSION = "k2_units_v1"


def market_cap_rupees(
    value: Optional[float], source: Optional[str]
) -> tuple[Optional[float], bool]:
    """Normalise a market cap to ABSOLUTE rupees (same unit as Yahoo statements).

    Returns ``(rupees, inferred)``. Explicit provenance:
      * Screener (``screener``/``screener_cache``, optional trailing ``*`` for
        a cross-source disagreement marker): Rs CRORE → × 1e7.
      * Yahoo (``yahoo``/``yfinance``): absolute rupees → as-is.
    Unknown provenance → magnitude heuristic (< 1e7 ⇒ crore) and ``inferred=True``.
    """
    if value is None:
        return None, False
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None, False
    if v != v or v <= 0:
        return None, False
    src = (source or "").strip().lower().rstrip("*")
    if src in _CRORE_SOURCES:
        return v * CRORE, False
    if src in _ABSOLUTE_SOURCES:
        return v, False
    return (v * CRORE if v < _MCAP_CRORE_MAX else v), True


def _market_cap_provenance(row: Any) -> Optional[str]:
    """Per-field source for ``market_cap`` from ``reconciliation_json`` if present."""
    import json

    raw = getattr(row, "reconciliation_json", None)
    if raw:
        try:
            src = (json.loads(raw) or {}).get("market_cap")
            if isinstance(src, str) and src.strip():
                return src
        except (TypeError, ValueError):
            pass
    return None


def _lookup_market_cap_info(
    db: Session, symbol: str
) -> tuple[Optional[float], bool]:
    """(market cap in absolute rupees, unit_inferred) from stock_fundamentals.

    ``stock_fundamentals.market_cap`` is multi-source (Screener = Rs crore,
    Yahoo = absolute rupees); the per-field source in ``reconciliation_json``
    decides the unit. The unified snapshot copies the same value (Screener
    when its cache is ok) and is only a fallback with heuristic units.
    """
    try:
        from ..models import StockFundamentals

        row = db.get(StockFundamentals, symbol)
        if row and row.market_cap is not None:
            return market_cap_rupees(row.market_cap, _market_cap_provenance(row))
    except Exception:  # noqa: BLE001
        pass
    return None, False


def _lookup_market_cap(db: Session, symbol: str) -> Optional[float]:
    """Market cap in ABSOLUTE rupees (matches statement units)."""
    return _lookup_market_cap_info(db, symbol)[0]


def _lookup_sector(db: Session, symbol: str) -> tuple[Optional[str], Optional[str]]:
    try:
        from ..models import StockMomentum

        row = db.execute(
            select(StockMomentum).where(StockMomentum.symbol == symbol)
        ).scalar_one_or_none()
        if row:
            return getattr(row, "sector", None), getattr(row, "industry", None)
    except Exception:  # noqa: BLE001
        pass
    return None, None


_YAHOO_TTL_S = 600.0  # 10 min
_YAHOO_TIMEOUT_S = 3.0  # per exchange attempt (hard; worker is abandoned, not joined)
_YAHOO_BUDGET_S = 5.0  # total wall-clock budget per symbol
_YAHOO_CACHE: dict[str, tuple[float, tuple[Optional[float], Optional[float]]]] = {}
_YAHOO_CACHE_LOCK = threading.Lock()


def clear_yahoo_cache() -> None:
    with _YAHOO_CACHE_LOCK:
        _YAHOO_CACHE.clear()


# Version bump (QUALITY_SCORES_VERSION): start every process with empty caches.
clear_yahoo_cache()


def _fetch_yahoo_ev_ebitda(symbol: str) -> tuple[Optional[float], Optional[float]]:
    """Best-effort Yahoo EV + EBITDA. Never raises, hard-bounded, TTL-cached.

    Results (including misses) are cached per symbol for ``_YAHOO_TTL_S`` so
    repeated calls never re-hit the network. The worker thread is abandoned on
    timeout (``shutdown(wait=False)``) — a ``with`` block would join it and
    defeat the timeout.
    """
    import time
    from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout

    key = (symbol or "").strip().upper()
    now = time.monotonic()
    with _YAHOO_CACHE_LOCK:
        hit = _YAHOO_CACHE.get(key)
        if hit and now - hit[0] < _YAHOO_TTL_S:
            return hit[1]

    def _one(ysym: str) -> tuple[Optional[float], Optional[float]]:
        import yfinance as yf

        info = yf.Ticker(ysym).info or {}
        if not isinstance(info, dict):
            return None, None
        ev = info.get("enterpriseValue")
        ebitda = info.get("ebitda")
        return (
            float(ev) if ev is not None else None,
            float(ebitda) if ebitda is not None else None,
        )

    result: tuple[Optional[float], Optional[float]] = (None, None)
    deadline = now + _YAHOO_BUDGET_S
    try:
        from .yfinance_client import to_yf_symbol

        for exch in ("NSE", "BSE"):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            pool = ThreadPoolExecutor(max_workers=1)
            try:
                fut = pool.submit(_one, to_yf_symbol(key, exch))
                ev, ebitda = fut.result(timeout=min(_YAHOO_TIMEOUT_S, remaining))
                if ev is not None or ebitda is not None:
                    result = (ev, ebitda)
                    break
            except FuturesTimeout:
                continue
            except Exception:  # noqa: BLE001
                continue
            finally:
                pool.shutdown(wait=False)
    except Exception:  # noqa: BLE001
        result = (None, None)

    with _YAHOO_CACHE_LOCK:
        _YAHOO_CACHE[key] = (time.monotonic(), result)
    return result


def _ev_ebitda(
    db: Session,
    symbol: str,
    row: Any,
) -> tuple[Optional[float], list[str]]:
    """EV/EBITDA when enterprise value and EBITDA are derivable; else null."""
    gaps: list[str] = []
    ev, ebitda = _fetch_yahoo_ev_ebitda(symbol)

    # Fallback: EV ≈ market cap + LTD (no cash) — only if EBITDA already known
    if ev is None and ebitda is not None:
        mcap = _lookup_market_cap(db, symbol)
        ltd = _row_get(row, "long_term_debt")
        if mcap is not None and ltd is not None:
            ev = mcap + ltd
            gaps.append("ev_approx_mcap_plus_ltd_no_cash")
        else:
            gaps.append("enterprise_value")
    elif ev is None:
        gaps.append("enterprise_value")

    if ebitda is None:
        # Cannot derive EBITDA from EBIT alone without D&A
        gaps.append("ebitda")

    if ev is None or ebitda is None or ebitda == 0:
        return None, gaps
    return round(ev / ebitda, 4), gaps


def get_quality_scores(
    db: Session, symbol: str, *, allow_network: bool = True
) -> dict:
    """Load stored statements and return Piotroski + Altman + EV/EBITDA bundle.

    ``allow_network=False`` is DB-only: the live Yahoo EV/EBITDA lookup is
    skipped (``ev_ebitda`` is null, gap ``ev_skipped_no_network``). Use it for
    list/aggregate scans. With ``True`` the lookup is hard-bounded and cached.
    """
    ensure_table(db)
    plain = plain_symbol(symbol)
    rows = list(
        db.execute(
            select(FinancialStatementYear)
            .where(FinancialStatementYear.symbol == plain)
            .order_by(FinancialStatementYear.fiscal_year.desc())
        ).scalars().all()
    )

    sector, industry = _lookup_sector(db, plain)
    financial = is_financial_sector(sector, industry)
    data_gaps: list[str] = []
    fiscal_years = [int(r.fiscal_year) for r in rows]

    if not rows:
        data_gaps.append("no_financial_statements")

    pio = piotroski_f_score(rows)
    for g in pio.get("data_gaps") or []:
        if g not in data_gaps:
            data_gaps.append(g)

    market_cap, mcap_inferred = _lookup_market_cap_info(db, plain)
    altman: Optional[dict] = None
    exclusion: Optional[dict] = None

    if financial:
        exclusion = {
            "excluded": True,
            "reason": (
                "Banks/NBFCs/financials: classic Altman Z and several Piotroski "
                "liquidity tests are not meaningful (current assets/liabilities "
                "often absent; leverage definitions differ)."
            ),
            "sector": sector,
            "industry": industry,
            "altman_note": (
                "If forced, Altman Z'' (6.56·WC/TA + 3.26·RE/TA + 6.72·EBIT/TA + "
                "1.05·BE/TL) is the documented non-manufacturing variant — still "
                "unreliable for deposit-funded banks; scores flagged not scored."
            ),
        }
        data_gaps.append("financial_sector_excluded")
        # Still expose Piotroski with low confidence for transparency
    else:
        newest = rows[0] if rows else None
        if newest is not None:
            altman = altman_z(
                newest, market_cap, variant="classic", market_cap_inferred=mcap_inferred
            )
            for g in altman.get("data_gaps") or []:
                key = f"altman_{g}"
                if key not in data_gaps:
                    data_gaps.append(key)
        else:
            altman = altman_z(
                {"fiscal_year": None},
                market_cap,
                variant="classic",
                market_cap_inferred=mcap_inferred,
            )

    ev_ebitda = None
    if rows and not financial and not allow_network:
        data_gaps.append("ev_skipped_no_network")
    elif rows and not financial:
        ev_ebitda, ev_gaps = _ev_ebitda(db, plain, rows[0])
        for g in ev_gaps:
            if ev_ebitda is None and g not in data_gaps:
                data_gaps.append(g)

    tests_eval = int(pio.get("tests_evaluable") or 0)
    if financial:
        confidence = "Low"
    elif tests_eval >= 9 and altman and altman.get("z") is not None:
        confidence = "High"
    elif tests_eval >= 6:
        confidence = "Medium"
    else:
        confidence = "Low"

    return {
        "symbol": plain,
        "piotroski": {
            "score": pio.get("score"),
            "max_score": 9,
            "tests": pio.get("tests"),
            "tests_evaluable": tests_eval,
            "roa_denominator": pio.get("roa_denominator"),
            "labels": {
                "roa_positive": "ROA > 0",
                "ocf_positive": "OCF > 0",
                "roa_increasing": "ΔROA > 0",
                "accruals_quality": "OCF > Net Income",
                "leverage_decreasing": "ΔLeverage < 0",
                "current_ratio_increasing": "ΔCurrent ratio > 0",
                "no_dilution": "No share dilution",
                "gross_margin_increasing": "ΔGross margin > 0",
                "asset_turnover_increasing": "ΔAsset turnover > 0",
            },
        },
        "altman": altman,
        "ev_ebitda": ev_ebitda,
        "confidence": confidence,
        "data_gaps": data_gaps,
        "version": QUALITY_SCORES_VERSION,
        "fiscal_years_used": pio.get("fiscal_years_used") or fiscal_years[:2],
        "fiscal_years_available": fiscal_years,
        "sector": sector,
        "industry": industry,
        "financial_exclusion": exclusion,
    }
