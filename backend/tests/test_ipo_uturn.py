"""Unit tests for IPO U-turn scanner (no pytest — import + call test_*).

Uses isolated in-memory SQLite (StaticPool) — never the real portfolio.db.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import DeliveryDailyMetric, IPOListing, OhlcvDaily
from app.services.ipo_uturn import (
    Bar,
    classify_stage,
    scan_ipo_uturn,
    _ema5_rising,
    _ema_series,
)


def _mem_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        bind=engine,
        tables=[
            IPOListing.__table__,
            OhlcvDaily.__table__,
            DeliveryDailyMetric.__table__,
        ],
    )
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _bars_from_closes(
    closes: list[float],
    *,
    tip: date | None = None,
    highs: list[float] | None = None,
) -> list[Bar]:
    tip = tip or date(2026, 9, 30)
    start = tip - timedelta(days=len(closes) - 1)
    out: list[Bar] = []
    for i, c in enumerate(closes):
        h = highs[i] if highs is not None else c
        out.append(
            Bar(
                trade_date=start + timedelta(days=i),
                open=c,
                high=h,
                low=min(c, h) * 0.99,
                close=c,
                volume=100_000.0,
            )
        )
    return out


def test_ema_series_and_slope():
    closes = [10.0, 10.0, 10.0, 10.0, 10.0, 11.0, 12.0]
    emas = _ema_series(closes, 5)
    assert emas[4] is not None
    assert emas[-1] is not None and emas[-2] is not None
    assert emas[-1] > emas[-2]
    assert _ema5_rising(closes) is True
    assert _ema5_rising([12.0, 11.0, 10.0, 9.0, 8.0, 7.0]) is False


def test_stage_correcting():
    # ATH 100, then grind down to ~90 (−10%), still soft — no reclaim, flat/falling EMA
    closes = [80.0] * 5 + [100.0] + [98.0, 96.0, 94.0, 92.0, 91.0, 90.5, 90.0]
    highs = [80.0] * 5 + [100.0] + [98.0, 96.0, 94.0, 92.0, 91.0, 90.5, 90.0]
    res = classify_stage(_bars_from_closes(closes, highs=highs), min_corr=5, max_corr=15)
    assert res["ath"] == 100.0
    assert 5 <= (res["max_drawdown_from_ath_pct"] or 0) <= 15
    assert res["stage"] == "Correcting"
    assert res["uturn_confirmed"] is False


def test_stage_turning():
    # ATH 100, dip to 90, then bounce with rising EMA but still < 98
    base = [100.0] * 6
    dip = [95.0, 92.0, 90.0, 89.0, 88.0]  # ≤95
    bounce = [89.0, 90.5, 92.0, 93.5, 94.5, 95.5]  # rising, <98
    closes = base + dip + bounce
    highs = [100.0] * len(closes)
    highs[0] = 100.0
    res = classify_stage(_bars_from_closes(closes, highs=highs), min_corr=5, max_corr=15, uturn_lookback=20)
    assert res["had_dip_to_95"] is True
    assert res["ema5_rising"] is True
    assert res["last_close"] < 98.0
    assert res["stage"] == "Turning"


def test_stage_uturn_confirmed():
    # ATH 100, dip ≤95, reclaim ≥98 with rising EMA5
    base = [100.0] * 6
    dip = [96.0, 94.0, 92.0, 90.0, 89.0]
    reclaim = [90.0, 92.0, 94.0, 96.0, 97.5, 98.5]
    closes = base + dip + reclaim
    highs = [100.0] * len(closes)
    res = classify_stage(_bars_from_closes(closes, highs=highs), min_corr=5, max_corr=15, uturn_lookback=20)
    assert res["had_dip_to_95"] is True
    assert res["last_close"] >= 98.0
    assert res["ema5_rising"] is True
    assert res["stage"] == "U-turn confirmed"
    assert res["uturn_confirmed"] is True


def test_stage_broken():
    # ATH 100 → trough 80 (−20%)
    closes = [100.0] * 6 + [95.0, 90.0, 85.0, 82.0, 80.0, 81.0]
    highs = [100.0] * len(closes)
    res = classify_stage(_bars_from_closes(closes, highs=highs), min_corr=5, max_corr=15)
    assert (res["max_drawdown_from_ath_pct"] or 0) > 15
    assert res["stage"] == "Broken (>15%)"


def test_scan_db_synthetic_all_stages():
    db = _mem_session()
    tip = date(2026, 9, 30)
    listing = tip - timedelta(days=120)

    specs = [
        # Correcting
        (
            "CORR1",
            [80.0] * 5 + [100.0] + [98, 96, 94, 92, 91, 90.5, 90.0],
            [80.0] * 5 + [100.0] + [98, 96, 94, 92, 91, 90.5, 90.0],
        ),
        # Turning
        (
            "TURN1",
            [100.0] * 6 + [95, 92, 90, 89, 88] + [89, 90.5, 92, 93.5, 94.5, 95.5],
            [100.0] * (6 + 5 + 6),
        ),
        # U-turn
        (
            "UTURN1",
            [100.0] * 6 + [96, 94, 92, 90, 89] + [90, 92, 94, 96, 97.5, 98.5],
            [100.0] * (6 + 5 + 6),
        ),
        # Broken
        (
            "BROKE1",
            [100.0] * 6 + [95, 90, 85, 82, 80, 81],
            [100.0] * 12,
        ),
    ]

    for sym, closes, highs in specs:
        db.add(
            IPOListing(
                symbol=sym,
                company_name=f"{sym} Co",
                listing_date=listing,
                issue_price=50.0,
                exchange="NSE",
                source="test",
            )
        )
        start = tip - timedelta(days=len(closes) - 1)
        for i, c in enumerate(closes):
            db.add(
                OhlcvDaily(
                    symbol=sym,
                    trade_date=start + timedelta(days=i),
                    open=c,
                    high=highs[i],
                    low=min(c, highs[i]) * 0.99,
                    close=c,
                    volume=150_000.0,
                    source="test",
                )
            )
        # delivery for one symbol
        if sym == "UTURN1":
            for i in range(30):
                db.add(
                    DeliveryDailyMetric(
                        symbol=sym,
                        trade_date=tip - timedelta(days=29 - i),
                        delivery_pct=40.0 + (i * 0.5),
                        traded_quantity=1e5,
                        delivered_quantity=4e4,
                    )
                )
    db.commit()

    out = scan_ipo_uturn(db, lookback_days=365, min_corr=5, max_corr=15, limit=50)
    assert out["universe_count"] == 4
    stages = {c["symbol"]: c["stage"] for c in out["candidates"]}
    assert stages.get("CORR1") == "Correcting"
    assert stages.get("TURN1") == "Turning"
    assert stages.get("UTURN1") == "U-turn confirmed"
    assert stages.get("BROKE1") == "Broken (>15%)"
    assert out["by_stage"]["U-turn confirmed"] >= 1
    # U-turn should sort first
    assert out["candidates"][0]["stage"] == "U-turn confirmed"


def test_scan_empty_universe():
    db = _mem_session()
    out = scan_ipo_uturn(db)
    assert out["universe_count"] == 0
    assert out["candidate_count"] == 0
    assert out["candidates"] == []
