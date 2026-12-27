from __future__ import annotations

import logging
import threading
from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, Optional

import pandas as pd
import yfinance as yf
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import OhlcvDaily, PriceCache
from . import market_calendar
from .yfinance_client import to_yf_symbol

logger = logging.getLogger(__name__)


def clean_symbols(symbols: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in symbols:
        s = (raw or "").strip().upper()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def _download_daily(yahoo_symbols: list[str], start: date) -> pd.DataFrame:
    if not yahoo_symbols:
        return pd.DataFrame()
    try:
        data = yf.download(
            tickers=" ".join(yahoo_symbols),
            start=start.isoformat(),
            progress=False,
            auto_adjust=False,
            group_by="column",
            threads=True,
        )
    except Exception as e:
        logger.warning("MarketDataService yfinance OHLCV download failed: %s", e)
        return pd.DataFrame()
    if data.empty:
        return pd.DataFrame()
    data.index = pd.to_datetime(data.index).tz_localize(None).normalize()
    return data


def _field_series(data: pd.DataFrame, yahoo_symbol: str, field: str) -> pd.Series:
    if data.empty:
        return pd.Series(dtype=float)
    if isinstance(data.columns, pd.MultiIndex):
        lv0 = set(data.columns.get_level_values(0))
        lv1 = set(data.columns.get_level_values(1))
        if field in lv0 and yahoo_symbol in lv1:
            return data[(field, yahoo_symbol)].dropna()
        if yahoo_symbol in lv0 and field in lv1:
            return data[(yahoo_symbol, field)].dropna()
        return pd.Series(dtype=float)
    if field not in data.columns:
        return pd.Series(dtype=float)
    return data[field].dropna()


NSE_CLOSE_UTC = time(10, 0)  # 15:30 IST


def _with_fallback_close(
    close: pd.Series,
    high_s: pd.Series,
    low_s: pd.Series,
    quote: Optional[tuple[Optional[float], Optional[datetime]]],
) -> pd.Series:
    """Fill a missing Close on the LATEST bar from the cached live quote.

    Yahoo sometimes returns the latest session with Open/High/Low/Volume but Close=NaN
    (seen for the 18 Dec 2026 bar). The row was then skipped and a partial intraday bar
    saved earlier stayed in the DB. Only fills when the quote was fetched after that
    session's close (15:30 IST) and lies inside the day's high-low range.
    """
    if quote is None or high_s.empty or low_s.empty:
        return close
    last = high_s.index.max()
    if not close.empty and close.index.max() >= last:
        return close
    price, fetched = quote
    hi, lo = high_s.get(last), low_s.get(last)
    if price is None or fetched is None or hi is None or lo is None:
        return close
    tol = 0.001 * float(price)  # Yahoo floats: 909.549988 vs quote 909.55
    if not (float(lo) - tol <= float(price) <= float(hi) + tol):
        return close
    fetched_utc = fetched.astimezone(timezone.utc).replace(tzinfo=None) if fetched.tzinfo else fetched
    last_day = last.date() if hasattr(last, "date") else last
    if fetched_utc < datetime.combine(last_day, NSE_CLOSE_UTC):
        return close
    return pd.concat([close, pd.Series([float(price)], index=[last])])


def _cached_quotes(db: Session, yahoo_symbols: Iterable[str]) -> dict[str, tuple[Optional[float], Optional[datetime]]]:
    syms = list(yahoo_symbols)
    if not syms:
        return {}
    try:
        rows = db.execute(
            select(PriceCache.symbol, PriceCache.price, PriceCache.fetched_at).where(PriceCache.symbol.in_(syms))
        ).all()
    except Exception as e:  # noqa: BLE001 - fallback only, never block the upsert
        logger.warning("price_cache lookup for close fallback failed: %s", type(e).__name__)
        return {}
    return {r[0]: (r[1], r[2]) for r in rows}


def junk_bar_filter(close: pd.Series, volume: pd.Series):
    """Return ``skip(symbol, index, open, high, low, close, volume)`` for one symbol's download.

    Yahoo writes flat, zero-volume bars that are not trades: on NSE holidays, sometimes at the pre-split price
    (KMEW 2869 on 14 Sep 2026 against a real 500), and on some open days at nonsense values (TANFACIND 14.45
    against 3500). With no trade the price cannot have moved, so both are dropped. Weekend special sessions
    carry volume and are kept.
    """
    traded = close[volume.reindex(close.index).fillna(0) > 0]
    nearest = traded.reindex(close.index).ffill().bfill()

    def skip(symbol: str, idx, o, h, low, c, v) -> bool:
        if symbol.startswith("^") or v > 0 or not (o == h == low == c):
            return False
        if market_calendar.is_trading_day(idx.date()) is False:
            return True
        ref = nearest.get(idx)
        return bool(pd.notna(ref) and ref > 0 and abs(c / ref - 1) > 0.3)  # beyond any daily circuit limit

    return skip


def _upsert_downloaded(
    db: Session,
    plain_to_yahoo: dict[str, str],
    data: pd.DataFrame,
    *,
    source: str = "yahoo",
) -> None:
    if data.empty:
        return
    rows: list[OhlcvDaily] = []
    now = datetime.now(timezone.utc)
    quotes = _cached_quotes(db, plain_to_yahoo.values())
    for plain, ysym in plain_to_yahoo.items():
        high_s = _field_series(data, ysym, "High")
        low_s = _field_series(data, ysym, "Low")
        close = _with_fallback_close(_field_series(data, ysym, "Close"), high_s, low_s, quotes.get(ysym))
        if close.empty:
            continue
        open_s = _field_series(data, ysym, "Open")
        adj_s = _field_series(data, ysym, "Adj Close")
        vol_s = _field_series(data, ysym, "Volume")
        skip = junk_bar_filter(close, vol_s)
        for idx, close_v in close.items():
            trade_date = idx.date() if hasattr(idx, "date") else idx
            if skip(plain, idx, open_s.get(idx), high_s.get(idx), low_s.get(idx), close_v, vol_s.get(idx, 0)):
                continue
            rows.append(
                OhlcvDaily(
                    symbol=plain,
                    trade_date=trade_date,
                    open=float(open_s.get(idx)) if idx in open_s else None,
                    high=float(high_s.get(idx)) if idx in high_s else None,
                    low=float(low_s.get(idx)) if idx in low_s else None,
                    close=float(close_v),
                    adjusted_close=float(adj_s.get(idx)) if idx in adj_s else float(close_v),
                    volume=float(vol_s.get(idx)) if idx in vol_s else None,
                    source=source,
                    corporate_action_adjusted=True,
                    fetched_at=now,
                )
            )
    if not rows:
        return
    # Atomic insert-or-update. The old "SELECT then INSERT" let two concurrent writers (the 15-min basket job, a
    # background refresh, a restarting process) both decide a candle was missing and collide on the UNIQUE
    # (symbol, trade_date, source) key, which aborted the whole batch.
    values = [
        {
            "symbol": r.symbol, "trade_date": r.trade_date, "open": r.open, "high": r.high, "low": r.low,
            "close": r.close, "adjusted_close": r.adjusted_close, "volume": r.volume, "source": r.source,
            "corporate_action_adjusted": r.corporate_action_adjusted, "fetched_at": r.fetched_at,
        }
        for r in rows
    ]
    for k in range(0, len(values), 500):
        stmt = sqlite_insert(OhlcvDaily).values(values[k:k + 500])
        db.execute(
            stmt.on_conflict_do_update(
                index_elements=["symbol", "trade_date", "source"],
                set_={c: stmt.excluded[c] for c in (
                    "open", "high", "low", "close", "adjusted_close", "volume",
                    "corporate_action_adjusted", "fetched_at")},
            )
        )
    db.commit()


def get_daily_ohlcv(
    db: Session,
    symbols: Iterable[str],
    *,
    lookback_days: int = 430,
    source: str = "yahoo",
    force_refresh: bool = False,
    serve_stale: bool = False,
) -> dict[str, pd.DataFrame]:
    """Return cached daily OHLCV frames keyed by app symbol.

    This is the central market data path for analytics. It keeps historical
    data reproducible and makes future source reconciliation/corporate action
    checks possible.

    When ``serve_stale=True`` and rows are stale, cached DB bars are returned
    immediately without blocking on Yahoo; a background job downloads fresh OHLCV
    for those symbols (same pattern as ``get_quotes(..., serve_stale=True)``).
    """
    cleaned = clean_symbols(symbols)
    if not cleaned:
        return {}
    start = date.today() - timedelta(days=lookback_days)
    cached = db.scalars(
        select(OhlcvDaily).where(
            OhlcvDaily.symbol.in_(cleaned),
            OhlcvDaily.trade_date >= start,
            OhlcvDaily.source == source,
        )
    ).all()
    latest_by_symbol: dict[str, Optional[date]] = {s: None for s in cleaned}
    earliest_by_symbol: dict[str, Optional[date]] = {s: None for s in cleaned}
    for row in cached:
        prev = latest_by_symbol.get(row.symbol)
        if prev is None or row.trade_date > prev:
            latest_by_symbol[row.symbol] = row.trade_date
        first = earliest_by_symbol.get(row.symbol)
        if first is None or row.trade_date < first:
            earliest_by_symbol[row.symbol] = row.trade_date
    stale_symbols = [
        s
        for s in cleaned
        if force_refresh
        or latest_by_symbol.get(s) is None
        or earliest_by_symbol.get(s) is None
        or earliest_by_symbol[s] > start + timedelta(days=7)
        or (date.today() - latest_by_symbol[s]).days >= 2  # refresh when 2+ days behind (catches Mon→Wed gap)
    ]
    if stale_symbols:
        # Symbols with no OHLCV rows at all must still download synchronously so the
        # first paint is not empty. "Out of date but present" bars refresh in background.
        cold = [
            s
            for s in stale_symbols
            if latest_by_symbol.get(s) is None or earliest_by_symbol.get(s) is None
        ]
        stale_only = [s for s in stale_symbols if s not in cold]

        if serve_stale and not force_refresh and stale_only:

            def _bg_ohlcv() -> None:
                try:
                    with SessionLocal() as bg_db:
                        get_daily_ohlcv(
                            bg_db,
                            stale_only,
                            lookback_days=lookback_days,
                            source=source,
                            force_refresh=True,
                        )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Background OHLCV refresh failed: %s", exc)

            threading.Thread(target=_bg_ohlcv, daemon=True, name="ohlcv-refresh").start()

        block_syms = cold if serve_stale and not force_refresh else stale_symbols

        if block_syms:
            plain_to_yahoo = {
                s: to_yf_symbol(s) if not s.startswith("^") else s for s in block_syms
            }
            data = _download_daily(list(plain_to_yahoo.values()), start)
            _upsert_downloaded(db, plain_to_yahoo, data, source=source)

            # Yahoo sometimes has history on only one of .NS / .BO for thin names.
            missing_plain = [
                plain
                for plain, ysym in plain_to_yahoo.items()
                if not plain.startswith("^")
                and _field_series(data, ysym, "Close").empty
            ]
            for plain in missing_plain:
                ysym = plain_to_yahoo[plain]
                alt = (
                    f"{plain}.BO"
                    if ysym.endswith(".NS")
                    else (f"{plain}.NS" if ysym.endswith(".BO") else ysym)
                )
                if alt == ysym:
                    continue
                data_alt = _download_daily([alt], start)
                _upsert_downloaded(db, {plain: alt}, data_alt, source=source)

            cached = db.scalars(
                select(OhlcvDaily).where(
                    OhlcvDaily.symbol.in_(cleaned),
                    OhlcvDaily.trade_date >= start,
                    OhlcvDaily.source == source,
                )
            ).all()

    by_symbol: dict[str, list[OhlcvDaily]] = {s: [] for s in cleaned}
    for row in cached:
        by_symbol.setdefault(row.symbol, []).append(row)
    result: dict[str, pd.DataFrame] = {}
    for symbol, rows in by_symbol.items():
        if not rows:
            result[symbol] = pd.DataFrame()
            continue
        rows_sorted = sorted(rows, key=lambda r: r.trade_date)
        frame = pd.DataFrame(
            {
                "Open": [r.open for r in rows_sorted],
                "High": [r.high for r in rows_sorted],
                "Low": [r.low for r in rows_sorted],
                "Close": [r.adjusted_close if r.adjusted_close is not None else r.close for r in rows_sorted],
                "RawClose": [r.close for r in rows_sorted],
                "Volume": [r.volume for r in rows_sorted],
            },
            index=pd.to_datetime([r.trade_date for r in rows_sorted]),
        )
        frame = frame.dropna(how="all")
        # when the latest bar was saved: an intraday bar holds volume only up to that moment
        frame.attrs["last_fetched_at"] = rows_sorted[-1].fetched_at
        result[symbol] = frame
    return result
