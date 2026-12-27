"""Prove get_watchlist_metrics prefers StockUnifiedSnapshot KPIs with ReratingKpi fallback.

Isolated in-memory SQLite (StaticPool) — never touches real portfolio.db.
Run:
  cd backend && .venv/bin/python -c "
  import tests.test_watchlist_metrics_unified as t
  [getattr(t,n)() for n in dir(t) if n.startswith('test_')]
  print('ok')
  "
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import (
    StockFundamentals,
    DeliveryDailyMetric,
    InstitutionalMomentum,
    OhlcvDaily,
    ReratingKpi,
    StockMomentum,
    StockUnifiedSnapshot,
)
from app.services.momentum import RawMomentum, get_watchlist_metrics


def _mem_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(
        bind=engine,
        tables=[
            StockMomentum.__table__,
            StockFundamentals.__table__,  # sales / profit growth
            StockUnifiedSnapshot.__table__,
            ReratingKpi.__table__,
            InstitutionalMomentum.__table__,
            DeliveryDailyMetric.__table__,
            OhlcvDaily.__table__,
        ],
    )
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)()


def _raw(symbol: str) -> RawMomentum:
    return RawMomentum(
        symbol=symbol,
        yahoo_symbol=f"{symbol}.NS",
        last_price=100.0,
        previous_close=99.0,
        day_change=1.0,
        day_change_pct=1.01,
        volume=1_000_000.0,
        volume_1w_avg=900_000.0,
        volume_1m_avg=800_000.0,
        volume_3m_avg=700_000.0,
        delivery_pct=None,
        rsi=55.0,
        return_1w_pct=1.0,
        return_1m_pct=2.0,
        return_3m_pct=3.0,
        return_6m_pct=4.0,
        return_1y_pct=5.0,
        relative_volume=1.2,
        benchmark_relative_3m=0.01,
        sector="Test",
        delivery_participation=None,
        distance_from_52w_high=0.95,
        ema_alignment=0.7,
        breakout_strength=0.3,
        volatility_3m=20.0,
        drawdown_from_52w_high=5.0,
        return_from_52w_low_pct=10.0,
        return_from_26w_low_pct=8.0,
        prior_52w_low_completed=80.0,
        prior_26w_low_completed=85.0,
        sessions_near_52w_high=2,
        pullback_from_local_peak_60d_pct=3.0,
        max_drawdown_vs_trailing_52w_high_126d_pct=12.0,
        prior_52w_high_completed=110.0,
        avg_volume_1m=800_000.0,
        trend_3m=[98.0, 99.0, 100.0],
        ema_220_price=90.0,
        high_vol_days_30d=5,
        high_vol_days_20d=3,
        high_vol_days_10d=1,
        ema_50_price=95.0,
    )


class _FS:
    fundamental_score = 40.0
    quality_score = 41.0
    valuation_score = 42.0
    growth_score = 43.0
    governance_score = 44.0
    delivery_score = 45.0
    data_coverage = 0.8


def _seed_momentum(db: Session, symbol: str) -> None:
    db.add(
        StockMomentum(
            symbol=symbol,
            momentum_score=66.0,
            raw_momentum_score=70.0,
            previous_score=65.0,
            classification="Bullish",
            confidence_score=0.9,
            updated_at=datetime.now(timezone.utc),
        )
    )


def _seed_unified(
    db: Session,
    symbol: str,
    *,
    nms: Optional[float] = 77.0,
    nms_band: Optional[str] = "recognition",
    egr_ratio: Optional[float] = 1.5,
    egr_label: Optional[str] = "healthy",
    frgs: Optional[float] = 60.0,
    phase_label: Optional[str] = "Emerging",
    risk_label: Optional[str] = "Low",
    fundamental_score: Optional[float] = 88.0,
) -> None:
    db.add(
        StockUnifiedSnapshot(
            symbol=symbol,
            nms=nms,
            nms_band=nms_band,
            egr_ratio=egr_ratio,
            egr_label=egr_label,
            frgs=frgs,
            phase_label=phase_label,
            risk_label=risk_label,
            fundamental_score=fundamental_score,
            snapshot_built_at=datetime.now(timezone.utc),
        )
    )


def _seed_rerating(
    db: Session,
    symbol: str,
    *,
    nms: Optional[float] = 11.0,
    nms_band: Optional[str] = "weak",
    egr_ratio: Optional[float] = 0.2,
    egr_norm: Optional[float] = 15.0,
    egr_label: Optional[str] = "dangerous",
    frgs: Optional[float] = 20.0,
    frgs_confidence: Optional[str] = "Low",
    phase_label: Optional[str] = "Dormant",
    phase_confidence: Optional[str] = "High",
    risk_label: Optional[str] = "Severe",
    lifecycle_x: Optional[float] = 0.42,
    lifecycle_y: Optional[float] = 0.58,
    confidence: Optional[str] = "Medium",
) -> None:
    db.add(
        ReratingKpi(
            symbol=symbol,
            nms=nms,
            nms_band=nms_band,
            egr_ratio=egr_ratio,
            egr_norm=egr_norm,
            egr_label=egr_label,
            frgs=frgs,
            frgs_confidence=frgs_confidence,
            phase_label=phase_label,
            phase_confidence=phase_confidence,
            risk_label=risk_label,
            lifecycle_x=lifecycle_x,
            lifecycle_y=lifecycle_y,
            confidence=confidence,
            computed_at=datetime.now(timezone.utc),
        )
    )


def _run(db: Session, symbols: list[str]):
    raw = [_raw(s) for s in symbols]
    names = {s: s for s in symbols}
    with (
        patch("app.services.momentum._raw_metrics", return_value=(raw, names)),
        patch("app.services.momentum.get_fundamentals", return_value={}),
        patch(
            "app.services.momentum.compute_fundamental_scores",
            return_value={s: _FS() for s in symbols},
        ),
    ):
        return get_watchlist_metrics(db, symbols, force_refresh=False, bg_refresh_stale=False)


def test_prefers_unified_snapshot_kpis():
    db = _mem_session()
    try:
        _seed_momentum(db, "AAA")
        _seed_unified(db, "AAA")
        _seed_rerating(db, "AAA")  # deliberately different KPI values
        db.commit()

        m = _run(db, ["AAA"])[0]
        assert m.nms == 77.0, m.nms
        assert m.nms_band == "recognition"
        assert m.egr_ratio == 1.5
        assert m.egr_label == "healthy"
        assert m.frgs == 60.0
        assert m.phase_label == "Emerging"
        assert m.risk_label == "Low"
        assert m.fundamental_score == 88.0  # unified, not live compute (40)
        # snapshot-absent fields still from rerating_kpi
        assert m.egr_norm == 15.0
        assert m.frgs_confidence == "Low"
        assert m.phase_confidence == "High"
        assert m.lifecycle_x == 0.42
        assert m.lifecycle_y == 0.58
        assert m.rerating_confidence == "Medium"
        # price/momentum path unchanged
        assert m.last_price == 100.0
        assert m.momentum_score == 66.0
        assert m.return_1m_pct == 2.0
    finally:
        db.close()


def test_falls_back_to_rerating_when_unified_null_or_missing():
    db = _mem_session()
    try:
        _seed_momentum(db, "BBB")
        # Unified exists but KPI columns are NULL — must fall back.
        _seed_unified(
            db,
            "BBB",
            nms=None,
            nms_band=None,
            egr_ratio=None,
            egr_label=None,
            frgs=None,
            phase_label=None,
            risk_label=None,
            fundamental_score=None,
        )
        _seed_rerating(db, "BBB")
        # CCC: no unified row at all
        _seed_momentum(db, "CCC")
        _seed_rerating(
            db,
            "CCC",
            nms=33.0,
            nms_band="late_momentum",
            egr_label="fair",
            frgs=44.0,
            phase_label="Mature",
            risk_label="Medium",
            lifecycle_x=0.1,
            lifecycle_y=0.9,
        )
        db.commit()

        by = {m.symbol: m for m in _run(db, ["BBB", "CCC"])}

        b = by["BBB"]
        assert b.nms == 11.0
        assert b.nms_band == "weak"
        assert b.egr_label == "dangerous"
        assert b.frgs == 20.0
        assert b.phase_label == "Dormant"
        assert b.risk_label == "Severe"
        assert b.fundamental_score == 40.0  # live compute fallback
        assert b.lifecycle_x == 0.42

        c = by["CCC"]
        assert c.nms == 33.0
        assert c.nms_band == "late_momentum"
        assert c.egr_label == "fair"
        assert c.frgs == 44.0
        assert c.phase_label == "Mature"
        assert c.risk_label == "Medium"
        assert c.lifecycle_x == 0.1
        assert c.lifecycle_y == 0.9
        assert c.fundamental_score == 40.0
    finally:
        db.close()


def test_partial_unified_coalesce_per_field():
    """NULL fields on snapshot fall back individually; non-NULL stay preferred."""
    db = _mem_session()
    try:
        _seed_momentum(db, "DDD")
        _seed_unified(
            db,
            "DDD",
            nms=90.0,
            nms_band=None,  # fall back
            egr_ratio=2.0,
            egr_label=None,
            frgs=None,
            phase_label="Breakout",
            risk_label=None,
            fundamental_score=55.0,
        )
        _seed_rerating(
            db,
            "DDD",
            nms=1.0,
            nms_band="euphoric_risk",
            egr_ratio=0.1,
            egr_label="expensive",
            frgs=99.0,
            phase_label="Dormant",
            risk_label="High",
            lifecycle_x=0.7,
            lifecycle_y=0.3,
        )
        db.commit()

        m = _run(db, ["DDD"])[0]
        assert m.nms == 90.0
        assert m.nms_band == "euphoric_risk"
        assert m.egr_ratio == 2.0
        assert m.egr_label == "expensive"
        assert m.frgs == 99.0
        assert m.phase_label == "Breakout"
        assert m.risk_label == "High"
        assert m.fundamental_score == 55.0
        assert m.lifecycle_x == 0.7
        assert m.lifecycle_y == 0.3
    finally:
        db.close()


def test_each_stock_gets_its_own_growth_figures():
    db = _mem_session()
    for symbol, sales in (("AAA", 5.0), ("ZZZ", 60.0)):
        _seed_momentum(db, symbol)
        db.add(StockFundamentals(symbol=symbol, sales_growth=sales, profit_growth=sales + 1))
    db.commit()
    with (
        patch("app.services.momentum._raw_metrics", return_value=([_raw("AAA"), _raw("ZZZ")], {})),
        patch("app.services.momentum.compute_fundamental_scores", return_value={}),
    ):
        out = {m.symbol: (m.sales_growth, m.profit_growth) for m in get_watchlist_metrics(db, ["AAA", "ZZZ"])}
    assert out == {"AAA": (5.0, 6.0), "ZZZ": (60.0, 61.0)}
