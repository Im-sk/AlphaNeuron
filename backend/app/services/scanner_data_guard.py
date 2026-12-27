"""Automatic data checks for the scanner inputs (runs every evening; no developer needed).

Each check guards against a real bug found on 2026-12-19:
  candles      latest daily candle stale (older than the last Nifty session) or saved before the
               15:30 IST close (partial volume/close). Heals by re-downloading those symbols once.
  relvol       median relative volume across the watchlist < 0.3x  -> volume data is partial.
  fundamentals impossible snapshot values (|margin| > 100 %, |growth| > 1000 %, ROE > 300 %).
  units        scanners re-scaling canonical percents (the "x100 twice" bug): Turnaround
               evidence must equal the stored snapshot value.
  benchmark    Nifty 50 candles (used by the Trend Template RS rule) missing or stale.

run_scanner_data_guard(db, heal=True) returns
  {"ok": bool, "checked_at": iso, "issues": [{check, severity, message, count, examples}], "healed": {...}}
Severity "error" = scanner output is unreliable; "warn" = degraded but usable.
The evening pipeline runs it with heal=True before the digest; the digest shows a one-line
"Data check" status so problems reach the user directly.
"""

from __future__ import annotations

import logging
import statistics
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import OhlcvDaily, StockUnifiedSnapshot

logger = logging.getLogger(__name__)

NSE_CLOSE_UTC = time(10, 0)  # 15:30 IST
SETTLE = timedelta(minutes=30)  # closing price / final volume settle by ~16:00 IST
BENCHMARK = "^NSEI"
RELVOL_MIN_MEDIAN = 0.3
MARGIN_MAX, GROWTH_MAX, ROE_MAX = 100.0, 1000.0, 300.0
UNITS_SAMPLE = 5
EXAMPLES = 6

last_guard_result: dict[str, Any] = {}


def _issue(check: str, severity: str, message: str, examples: list[str], count: Optional[int] = None) -> dict:
    return {"check": check, "severity": severity, "message": message,
            "count": len(examples) if count is None else count, "examples": examples[:EXAMPLES]}


def _naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


# ── checks ───────────────────────────────────────────────────────────────────
def _latest_bars(db: Session, symbols: list[str]) -> dict[str, tuple[date, Optional[datetime]]]:
    sub = (
        select(OhlcvDaily.symbol, func.max(OhlcvDaily.trade_date).label("d"))
        .where(OhlcvDaily.symbol.in_(symbols), OhlcvDaily.source == "yahoo", OhlcvDaily.close.isnot(None))
        .group_by(OhlcvDaily.symbol)
        .subquery()
    )
    rows = db.execute(
        select(OhlcvDaily.symbol, OhlcvDaily.trade_date, OhlcvDaily.fetched_at)
        .join(sub, (OhlcvDaily.symbol == sub.c.symbol) & (OhlcvDaily.trade_date == sub.c.d))
        .where(OhlcvDaily.source == "yahoo")
    ).all()
    return {s: (d, f) for s, d, f in rows}


def check_candles(db: Session, symbols: list[str], *,
                  now: Optional[datetime] = None) -> tuple[list[str], list[str], Optional[date]]:
    """(stale symbols, partial symbols, expected session date).

    A candle saved before the close is only "partial" once that session has closed; while the
    session is still running (until 15:30 IST + SETTLE) today's bar is expected to be in progress.
    """
    now_utc = _naive_utc(now) if now else datetime.now(timezone.utc).replace(tzinfo=None)
    bench = _latest_bars(db, [BENCHMARK]).get(BENCHMARK)
    expected = bench[0] if bench else None
    bars = _latest_bars(db, symbols)
    stale, partial = [], []
    for s in symbols:
        b = bars.get(s)
        if b is None:
            continue  # no history at all: not a freshness problem (new listing / delisted)
        d, fetched = b
        if expected and d < expected:
            stale.append(s)
            continue
        f = _naive_utc(fetched)
        close_dt = datetime.combine(d, NSE_CLOSE_UTC)
        if now_utc < close_dt + SETTLE:
            continue  # session still open: an in-progress bar is normal
        if f is not None and f < close_dt:
            partial.append(s)
    return stale, partial, expected


def check_benchmark(db: Session) -> Optional[dict]:
    bench = _latest_bars(db, [BENCHMARK]).get(BENCHMARK)
    if bench is None:
        return _issue("benchmark", "warn", "Nifty 50 candles missing: Stage 2 RS uses the watchlist rank only", [BENCHMARK])
    d, fetched = bench
    if (date.today() - d).days > 4:
        return _issue("benchmark", "warn", f"Nifty 50 candles stale (last {d.isoformat()})", [BENCHMARK])
    return None


def check_relvol(metrics: list[Any]) -> Optional[dict]:
    vals = [float(m.relative_volume) for m in metrics if getattr(m, "relative_volume", None) is not None]
    if len(vals) < 10:
        return None
    med = statistics.median(vals)
    if med < RELVOL_MIN_MEDIAN:
        return _issue("relvol", "error",
                      f"Relative volume median {med:.2f}x: today's volume looks partial, volume ranks unreliable",
                      [], count=len(vals))
    return None


def check_fundamentals(db: Session) -> Optional[dict]:
    rows = db.execute(
        select(StockUnifiedSnapshot.symbol, StockUnifiedSnapshot.operating_margin,
               StockUnifiedSnapshot.net_profit_margin, StockUnifiedSnapshot.sales_growth,
               StockUnifiedSnapshot.profit_growth, StockUnifiedSnapshot.roe)
    ).all()
    bad = []
    for sym, om, npm, sg, pg, roe in rows:
        if any(v is not None and abs(v) > MARGIN_MAX for v in (om, npm)) \
                or any(v is not None and abs(v) > GROWTH_MAX for v in (sg, pg)) \
                or (roe is not None and abs(roe) > ROE_MAX):
            bad.append(sym)
    if bad:
        return _issue("fundamentals", "warn", "Implausible fundamentals in the snapshot (check the source feed)", bad)
    return None


def check_units(db: Session) -> Optional[dict]:
    """Scanner evidence must equal the stored canonical percent (catches double scaling)."""
    from .turnaround_detector import evaluate_symbol

    snaps = db.scalars(
        select(StockUnifiedSnapshot).where(StockUnifiedSnapshot.operating_margin.isnot(None)).limit(UNITS_SAMPLE)
    ).all()
    bad = []
    for snap in snaps:
        try:
            res = evaluate_symbol(db, snap.symbol, snap=snap)
        except Exception as e:  # noqa: BLE001
            logger.warning("units check %s failed: %s", snap.symbol, type(e).__name__)
            continue
        ev = {}
        for c in res.get("all_criteria", []):
            ev.update(c.get("evidence") or {})
        got = ev.get("operating_margin_pct")
        if got is not None and abs(got - snap.operating_margin) > max(0.01, abs(snap.operating_margin) * 0.01):
            bad.append(f"{snap.symbol} {snap.operating_margin:.1f}->{got:.1f}")
    if bad:
        return _issue("units", "error", "Scanner re-scales stored percents (unit bug): Turnaround scores wrong", bad)
    return None


# ── runner ───────────────────────────────────────────────────────────────────
def _universe(db: Session) -> list[str]:
    from .turnaround_detector import _all_symbols

    return _all_symbols(db)


def _heal_candles(db: Session, symbols: list[str]) -> int:
    from .market_data import get_daily_ohlcv

    if not symbols:
        return 0
    frames = get_daily_ohlcv(db, symbols, lookback_days=10, force_refresh=True)
    return len(frames)


def run_scanner_data_guard(db: Session, *, heal: bool = True, metrics: Optional[list[Any]] = None) -> dict[str, Any]:
    """Run every check; each one fails independently. Never raises."""
    issues: list[dict] = []
    healed: dict[str, Any] = {}

    def safe(name: str, fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            logger.warning("data guard %s crashed: %s", name, type(e).__name__)
            issues.append(_issue(name, "warn", f"check could not run ({type(e).__name__})", []))
            return None

    symbols = safe("universe", lambda: _universe(db)) or []

    def candles() -> None:
        stale, partial, expected = check_candles(db, symbols)
        if heal and (stale or partial):
            healed["candles_refetched"] = _heal_candles(db, stale + partial)
            stale, partial, expected = check_candles(db, symbols)
        if partial:
            issues.append(_issue("candles", "error",
                                 "Latest candle saved before the close (partial volume/close)", partial))
        if stale:
            issues.append(_issue("candles", "warn",
                                 f"Candles older than the last session ({expected})", stale))

    safe("candles", candles)
    for name, fn in (("benchmark", lambda: check_benchmark(db)),
                     ("fundamentals", lambda: check_fundamentals(db)),
                     ("units", lambda: check_units(db))):
        res = safe(name, fn)
        if res:
            issues.append(res)
    if metrics is None:
        def _m():
            from .momentum import get_watchlist_metrics
            from .trend_template_scanner import _universe_symbols
            return get_watchlist_metrics(db, _universe_symbols(db, "watchlist"))
        metrics = safe("relvol", _m) or []
    res = safe("relvol", lambda: check_relvol(metrics))
    if res:
        issues.append(res)

    result = {
        "ok": not any(i["severity"] == "error" for i in issues),
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "issues": issues,
        "healed": healed,
    }
    last_guard_result.clear()
    last_guard_result.update(result)
    if issues:
        logger.warning("scanner data guard: %s", [(i["check"], i["severity"], i["count"]) for i in issues])
    else:
        logger.info("scanner data guard: all checks passed %s", healed or "")
    return result


def summary_line(result: dict[str, Any]) -> str:
    """One plain-text line for the digest."""
    if not result:
        return ""
    if not result["issues"]:
        healed = result.get("healed", {}).get("candles_refetched")
        return "✅ Data check passed" + (f" (re-fetched {healed} candles)" if healed else "")
    parts = []
    for i in result["issues"]:
        ex = ", ".join(i["examples"][:3])
        parts.append(f"{i['message']} [{i['count']}{': ' + ex if ex else ''}]")
    icon = "⚠️" if result["ok"] else "❌"
    return f"{icon} Data check: " + "; ".join(parts)
