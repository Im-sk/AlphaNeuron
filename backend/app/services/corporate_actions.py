from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Iterable

import yfinance as yf
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import CorporateAction, Holding, OhlcvDaily, SymbolAlias, Trade, WatchlistItem
from ..models_signal_track import SignalEpisode
from .market_data import _download_daily, _field_series, _upsert_downloaded
from .yfinance_client import to_yf_symbol

logger = logging.getLogger(__name__)


def resolve_symbol_alias(db: Session, symbol: str) -> str:
    current = symbol.strip().upper()
    seen: set[str] = set()
    while current and current not in seen:
        seen.add(current)
        row = db.scalar(select(SymbolAlias).where(SymbolAlias.old_symbol == current))
        if row is None:
            return current
        current = row.new_symbol
    return symbol.strip().upper()


def refresh_corporate_actions(db: Session, symbols: Iterable[str]) -> dict[str, int]:
    """Best-effort corporate action ingestion.

    Today this uses Yahoo actions as a lightweight source. The table is designed
    for future NSE/BSE action feeds and symbol-change ingestion.
    """
    attempted = 0
    written = 0
    for raw in symbols:
        symbol = raw.strip().upper()
        if not symbol:
            continue
        attempted += 1
        try:
            actions = yf.Ticker(to_yf_symbol(symbol)).actions
        except Exception as exc:  # noqa: BLE001
            logger.info("Corporate action fetch failed for %s: %s", symbol, exc)
            continue
        if actions is None or actions.empty:
            continue
        for idx, row in actions.iterrows():
            action_date: date = idx.date() if hasattr(idx, "date") else idx
            split = float(row.get("Stock Splits", 0) or 0)
            dividend = float(row.get("Dividends", 0) or 0)
            if split:
                action_type = "split"
                ratio = split
            elif dividend:
                action_type = "dividend"
                ratio = dividend
            else:
                continue
            existing = db.scalar(
                select(CorporateAction).where(
                    CorporateAction.symbol == symbol,
                    CorporateAction.action_date == action_date,
                    CorporateAction.action_type == action_type,
                    CorporateAction.source == "yahoo",
                )
            )
            if existing is None:
                db.add(
                    CorporateAction(
                        symbol=symbol,
                        action_date=action_date,
                        action_type=action_type,
                        ratio=ratio,
                        source="yahoo",
                        details_json=json.dumps({"raw": row.to_dict()}),
                        fetched_at=datetime.now(timezone.utc),
                    )
                )
                written += 1
    if written:
        db.commit()
    return {"attempted": attempted, "written": written}


RECENT_SPLIT_DAYS = 60


def followed_symbols(db: Session) -> list[str]:
    """Held, watched, traded or judged in the track record."""
    out: set[str] = set()
    for model in (Holding, WatchlistItem, Trade, SignalEpisode):
        out |= {s.strip().upper() for s in db.scalars(select(model.symbol).distinct()) if s and s.strip()}
    return sorted(out)


def redownload_history(db: Session, symbol: str) -> bool:
    """Fetch the whole stored price history again, so older candles get the post-split price scale."""
    first = db.scalar(select(func.min(OhlcvDaily.trade_date)).where(
        OhlcvDaily.symbol == symbol, OhlcvDaily.source == "yahoo"))
    if first is None:
        return False
    ysym = to_yf_symbol(symbol)
    for candidate in (ysym, f"{symbol}.BO" if ysym.endswith(".NS") else f"{symbol}.NS"):
        data = _download_daily([candidate], first)
        if not _field_series(data, candidate, "Close").empty:
            _upsert_downloaded(db, {symbol: candidate}, data)
            return True
    return False


def refresh_and_repair(db: Session, symbols: Iterable[str] | None = None, *, today: date | None = None) -> dict:
    """Weekly job: record new splits/bonuses (Yahoo lists a bonus as a split) and re-download their history.

    Every split of the last ``RECENT_SPLIT_DAYS`` days is re-downloaded on each run, so a failed download or a
    late price adjustment by Yahoo is picked up the following week.
    """
    symbols = list(symbols) if symbols is not None else followed_symbols(db)
    result = refresh_corporate_actions(db, symbols)
    cutoff = (today or date.today()) - timedelta(days=RECENT_SPLIT_DAYS)
    recent = sorted(db.scalars(select(CorporateAction.symbol).where(
        CorporateAction.action_type == "split", CorporateAction.action_date >= cutoff,
        CorporateAction.symbol.in_(symbols)).distinct()))
    repaired = [s for s in recent if redownload_history(db, s)]
    logger.info("corporate_actions: %d symbols checked, %d new actions, history re-downloaded for %s",
                result["attempted"], result["written"], repaired or "none")
    return {**result, "recent_splits": recent, "repaired": repaired}
