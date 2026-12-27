"""Unit tests for sector_rotation (no pytest — run via import + test_* call).

Run:
  cd backend && .venv/bin/python -c \\
    "import tests.test_sector_rotation as t; \\
     [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import IndexHistoryCache, OhlcvDaily, PriceCache, StockUnifiedSnapshot
from app.services.sector_rotation import (
    METHODOLOGY,
    MIN_SECTOR_MEMBERS,
    _mean,
    _median,
    _parse_windows,
    _quadrant,
    _ret_at,
    _safe_div_ret,
    build_sector_rotation,
    build_sector_rotation_series,
)
from app.routers import sector_rotation as sector_rotation_router


def _engine():
    return create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )


def _session() -> Session:
    eng = _engine()
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng, autoflush=False, autocommit=False, future=True)()


def _seed_calendar(n: int = 90, tip: Optional[date] = None) -> list[date]:
    tip = tip or date(2026, 9, 30)
    # weekdays only-ish: just consecutive calendar days for determinism
    start = tip - timedelta(days=n - 1)
    return [start + timedelta(days=i) for i in range(n)]


def _add_ohlcv(db: Session, symbol: str, dates: list[date], closes: list[float]) -> None:
    assert len(dates) == len(closes)
    for d, c in zip(dates, closes):
        db.add(
            OhlcvDaily(
                symbol=symbol,
                trade_date=d,
                close=c,
                source="test",
            )
        )


def _nifty_json(dates: list[date], closes: list[float]) -> str:
    import json

    return json.dumps(
        [{"date": d.isoformat(), "close": c} for d, c in zip(dates, closes)]
    )


def test_parse_windows_and_helpers() -> None:
    assert _parse_windows(None) == [5, 10, 20]
    assert _parse_windows("5,10,20") == [5, 10, 20]
    assert _parse_windows("0,-1,7") == [7]
    assert abs((_safe_div_ret(110.0, 100.0) or 0) - 0.1) < 1e-12
    assert _safe_div_ret(100.0, 0.0) is None
    assert _mean([1.0, 3.0]) == 2.0
    assert _median([1.0, 2.0, 100.0]) == 2.0
    closes: list[Optional[float]] = [100.0, 105.0, 110.0]
    assert abs((_ret_at(closes, 2, 2) or 0) - 0.1) < 1e-9


def test_quadrant_rrg() -> None:
    assert _quadrant(0.02, 0.01) == "Leading"
    assert _quadrant(0.02, -0.01) == "Weakening"
    assert _quadrant(-0.02, -0.01) == "Lagging"
    assert _quadrant(-0.02, 0.01) == "Improving"
    assert _quadrant(None, 0.01) is None


def test_router_import_and_routes() -> None:
    assert sector_rotation_router.router.prefix == "/api/sector-rotation"
    paths = {getattr(r, "path", "") for r in sector_rotation_router.router.routes}
    assert "/api/sector-rotation" in paths or "/api/sector-rotation/" in paths
    assert any(str(p).endswith("/series") for p in paths)
    # static /series must be registered (param paths none in this router)
    assert "relative_strength" in METHODOLOGY
    assert "quadrant" in METHODOLOGY
    assert METHODOLOGY["ai_narrative"] is False


def test_build_synthetic_rotation() -> None:
    """Three sectors × ≥3 symbols; Tech outperforms NIFTY → Leading/high RS."""
    db = _session()
    dates = _seed_calendar(80)
    n = len(dates)

    # NIFTY flat-ish: +0.05% / day → ~4% over 20d
    nifty = [1000.0 * ((1.0005) ** i) for i in range(n)]
    db.add(
        IndexHistoryCache(
            symbol="^NSEI",
            range_key="1Y",
            data_json=_nifty_json(dates, nifty),
        )
    )

    def ramp(start: float, daily: float) -> list[float]:
        return [start * ((1.0 + daily) ** i) for i in range(n)]

    # Technology: strong (+0.3%/day) — 3 names
    for sym in ("T1", "T2", "T3"):
        _add_ohlcv(db, sym, dates, ramp(100.0, 0.003))
        db.add(StockUnifiedSnapshot(symbol=sym, sector="Technology"))

    # Healthcare: weak (−0.2%/day)
    for sym in ("H1", "H2", "H3"):
        _add_ohlcv(db, sym, dates, ramp(100.0, -0.002))
        db.add(StockUnifiedSnapshot(symbol=sym, sector="Healthcare"))

    # Industrials: mild (+0.1%/day) — 5 names so not thin-flagged
    for sym in ("I1", "I2", "I3", "I4", "I5"):
        _add_ohlcv(db, sym, dates, ramp(100.0, 0.001))
        db.add(StockUnifiedSnapshot(symbol=sym, sector="Industrials"))

    # Thin sector (2 names) — excluded
    for sym in ("R1", "R2"):
        _add_ohlcv(db, sym, dates, ramp(100.0, 0.0))
        db.add(StockUnifiedSnapshot(symbol=sym, sector="Real Estate"))

    # Extra ohlcv with no sector — coverage denominator
    _add_ohlcv(db, "NOSCTOR", dates, ramp(50.0, 0.0))

    db.commit()

    out = build_sector_rotation(db, windows="5,10,20")
    assert out["methodology"]["ai_narrative"] is False
    assert out["as_of"] == dates[-1].isoformat()
    assert out["windows"] == [5, 10, 20]
    assert out["primary_window"] == 20
    names = {s["sector"] for s in out["sectors"]}
    assert names == {"Technology", "Healthcare", "Industrials"}
    assert any(t["sector"] == "Real Estate" for t in out["thin_sectors"])

    by = {s["sector"]: s for s in out["sectors"]}
    assert by["Technology"]["windows"]["20"]["rank"] == 1
    assert by["Healthcare"]["windows"]["20"]["rank"] == 3
    assert by["Technology"]["rs_level"] is not None
    assert by["Technology"]["rs_level"] > 0
    assert by["Healthcare"]["rs_level"] is not None
    assert by["Healthcare"]["rs_level"] < 0
    assert by["Technology"]["quadrant"] in ("Leading", "Weakening", "Improving", "Lagging")
    assert by["Technology"]["member_count"] == 3
    assert by["Industrials"]["thin_coverage"] is False  # 5 members
    # Technology has exactly 3 → thin flag
    assert by["Technology"]["thin_coverage"] is True

    cov = out["coverage"]
    assert cov["ohlcv_symbols"] >= 13  # 3+3+5+2+1
    assert cov["with_sector"] >= 12
    assert "coverage_pct" in cov

    # Rank change defined for mature history
    assert by["Technology"]["windows"]["5"]["rank_change"] is not None


def test_series_synthetic() -> None:
    db = _session()
    dates = _seed_calendar(70)
    n = len(dates)
    nifty = [1000.0 * ((1.0004) ** i) for i in range(n)]
    db.add(
        IndexHistoryCache(
            symbol="^NSEI",
            range_key="1Y",
            data_json=_nifty_json(dates, nifty),
        )
    )
    for i, sym in enumerate(("A1", "A2", "A3")):
        closes = [100.0 * ((1.002) ** j) * (1 + 0.001 * i) for j in range(n)]
        _add_ohlcv(db, sym, dates, closes)
        db.add(StockUnifiedSnapshot(symbol=sym, sector="Technology"))
    db.commit()

    series = build_sector_rotation_series(db, sector="Technology", days=30, window=10)
    assert series["sector"] == "Technology"
    assert series["window"] == 10
    assert len(series["points"]) == 30
    assert series["points"][0]["date"] < series["points"][-1]["date"]
    assert series["points"][-1]["rs"] is not None
    assert "relative_ratio" in series["points"][0]
    assert series["methodology"] is METHODOLOGY or series["methodology"]["ai_narrative"] is False


def test_price_cache_sector_fallback() -> None:
    db = _session()
    dates = _seed_calendar(40)
    n = len(dates)
    nifty = [1000.0 + i for i in range(n)]
    db.add(
        IndexHistoryCache(
            symbol="^NSEI",
            range_key="1Y",
            data_json=_nifty_json(dates, nifty),
        )
    )
    for sym in ("P1", "P2", "P3"):
        _add_ohlcv(db, sym, dates, [100.0 + i for i in range(n)])
        db.add(PriceCache(symbol=f"{sym}.NS", sector="Utilities", price=100.0))
    db.commit()

    out = build_sector_rotation(db, windows=[5])
    secs = {s["sector"] for s in out["sectors"]}
    assert "Utilities" in secs
    assert out["coverage"]["sector_source_counts"]["price_cache"] >= 3


def test_min_members_constant() -> None:
    assert MIN_SECTOR_MEMBERS == 3
