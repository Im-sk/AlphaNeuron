"""Ingest annual Yahoo financial statements into ``financial_statement_year``.

Uses yfinance Ticker.financials / balance_sheet / cashflow (annual).
Indian tickers: try .NS then .BO via ``to_yf_symbol`` conventions.

Never raises from ``ingest_financials``. Idempotent upsert on (symbol, fiscal_year).
Stops after 5 consecutive Yahoo failures. Hard per-symbol timeout + small delays.
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from datetime import datetime, timezone
from typing import Any, Optional

import pandas as pd
import yfinance as yf
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models_financials import FinancialStatementYear, ensure_table
from .yfinance_client import to_yf_symbol
from .symbols import plain_symbol
from app.services.numeric import safe_float

logger = logging.getLogger(__name__)

_PER_SYMBOL_TIMEOUT_S = 25.0
_INTER_SYMBOL_DELAY_S = 0.75
_MAX_CONSECUTIVE_FAILURES = 5

# Exact-label aliases only (no substring fuzzy — avoids "EBIT"⊂"Non Operating" traps).
_FIN_ALIASES: dict[str, tuple[str, ...]] = {
    "net_income": ("Net Income", "Net Income Common Stockholders"),
    "revenue": ("Total Revenue", "Operating Revenue"),
    "gross_profit": ("Gross Profit",),
    "ebit": ("EBIT", "Operating Income"),
    "ebitda": ("EBITDA", "Normalized EBITDA"),
}
_BS_ALIASES: dict[str, tuple[str, ...]] = {
    "total_assets": ("Total Assets",),
    "current_assets": ("Current Assets",),
    "current_liabilities": ("Current Liabilities",),
    "long_term_debt": (
        "Long Term Debt",
        "Long Term Debt And Capital Lease Obligation",
    ),
    "retained_earnings": ("Retained Earnings",),
    "total_liabilities": (
        "Total Liabilities Net Minority Interest",
        "Total Liabilities",
    ),
    "shares_outstanding": ("Ordinary Shares Number", "Share Issued"),
}
_CF_ALIASES: dict[str, tuple[str, ...]] = {
    "operating_cash_flow": (
        "Operating Cash Flow",
        "Cash Flow From Continuing Operating Activities",
    ),
}


def _cell(df: Optional[pd.DataFrame], aliases: tuple[str, ...], col) -> Optional[float]:
    if df is None or df.empty:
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
            return None
        try:
            return float(val)
        except (TypeError, ValueError):
            return None
    return None


def _fiscal_year(col) -> Optional[int]:
    try:
        ts = pd.Timestamp(col)
        return int(ts.year)
    except Exception:  # noqa: BLE001
        return None


def _extract_years(
    fin: Optional[pd.DataFrame],
    bs: Optional[pd.DataFrame],
    cf: Optional[pd.DataFrame],
) -> list[dict[str, Any]]:
    """Build per-fiscal-year field dicts from annual statement DataFrames."""
    cols: list[Any] = []
    for df in (fin, bs, cf):
        if df is not None and not df.empty:
            cols.extend(list(df.columns))
    # Unique columns sorted newest-first (yfinance usually already newest-first).
    seen: set[Any] = set()
    ordered: list[Any] = []
    for c in cols:
        if c in seen:
            continue
        seen.add(c)
        ordered.append(c)

    rows: list[dict[str, Any]] = []
    for col in ordered:
        fy = _fiscal_year(col)
        if fy is None:
            continue
        row: dict[str, Any] = {"fiscal_year": fy}
        for field, aliases in _FIN_ALIASES.items():
            if field == "ebitda":
                continue  # not persisted on model; used only for EV/EBITDA live
            row[field] = _cell(fin, aliases, col)
        for field, aliases in _BS_ALIASES.items():
            row[field] = _cell(bs, aliases, col)
        for field, aliases in _CF_ALIASES.items():
            row[field] = _cell(cf, aliases, col)
        # Keep year if at least one core field present
        core = (
            row.get("net_income"),
            row.get("total_assets"),
            row.get("revenue"),
            row.get("operating_cash_flow"),
        )
        if any(v is not None for v in core):
            rows.append(row)
    return rows


def _fetch_statements_raw(yf_symbol: str) -> dict[str, Any]:
    """Blocking Yahoo fetch — run inside a worker with a hard timeout."""
    t = yf.Ticker(yf_symbol)
    fin = t.financials
    bs = t.balance_sheet
    cf = t.cashflow
    info = t.info if isinstance(t.info, dict) else {}
    years = _extract_years(fin, bs, cf)
    meta = {
        "market_cap": _f(info.get("marketCap")),
        "enterprise_value": _f(info.get("enterpriseValue")),
        "ebitda_info": _f(info.get("ebitda")),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "shares_info": _f(info.get("sharesOutstanding")),
    }
    # Backfill shares from info when BS missing for a year
    if meta["shares_info"] is not None:
        for y in years:
            if y.get("shares_outstanding") is None:
                y["shares_outstanding"] = meta["shares_info"]
    return {"years": years, "meta": meta, "yf_symbol": yf_symbol}


def _f(v: Any) -> Optional[float]:
    return safe_float(v, reject_inf=False)


def _fetch_with_timeout(plain: str) -> dict[str, Any]:
    """Try .NS then .BO; hard timeout per attempt."""
    candidates = [
        to_yf_symbol(plain, "NSE"),
        to_yf_symbol(plain, "BSE"),
    ]
    # Dedupe if already suffixed
    seen: set[str] = set()
    uniq: list[str] = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            uniq.append(c)

    last_err: Optional[str] = None
    for ysym in uniq:
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(_fetch_statements_raw, ysym)
                data = fut.result(timeout=_PER_SYMBOL_TIMEOUT_S)
            if data.get("years"):
                return data
            last_err = "empty statements"
        except FuturesTimeout:
            last_err = f"timeout>{_PER_SYMBOL_TIMEOUT_S}s"
            logger.warning("financials_ingest: timeout %s", ysym)
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)[:180]
            logger.debug("financials_ingest: %s failed: %s", ysym, exc)
    raise RuntimeError(last_err or "yahoo fetch failed")


def _upsert_years(db: Session, symbol: str, years: list[dict[str, Any]]) -> int:
    plain = plain_symbol(symbol)
    now = datetime.now(timezone.utc)
    written = 0
    for y in years:
        fy = int(y["fiscal_year"])
        existing = db.execute(
            select(FinancialStatementYear).where(
                FinancialStatementYear.symbol == plain,
                FinancialStatementYear.fiscal_year == fy,
            )
        ).scalar_one_or_none()
        fields = {
            "net_income": y.get("net_income"),
            "total_assets": y.get("total_assets"),
            "operating_cash_flow": y.get("operating_cash_flow"),
            "long_term_debt": y.get("long_term_debt"),
            "current_assets": y.get("current_assets"),
            "current_liabilities": y.get("current_liabilities"),
            "shares_outstanding": y.get("shares_outstanding"),
            "revenue": y.get("revenue"),
            "gross_profit": y.get("gross_profit"),
            "retained_earnings": y.get("retained_earnings"),
            "ebit": y.get("ebit"),
            "total_liabilities": y.get("total_liabilities"),
            "fetched_at": now,
        }
        if existing is None:
            db.add(FinancialStatementYear(symbol=plain, fiscal_year=fy, **fields))
        else:
            for k, v in fields.items():
                setattr(existing, k, v)
        written += 1
    db.commit()
    return written


def _try_breaker() -> bool:
    """Return True if Yahoo circuit breaker is open (skip network)."""
    try:
        from ..errors import get_breaker

        breaker = get_breaker("yahoo_download", max_failures=3, cooldown_minutes=30)
        return bool(breaker.is_open)
    except Exception:  # noqa: BLE001
        return False


def _record_breaker(success: bool) -> None:
    try:
        from ..errors import get_breaker

        breaker = get_breaker("yahoo_download", max_failures=3, cooldown_minutes=30)
        if success:
            breaker.record_success()
        else:
            breaker.record_failure()
    except Exception:  # noqa: BLE001
        pass


def ingest_financials(
    db: Session,
    symbols: list[str],
    *,
    max_symbols: int = 30,
) -> dict:
    """Fetch + upsert annual statements for up to ``max_symbols``.

    Never raises. Returns a summary dict with per-symbol results.
    """
    ensure_table(db)
    t0 = time.time()
    cleaned: list[str] = []
    seen: set[str] = set()
    for s in symbols or []:
        plain = plain_symbol(str(s))
        if not plain or plain in seen:
            continue
        seen.add(plain)
        cleaned.append(plain)
    cleaned = cleaned[: max(0, int(max_symbols))]

    if _try_breaker():
        return {
            "ok": False,
            "error": "yahoo_download circuit breaker open",
            "symbols_requested": cleaned,
            "results": [],
            "elapsed_s": round(time.time() - t0, 2),
            "stopped_early": True,
            "consecutive_failures": 0,
        }

    results: list[dict[str, Any]] = []
    consecutive_failures = 0
    stopped_early = False

    for i, plain in enumerate(cleaned):
        if consecutive_failures >= _MAX_CONSECUTIVE_FAILURES:
            stopped_early = True
            break
        entry: dict[str, Any] = {
            "symbol": plain,
            "ok": False,
            "years_written": 0,
            "fiscal_years": [],
            "fields_missing": [],
            "error": None,
            "yf_symbol": None,
            "sector": None,
        }
        try:
            data = _fetch_with_timeout(plain)
            years = data.get("years") or []
            meta = data.get("meta") or {}
            entry["yf_symbol"] = data.get("yf_symbol")
            entry["sector"] = meta.get("sector")
            entry["industry"] = meta.get("industry")
            if not years:
                entry["error"] = "no annual statement years"
                consecutive_failures += 1
                _record_breaker(False)
            else:
                # Field coverage on newest year
                newest = years[0]
                required = [
                    "net_income",
                    "total_assets",
                    "operating_cash_flow",
                    "long_term_debt",
                    "current_assets",
                    "current_liabilities",
                    "shares_outstanding",
                    "revenue",
                    "gross_profit",
                    "retained_earnings",
                    "ebit",
                    "total_liabilities",
                ]
                entry["fields_missing"] = [f for f in required if newest.get(f) is None]
                n = _upsert_years(db, plain, years)
                entry["ok"] = True
                entry["years_written"] = n
                entry["fiscal_years"] = [int(y["fiscal_year"]) for y in years]
                consecutive_failures = 0
                _record_breaker(True)
        except Exception as exc:  # noqa: BLE001
            entry["error"] = str(exc)[:200]
            consecutive_failures += 1
            _record_breaker(False)
            logger.warning("financials_ingest: %s failed: %s", plain, exc)
        results.append(entry)
        if i < len(cleaned) - 1:
            time.sleep(_INTER_SYMBOL_DELAY_S)

    ok_n = sum(1 for r in results if r.get("ok"))
    return {
        "ok": ok_n > 0 and not stopped_early,
        "symbols_requested": cleaned,
        "symbols_done": len(results),
        "success_count": ok_n,
        "fail_count": len(results) - ok_n,
        "results": results,
        "elapsed_s": round(time.time() - t0, 2),
        "stopped_early": stopped_early,
        "consecutive_failures": consecutive_failures,
        "max_consecutive_failures": _MAX_CONSECUTIVE_FAILURES,
    }
