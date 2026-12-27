"""Yearly & Quarterly Financial Results service for Stock Deep Dive.

Reads cached annual statements from ``financial_statement_year`` and quarterly
statements from ``financial_statement_quarter``, lazily fetching from Yahoo
Finance (with a strict timeout) when missing or stale (>7 days).

Returns clean ₹ Crore figures along with YoY % and QoQ % changes so the
Financials tab renders Tijori/Zerodha-grade Yearly & Quarterly charts and tables.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import pandas as pd
import yfinance as yf
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models_financials import (
    FinancialStatementQuarter,
    FinancialStatementYear,
    ensure_table,
)
from .symbols import plain_symbol
from .yfinance_client import to_yf_symbol

logger = logging.getLogger(__name__)

_FETCH_TIMEOUT_S = 20.0
_CACHE_TTL_DAYS = 7
_CRORE = 1e7

_FIN_ALIASES: dict[str, tuple[str, ...]] = {
    "revenue": ("Total Revenue", "Operating Revenue"),
    "ebit": ("Operating Income", "EBIT"),
    "net_income": ("Net Income", "Net Income Common Stockholders"),
    "eps": ("Diluted EPS", "Basic EPS"),
}
_BS_ALIASES: dict[str, tuple[str, ...]] = {
    "total_debt": ("Total Debt",),
    "long_term_debt": (
        "Long Term Debt",
        "Long Term Debt And Capital Lease Obligation",
    ),
}


def _cell(df: Optional[pd.DataFrame], aliases: tuple[str, ...], col: Any) -> Optional[float]:
    if df is None or df.empty or col not in df.columns:
        return None
    idx_map = {str(i).strip().lower(): i for i in df.index}
    for name in aliases:
        key = name.strip().lower()
        if key not in idx_map:
            continue
        try:
            val = df.loc[idx_map[key], col]
        except Exception:  # noqa: BLE001
            continue
        if val is None or (isinstance(val, float) and pd.isna(val)):
            continue
        try:
            return float(val)
        except (TypeError, ValueError):
            continue
    return None


def _period_label(ts: pd.Timestamp) -> str:
    return ts.strftime("%b %y")


def _to_cr(val: Optional[float]) -> Optional[float]:
    if val is None or pd.isna(val):
        return None
    cr = float(val) / _CRORE
    if abs(cr) >= 100:
        return round(cr, 1)
    return round(cr, 2)


def _pct_change(cur: Optional[float], prev: Optional[float]) -> Optional[float]:
    if cur is None or prev is None or prev == 0:
        return None
    # Avoid misleading sign inversions when prior base is tiny/negative
    if prev < 0 and cur > 0:
        return round(((cur - prev) / abs(prev)) * 100.0, 2)
    return round(((cur - prev) / abs(prev)) * 100.0, 2)


def _margin_pct(num: Optional[float], rev: Optional[float]) -> Optional[float]:
    if num is None or rev is None or rev <= 0:
        return None
    return round((num / rev) * 100.0, 2)


def _fetch_yf_statements(symbol: str) -> dict[str, list[dict[str, Any]]]:
    """Fetch quarterly & annual Revenue/EBIT/Profit/Debt/EPS from Yahoo (.NS then .BO)."""
    plain = plain_symbol(symbol)
    candidates = [to_yf_symbol(plain)]
    bo = f"{plain}.BO"
    if bo not in candidates:
        candidates.append(bo)

    for ticker_sym in candidates:
        try:
            t = yf.Ticker(ticker_sym)
            qf = getattr(t, "quarterly_financials", None)
            qb = getattr(t, "quarterly_balance_sheet", None)
            af = getattr(t, "financials", None)
            ab = getattr(t, "balance_sheet", None)

            quarters = _extract_quarterly(qf, qb)
            years = _extract_annual(af, ab)
            if quarters or years:
                return {"quarterly": quarters, "yearly": years}
        except Exception as exc:  # noqa: BLE001
            logger.debug("financials_quarterly yf %s failed: %s", ticker_sym, exc)
    return {"quarterly": [], "yearly": []}


def _extract_quarterly(
    qf: Optional[pd.DataFrame],
    qb: Optional[pd.DataFrame],
) -> list[dict[str, Any]]:
    cols: list[Any] = []
    for df in (qf, qb):
        if df is not None and not df.empty:
            for c in df.columns:
                if c not in cols:
                    cols.append(c)

    out: list[dict[str, Any]] = []
    for col in cols:
        try:
            ts = pd.Timestamp(col)
        except Exception:  # noqa: BLE001
            continue
        period_end = ts.strftime("%Y-%m-%d")
        rev = _cell(qf, _FIN_ALIASES["revenue"], col)
        ebit = _cell(qf, _FIN_ALIASES["ebit"], col)
        ni = _cell(qf, _FIN_ALIASES["net_income"], col)
        eps = _cell(qf, _FIN_ALIASES["eps"], col)
        td = _cell(qb, _BS_ALIASES["total_debt"], col)
        ltd = _cell(qb, _BS_ALIASES["long_term_debt"], col)
        if all(v is None for v in (rev, ebit, ni, td, ltd)):
            continue
        out.append(
            {
                "period_end": period_end,
                "period_label": _period_label(ts),
                "revenue": rev,
                "ebit": ebit,
                "net_income": ni,
                "total_debt": td,
                "long_term_debt": ltd,
                "eps": eps,
            }
        )
    out.sort(key=lambda r: r["period_end"])
    return out


def _extract_annual(
    af: Optional[pd.DataFrame],
    ab: Optional[pd.DataFrame],
) -> list[dict[str, Any]]:
    cols: list[Any] = []
    for df in (af, ab):
        if df is not None and not df.empty:
            for c in df.columns:
                if c not in cols:
                    cols.append(c)
    out: list[dict[str, Any]] = []
    for col in cols:
        try:
            ts = pd.Timestamp(col)
            fy = int(ts.year)
        except Exception:  # noqa: BLE001
            continue
        rev = _cell(af, _FIN_ALIASES["revenue"], col)
        ebit = _cell(af, _FIN_ALIASES["ebit"], col)
        ni = _cell(af, _FIN_ALIASES["net_income"], col)
        td = _cell(ab, _BS_ALIASES["total_debt"], col)
        ltd = _cell(ab, _BS_ALIASES["long_term_debt"], col)
        if all(v is None for v in (rev, ebit, ni, td, ltd)):
            continue
        out.append(
            {
                "fiscal_year": fy,
                "revenue": rev,
                "ebit": ebit,
                "net_income": ni,
                "total_debt": td,
                "long_term_debt": ltd,
            }
        )
    out.sort(key=lambda r: r["fiscal_year"])
    return out


def _is_stale(rows: list[Any]) -> bool:
    if not rows:
        return True
    latest: Optional[datetime] = None
    for r in rows:
        ts = getattr(r, "fetched_at", None)
        if ts is None:
            continue
        t = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        if latest is None or t > latest:
            latest = t
    if latest is None:
        return True
    return (datetime.now(timezone.utc) - latest) > timedelta(days=_CACHE_TTL_DAYS)


def _upsert_statements(db: Session, symbol: str, fetched: dict[str, list[dict[str, Any]]]) -> None:
    now = datetime.now(timezone.utc)
    for q in fetched.get("quarterly", []):
        existing = db.scalar(
            select(FinancialStatementQuarter).where(
                FinancialStatementQuarter.symbol == symbol,
                FinancialStatementQuarter.period_end == q["period_end"],
            )
        )
        if existing is None:
            db.add(
                FinancialStatementQuarter(
                    symbol=symbol,
                    period_end=q["period_end"],
                    period_label=q["period_label"],
                    revenue=q["revenue"],
                    ebit=q["ebit"],
                    net_income=q["net_income"],
                    total_debt=q["total_debt"],
                    long_term_debt=q["long_term_debt"],
                    eps=q["eps"],
                    fetched_at=now,
                )
            )
        else:
            existing.period_label = q["period_label"]
            for f in ("revenue", "ebit", "net_income", "total_debt", "long_term_debt", "eps"):
                if q[f] is not None:
                    setattr(existing, f, q[f])
            existing.fetched_at = now

    for y in fetched.get("yearly", []):
        existing_y = db.scalar(
            select(FinancialStatementYear).where(
                FinancialStatementYear.symbol == symbol,
                FinancialStatementYear.fiscal_year == y["fiscal_year"],
            )
        )
        if existing_y is None:
            db.add(
                FinancialStatementYear(
                    symbol=symbol,
                    fiscal_year=y["fiscal_year"],
                    revenue=y["revenue"],
                    ebit=y["ebit"],
                    net_income=y["net_income"],
                    total_debt=y["total_debt"],
                    long_term_debt=y["long_term_debt"],
                    fetched_at=now,
                )
            )
        else:
            for f in ("revenue", "ebit", "net_income", "total_debt", "long_term_debt"):
                if y[f] is not None:
                    setattr(existing_y, f, y[f])
            existing_y.fetched_at = now

    db.commit()


def _serialize_yearly(rows: list[FinancialStatementYear]) -> list[dict[str, Any]]:
    ordered = sorted(rows, key=lambda r: r.fiscal_year)
    by_year = {r.fiscal_year: r for r in ordered}
    out: list[dict[str, Any]] = []
    for r in ordered:
        prev = by_year.get(r.fiscal_year - 1)
        debt_raw = r.total_debt if r.total_debt is not None else r.long_term_debt
        prev_debt = (
            (prev.total_debt if prev.total_debt is not None else prev.long_term_debt)
            if prev
            else None
        )
        out.append(
            {
                "period_key": f"FY{r.fiscal_year}",
                "label": f"Mar {r.fiscal_year}",
                "fiscal_year": r.fiscal_year,
                "revenue_cr": _to_cr(r.revenue),
                "operating_profit_cr": _to_cr(r.ebit),
                "net_profit_cr": _to_cr(r.net_income),
                "debt_cr": _to_cr(debt_raw),
                "opm_pct": _margin_pct(r.ebit, r.revenue),
                "npm_pct": _margin_pct(r.net_income, r.revenue),
                "eps": None,
                "yoy": {
                    "revenue_pct": _pct_change(r.revenue, prev.revenue if prev else None),
                    "operating_profit_pct": _pct_change(r.ebit, prev.ebit if prev else None),
                    "net_profit_pct": _pct_change(r.net_income, prev.net_income if prev else None),
                    "debt_pct": _pct_change(debt_raw, prev_debt),
                },
                "qoq": None,
            }
        )
    return out


def _find_yoy_quarter(
    ordered: list[FinancialStatementQuarter], idx: int
) -> Optional[FinancialStatementQuarter]:
    cur = ordered[idx]
    try:
        cur_dt = pd.Timestamp(cur.period_end)
    except Exception:  # noqa: BLE001
        return ordered[idx - 4] if idx >= 4 else None
    target_year = cur_dt.year - 1
    target_month = cur_dt.month
    for prev in ordered[:idx]:
        try:
            p_dt = pd.Timestamp(prev.period_end)
            if p_dt.year == target_year and abs(p_dt.month - target_month) <= 1:
                return prev
        except Exception:  # noqa: BLE001
            continue
    return ordered[idx - 4] if idx >= 4 else None


def _serialize_quarterly(rows: list[FinancialStatementQuarter]) -> list[dict[str, Any]]:
    ordered = sorted(rows, key=lambda r: r.period_end)
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(ordered):
        prev_q = ordered[idx - 1] if idx > 0 else None
        prev_y = _find_yoy_quarter(ordered, idx)
        debt_raw = r.total_debt if r.total_debt is not None else r.long_term_debt
        prev_q_debt = (
            (prev_q.total_debt if prev_q.total_debt is not None else prev_q.long_term_debt)
            if prev_q
            else None
        )
        prev_y_debt = (
            (prev_y.total_debt if prev_y.total_debt is not None else prev_y.long_term_debt)
            if prev_y
            else None
        )
        out.append(
            {
                "period_key": r.period_end,
                "label": r.period_label,
                "fiscal_year": None,
                "revenue_cr": _to_cr(r.revenue),
                "operating_profit_cr": _to_cr(r.ebit),
                "net_profit_cr": _to_cr(r.net_income),
                "debt_cr": _to_cr(debt_raw),
                "opm_pct": _margin_pct(r.ebit, r.revenue),
                "npm_pct": _margin_pct(r.net_income, r.revenue),
                "eps": round(r.eps, 2) if r.eps is not None else None,
                "yoy": {
                    "revenue_pct": _pct_change(r.revenue, prev_y.revenue if prev_y else None),
                    "operating_profit_pct": _pct_change(r.ebit, prev_y.ebit if prev_y else None),
                    "net_profit_pct": _pct_change(r.net_income, prev_y.net_income if prev_y else None),
                    "debt_pct": _pct_change(debt_raw, prev_y_debt),
                },
                "qoq": {
                    "revenue_pct": _pct_change(r.revenue, prev_q.revenue if prev_q else None),
                    "operating_profit_pct": _pct_change(r.ebit, prev_q.ebit if prev_q else None),
                    "net_profit_pct": _pct_change(r.net_income, prev_q.net_income if prev_q else None),
                    "debt_pct": _pct_change(debt_raw, prev_q_debt),
                },
            }
        )
    return out


def get_stock_financials(
    db: Session,
    symbol: str,
    *,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Return cached or lazily-fetched Yearly & Quarterly financial results in ₹ Cr."""
    ensure_table(db)
    sym = plain_symbol(symbol)

    yearly_rows = list(
        db.scalars(
            select(FinancialStatementYear).where(FinancialStatementYear.symbol == sym)
        ).all()
    )
    quarterly_rows = list(
        db.scalars(
            select(FinancialStatementQuarter).where(FinancialStatementQuarter.symbol == sym)
        ).all()
    )

    needs_total_debt_backfill = bool(yearly_rows) and all(
        r.total_debt is None for r in yearly_rows
    )
    if force_refresh or _is_stale(quarterly_rows) or not yearly_rows or needs_total_debt_backfill:
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(_fetch_yf_statements, sym)
                fetched = fut.result(timeout=_FETCH_TIMEOUT_S)
            if fetched["quarterly"] or fetched["yearly"]:
                _upsert_statements(db, sym, fetched)
                yearly_rows = list(
                    db.scalars(
                        select(FinancialStatementYear).where(
                            FinancialStatementYear.symbol == sym
                        )
                    ).all()
                )
                quarterly_rows = list(
                    db.scalars(
                        select(FinancialStatementQuarter).where(
                            FinancialStatementQuarter.symbol == sym
                        )
                    ).all()
                )
        except FuturesTimeout:
            logger.warning("financials_quarterly timeout for %s", sym)
        except Exception as exc:  # noqa: BLE001
            logger.warning("financials_quarterly fetch failed for %s: %s", sym, exc)

    yearly = _serialize_yearly(yearly_rows)
    quarterly = _serialize_quarterly(quarterly_rows)

    return {
        "symbol": sym,
        "currency": "INR",
        "unit": "Cr",
        "yearly": yearly,
        "quarterly": quarterly,
        "source": "yahoo_financials",
    }


# ── Earnings-miss history (feeds exit_logic "repeated_earnings_misses") ──────────

def quarterly_yoy_profit_growth(db: Session, symbol: str) -> list[float]:
    """Year-on-year net-income growth (%) per quarter, oldest -> newest, from CACHED rows only.

    A quarter counts only when its year-ago quarter exists and had positive profit (growth over a
    zero/negative base is meaningless). Never fetches; returns [] when nothing is cached.
    """
    sym = plain_symbol(symbol)
    rows = list(
        db.scalars(
            select(FinancialStatementQuarter)
            .where(FinancialStatementQuarter.symbol == sym)
            .order_by(FinancialStatementQuarter.period_end)
        ).all()
    )
    out: list[float] = []
    for i, cur in enumerate(rows):
        prev = _find_yoy_quarter(rows, i)
        if prev is None or cur.net_income is None or prev.net_income is None or prev.net_income <= 0:
            continue
        out.append(round((cur.net_income - prev.net_income) / prev.net_income * 100.0, 1))
    return out


def refresh_holdings_quarterlies(db: Session) -> dict[str, int]:
    """Weekly job: keep quarterly statements fresh for every held symbol (TTL logic in get_stock_financials)."""
    from ..models import Holding

    symbols = sorted({plain_symbol(h.symbol) for h in db.scalars(select(Holding)).all() if h.symbol})
    ok = failed = 0
    for sym in symbols:
        try:
            get_stock_financials(db, sym)
            ok += 1
        except Exception as exc:  # noqa: BLE001
            failed += 1
            logger.warning("quarterly refresh failed for %s: %s", sym, exc)
    logger.info("holdings quarterly refresh: %d ok, %d failed (of %d)", ok, failed, len(symbols))
    return {"symbols": len(symbols), "ok": ok, "failed": failed}
