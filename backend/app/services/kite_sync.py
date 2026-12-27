"""Kite holdings + trades sync — shared by HTTP router and APScheduler."""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from zoneinfo import ZoneInfo

from ..models import Account, Holding, Trade
from ..schemas.common import KiteSyncResult
from . import kite_client as kc
from .kite_client import KiteClientError, merge_holdings_by_symbol, fetch_todays_cnc_positions
from .zerodha_csv import normalize_trading_symbol

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")


def _symbols_with_nested_mtf_qty(holdings_rows: list[dict]) -> set[str]:
    """Symbols where Kite /portfolio/holdings already folds MTF into ``mtf.quantity``.

    Those same MTF lots often reappear under /portfolio/positions (product MTF).
    Merging both **double-counts quantity** and **blends close_price** with a leg
    whose close can sit near LTP — day P&L % collapses (e.g. ~2% vs real ~7%).
    """
    out: set[str] = set()
    for h in holdings_rows:
        sym = normalize_trading_symbol(str(h.get("tradingsymbol", "")))
        if not sym:
            continue
        mtf_block = h.get("mtf") or {}
        if float(mtf_block.get("quantity") or 0) > 0:
            out.add(sym)
    return out


def _clean_order_id(raw: Any) -> str | None:
    """Kite order id as text, or None when absent (never the literal string "None")."""
    if raw is None:
        return None
    text = str(raw).strip()
    return None if not text or text.lower() == "none" else text


def is_likely_token_error(message: str) -> bool:
    low = message.lower()
    return (
        "incorrect" in low
        or "api_key" in low
        or "access_token" in low
        or ("token" in low and "invalid" in low)
        or ("session" in low and "expired" in low)
    )


def execute_kite_sync(
    db: Session,
    account_id: int,
    *,
    include_trades: bool = True,
    scheduled: bool = False,
) -> KiteSyncResult:
    """Pull holdings (and optionally trades) from Kite; updates session status + last_sync."""
    acc = db.get(Account, account_id)
    if acc is None:
        raise ValueError("Account not found")
    if not acc.kite_access_token:
        raise ValueError(
            "Connect this account in Kite first (open /api/kite/login?account_id=...)."
        )
    creds = kc.resolve_credentials_for_account(acc)
    if not creds:
        raise ValueError(
            "Kite API app credentials are missing for this account or server .env"
        )

    try:
        api_key = kc.api_key_for_session(acc, creds)
    except KiteClientError as e:
        raise ValueError(str(e)) from e

    try:
        raw = kc.fetch_holdings(api_key, acc.kite_access_token)
    except KiteClientError as e:
        msg = str(e)
        if is_likely_token_error(msg):
            acc.kite_session_status = "expired"
            db.commit()
        if scheduled:
            logger.warning("Scheduled Kite sync: holdings failed for account %s: %s", account_id, msg)
        raise

    # Fetch MTF positions and blend them into the holdings list so the same
    # merge logic produces a qty-weighted avg price per symbol.
    try:
        mtf_raw = kc.fetch_mtf_positions(api_key, acc.kite_access_token)
        if mtf_raw:
            nested_mtf_syms = _symbols_with_nested_mtf_qty(raw)
            filtered: list[dict[str, Any]] = []
            skipped_syms: list[str] = []
            for pos in mtf_raw:
                sym = normalize_trading_symbol(str(pos.get("tradingsymbol", "")))
                if sym in nested_mtf_syms:
                    skipped_syms.append(sym)
                    continue
                filtered.append(pos)
            if skipped_syms:
                logger.info(
                    "Kite sync account %s: skipped %d MTF /positions row(s) already "
                    "represented in /holdings ``mtf`` block: %s",
                    account_id,
                    len(skipped_syms),
                    ", ".join(sorted(set(skipped_syms))),
                )
            if filtered:
                logger.info(
                    "Kite sync account %s: merging %d MTF-only position row(s)",
                    account_id,
                    len(filtered),
                )
                raw = raw + filtered
    except KiteClientError as mtf_err:
        logger.warning(
            "Kite sync account %s: MTF positions fetch failed (non-fatal) — %s",
            account_id,
            mtf_err,
        )

    # Fetch CNC positions bought today (overnight_quantity == 0) that Zerodha
    # removes from /holdings t1_quantity after market close.  These are still
    # visible in /portfolio/positions and represent real open positions that
    # should appear in the portfolio right away (like Tickertape shows them).
    try:
        cnc_today = fetch_todays_cnc_positions(api_key, acc.kite_access_token)
        if cnc_today:
            # Already-settled symbols are in raw (from /holdings); skip those.
            settled_syms = {
                normalize_trading_symbol(str(h.get("tradingsymbol", "")))
                for h in raw
            }
            new_cnc: list[dict[str, Any]] = []
            for pos in cnc_today:
                sym = normalize_trading_symbol(str(pos.get("tradingsymbol", "")))
                if sym and sym not in settled_syms:
                    new_cnc.append(pos)
            if new_cnc:
                logger.info(
                    "Kite sync account %s: merging %d today's unsettled CNC position(s): %s",
                    account_id,
                    len(new_cnc),
                    ", ".join(normalize_trading_symbol(str(p.get("tradingsymbol", ""))) for p in new_cnc),
                )
                raw = raw + new_cnc
    except KiteClientError as cnc_err:
        logger.warning(
            "Kite sync account %s: CNC today positions fetch failed (non-fatal) — %s",
            account_id,
            cnc_err,
        )

    rows = merge_holdings_by_symbol(raw)
    db.query(Holding).filter(Holding.account_id == acc.id).delete()
    for m in rows:
        db.add(
            Holding(
                account_id=acc.id,
                symbol=str(m["symbol"]),
                quantity=float(m["quantity"]),
                avg_price=float(m["avg_price"]),
                isin=str(m["isin"]) if m.get("isin") else None,
                exchange=str(m.get("exchange") or "NSE")[:10],
                kite_last_price=m.get("kite_last_price"),
                kite_close_price=m.get("kite_close_price"),
                kite_quote_at=m.get("kite_quote_at"),
            )
        )

    trades_in = 0
    trades_skip = 0
    if include_trades:
        try:
            traw = kc.fetch_todays_trades(api_key, acc.kite_access_token)
        except KiteClientError as e:
            logger.warning("Kite trades: %s", e)
        else:
            existing_keys = {
                (t.trade_id, t.symbol)
                for t in db.scalars(
                    select(Trade).where(Trade.account_id == acc.id, Trade.trade_id.is_not(None))
                ).all()
            }
            for t in traw:
                sym = normalize_trading_symbol(str(t.get("tradingsymbol", "")))
                if not sym:
                    continue
                tid = str(t.get("trade_id") or "")
                if tid and (tid, sym) in existing_keys:
                    trades_skip += 1
                    continue
                side_raw = str(t.get("transaction_type", "")).upper()
                if side_raw.startswith("B"):
                    side = "BUY"
                elif side_raw.startswith("S"):
                    side = "SELL"
                else:
                    continue
                fts = t.get("fill_timestamp") or t.get("exchange_timestamp")
                td: date
                if isinstance(fts, str) and len(fts) >= 10:
                    try:
                        dtp = datetime.strptime(fts.strip()[:19], "%Y-%m-%d %H:%M:%S")
                        dtp = dtp.replace(tzinfo=IST)
                        td = dtp.date()
                    except ValueError:
                        td = date.today()
                else:
                    td = date.today()
                qty = float(t.get("quantity", 0) or t.get("filled", 0) or 0)
                price = float(t.get("average_price", 0) or 0)
                if qty <= 0 or price < 0:
                    continue
                db.add(
                    Trade(
                        account_id=acc.id,
                        symbol=sym,
                        trade_date=td,
                        side=side,
                        quantity=qty,
                        price=price,
                        order_id=_clean_order_id(t.get("order_id")),
                        trade_id=tid or None,
                    )
                )
                if tid:
                    existing_keys.add((tid, sym))
                trades_in += 1

    now = datetime.now(timezone.utc)
    acc.kite_session_status = "active"
    acc.kite_last_sync_at = now
    db.commit()

    # Keep today's holdings snapshot equal to the live (just-synced) holdings, so the
    # NAV chain never has to copy an old basket forward while Kite is connected.
    # Previously only the 16:00 job wrote it; when that job failed the Aug-19 basket
    # was frozen and reused for months.
    today_ist = now.astimezone(IST).date()
    if today_ist.weekday() < 5:
        try:
            from .holdings_snapshot import write_holdings_snapshot_for_account
            write_holdings_snapshot_for_account(db, acc.id, today_ist)
            db.commit()
        except Exception:  # noqa: BLE001 — never fail a sync because of the snapshot
            db.rollback()
            logger.exception("holdings snapshot after Kite sync failed (account %s)", acc.id)

    return KiteSyncResult(
        holdings_replaced=len(rows),
        trades_inserted=trades_in,
        trades_skipped=trades_skip,
    )
