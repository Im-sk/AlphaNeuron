"""Lane H2 — sector peer ranks + regime weight tilts for momentum scoring.

Isolated in-memory SQLite (StaticPool). Never touches real portfolio.db.

Run:
  cd backend && .venv/bin/python -c "
import tests.test_momentum_regime_weights as t
[getattr(t,n)() for n in dir(t) if n.startswith('test_')]
print('ok')
"
"""

from __future__ import annotations

import os
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import OhlcvDaily, PriceCache, StockMomentum, StockUnifiedSnapshot
from app.services import momentum as mom
from tests.fixtures_pie import make_momentum, make_session


def _set_flag(value: str | None) -> None:
    if value is None:
        os.environ.pop("MOMENTUM_REGIME_WEIGHTS", None)
    else:
        os.environ["MOMENTUM_REGIME_WEIGHTS"] = value


def _seed_ohlcv(db: Session, symbol: str, last_close: float, ret_3m: float, bars: int = 80) -> None:
    """Write daily closes so closes[-1]/closes[-63]-1 ≈ ret_3m."""
    base = last_close / (1.0 + ret_3m)
    start = date.today() - timedelta(days=bars + 5)
    for i in range(bars):
        t = i / (bars - 1)
        close = base + (last_close - base) * t
        db.add(
            OhlcvDaily(
                symbol=symbol.upper(),
                trade_date=start + timedelta(days=i),
                open=close,
                high=close,
                low=close,
                close=close,
                adjusted_close=close,
                volume=100_000,
                source="test",
            )
        )
    db.flush()


def _add_price_cache(db: Session, plain: str, sector: str) -> None:
    db.add(
        PriceCache(
            symbol=f"{plain.upper()}.NS",
            price=100.0,
            previous_close=100.0,
            sector=sector,
        )
    )
    db.flush()


def test_regime_flag_defaults_off() -> None:
    _set_flag(None)
    assert mom._regime_weights_enabled() is False
    _set_flag("false")
    assert mom._regime_weights_enabled() is False
    _set_flag("0")
    assert mom._regime_weights_enabled() is False


def test_regime_flag_accepts_truthy() -> None:
    for v in ("true", "TRUE", "1", "yes", "on"):
        _set_flag(v)
        assert mom._regime_weights_enabled() is True, v
    _set_flag("false")


def test_risk_off_tilts_documented_directions() -> None:
    price, comp = mom._weights_for_regime("Risk-Off")
    base_p, base_c = mom.PRICE_FACTOR_WEIGHTS_BASE, mom.COMPOSITE_WEIGHTS_BASE
    assert price["rank_1m"] < base_p["rank_1m"]
    assert price["rank_benchmark"] > base_p["rank_benchmark"]
    assert price["rank_ema"] > base_p["rank_ema"]
    assert price["rank_sector"] > base_p["rank_sector"]
    assert comp["price"] < base_c["price"]
    assert comp["institutional"] > base_c["institutional"]
    assert comp["delivery"] > base_c["delivery"]
    assert abs(sum(price.values()) - 1.0) < 1e-9
    assert abs(sum(comp.values()) - 1.0) < 1e-9


def test_risk_on_tilts_documented_directions() -> None:
    price, comp = mom._weights_for_regime("Risk-On")
    base_p, base_c = mom.PRICE_FACTOR_WEIGHTS_BASE, mom.COMPOSITE_WEIGHTS_BASE
    assert price["rank_1m"] > base_p["rank_1m"]
    assert price["rank_3m"] > base_p["rank_3m"]
    assert price["rank_benchmark"] < base_p["rank_benchmark"]
    assert comp["price"] > base_c["price"]
    assert comp["institutional"] < base_c["institutional"]
    assert abs(sum(price.values()) - 1.0) < 1e-9


def test_neutral_matches_base_weights() -> None:
    price, comp = mom._weights_for_regime("Neutral")
    for k, v in mom.PRICE_FACTOR_WEIGHTS_BASE.items():
        assert abs(price[k] - v) < 1e-12
    for k, v in mom.COMPOSITE_WEIGHTS_BASE.items():
        assert abs(comp[k] - v) < 1e-12


def test_thin_sector_falls_back_to_benchmark_rank() -> None:
    """< SECTOR_PEER_MIN peers → rank_sector == rank_benchmark."""
    _set_flag("false")
    db = make_session()
    try:
        make_momentum(
            db,
            "LONE",
            sector="Real Estate",
            return_3m=0.10,
            return_1m=0.05,
            return_6m=0.12,
            return_1y=0.20,
            relative_volume=1.2,
            distance_from_52w_high=0.9,
            ema_alignment=0.7,
            benchmark_relative_3m=0.04,
        )
        make_momentum(
            db,
            "PEER1",
            sector="Technology",
            return_3m=-0.05,
            return_1m=-0.02,
            return_6m=0.01,
            return_1y=0.05,
            relative_volume=0.8,
            distance_from_52w_high=0.7,
            ema_alignment=0.4,
            benchmark_relative_3m=-0.02,
        )
        make_momentum(
            db,
            "PEER2",
            sector="Technology",
            return_3m=0.20,
            return_1m=0.10,
            return_6m=0.25,
            return_1y=0.40,
            relative_volume=1.5,
            distance_from_52w_high=0.95,
            ema_alignment=1.0,
            benchmark_relative_3m=0.10,
        )
        db.commit()
        rows = list(db.scalars(select(StockMomentum)).all())
        ranks = mom._percentile_maps(db, rows)
        lone = ranks["LONE"]
        assert lone["rank_sector"] is not None
        assert lone["rank_benchmark"] is not None
        assert abs(lone["rank_sector"] - lone["rank_benchmark"]) < 1e-9
        assert abs(ranks["PEER1"]["rank_sector"] - ranks["PEER1"]["rank_benchmark"]) < 1e-9
    finally:
        db.close()


def test_expanded_peers_enable_native_sector_rank() -> None:
    """≥ SECTOR_PEER_MIN momentum peers → native sector ladder (not benchmark copy)."""
    _set_flag("false")
    db = make_session()
    try:
        for sym, ret in [
            ("UTILA", -0.10),
            ("UTILB", 0.05),
            ("UTILC", 0.15),
            ("UTILD", -0.02),
            ("UTILE", 0.20),
        ]:
            make_momentum(
                db,
                sym,
                sector="Utilities",
                return_3m=ret,
                return_1m=ret / 2,
                return_6m=ret,
                return_1y=ret,
                relative_volume=1.0,
                distance_from_52w_high=0.8,
                ema_alignment=0.5,
                benchmark_relative_3m=ret - 0.01,
            )
        db.commit()
        rows = list(db.scalars(select(StockMomentum)).all())
        ranks = mom._percentile_maps(db, rows)
        sector_ranks = [ranks[s]["rank_sector"] for s in ("UTILA", "UTILB", "UTILC", "UTILD", "UTILE")]
        assert all(v is not None for v in sector_ranks)
        # Native ladder: 5 peers → distinct percentiles (not a thin-sector fallback).
        assert len(set(round(v, 6) for v in sector_ranks)) == 5
        assert ranks["UTILA"]["rank_sector"] == 0.0
        assert ranks["UTILE"]["rank_sector"] == 100.0
    finally:
        db.close()


def test_expanded_universe_from_price_cache_ohlcv() -> None:
    """price_cache + ohlcv peers push a thin sector over SECTOR_PEER_MIN."""
    _set_flag("false")
    db = make_session()
    try:
        for sym, ret in [("H1", -0.10), ("H2", 0.0), ("H3", 0.05), ("H4", 0.12)]:
            make_momentum(
                db,
                sym,
                sector="Healthcare",
                return_3m=ret,
                return_1m=0.0,
                return_6m=0.0,
                return_1y=0.0,
                relative_volume=1.0,
                distance_from_52w_high=0.8,
                ema_alignment=0.5,
                benchmark_relative_3m=ret,
            )
        _add_price_cache(db, "H5", "Healthcare")
        _seed_ohlcv(db, "H5", last_close=120.0, ret_3m=0.25)
        db.commit()

        peers = mom._expanded_sector_peer_returns(db)
        assert "H5" in peers
        assert peers["H5"][0] == "Healthcare"
        assert len([1 for _s, (sec, _) in peers.items() if sec == "Healthcare"]) >= 5

        rows = list(db.scalars(select(StockMomentum)).all())
        ranks = mom._percentile_maps(db, rows)
        assert ranks["H1"]["rank_sector"] is not None
        assert ranks["H1"]["rank_sector"] < ranks["H4"]["rank_sector"]
    finally:
        db.close()


def test_other_ranks_unaffected_by_sector_expansion() -> None:
    _set_flag("false")
    db = make_session()
    try:
        make_momentum(
            db,
            "AAA",
            sector="Technology",
            return_3m=0.10,
            return_1m=0.05,
            return_6m=0.08,
            return_1y=0.15,
            relative_volume=1.1,
            distance_from_52w_high=0.85,
            ema_alignment=0.6,
            benchmark_relative_3m=0.03,
        )
        make_momentum(
            db,
            "BBB",
            sector="Technology",
            return_3m=-0.05,
            return_1m=-0.01,
            return_6m=0.02,
            return_1y=0.04,
            relative_volume=0.9,
            distance_from_52w_high=0.70,
            ema_alignment=0.3,
            benchmark_relative_3m=-0.04,
        )
        for i, ret in enumerate([0.01, 0.02, 0.03], start=1):
            db.add(
                StockUnifiedSnapshot(
                    symbol=f"T{i}",
                    sector="Technology",
                    return_3m=ret,
                )
            )
        db.commit()
        rows = list(db.scalars(select(StockMomentum)).all())
        ranks = mom._percentile_maps(db, rows)
        assert ranks["AAA"]["rank_1m"] == 100.0
        assert ranks["BBB"]["rank_1m"] == 0.0
        assert ranks["AAA"]["rank_3m"] == 100.0
        assert ranks["BBB"]["rank_3m"] == 0.0
        assert ranks["AAA"]["rank_benchmark"] == 100.0
        assert ranks["BBB"]["rank_benchmark"] == 0.0
    finally:
        db.close()


def test_score_symbols_flag_off_skips_regime_detect() -> None:
    """Flag off must not call detect_regime."""
    _set_flag("false")
    called = {"n": 0}

    def _fake_detect(_db):
        called["n"] += 1
        return {"regime": "Risk-Off"}

    import app.services.regime_detector as rd

    original = rd.detect_regime
    rd.detect_regime = _fake_detect  # type: ignore[assignment]
    try:
        db = make_session()
        try:
            make_momentum(
                db,
                "X",
                sector="Technology",
                return_3m=0.1,
                return_1m=0.05,
                return_6m=0.1,
                return_1y=0.2,
                relative_volume=1.0,
                distance_from_52w_high=0.8,
                ema_alignment=0.5,
                benchmark_relative_3m=0.02,
                momentum_score=50.0,
            )
            for i in range(4):
                make_momentum(
                    db,
                    f"Y{i}",
                    sector="Technology",
                    return_3m=0.01 * i,
                    return_1m=0.0,
                    return_6m=0.0,
                    return_1y=0.0,
                    relative_volume=1.0,
                    distance_from_52w_high=0.8,
                    ema_alignment=0.5,
                    benchmark_relative_3m=0.0,
                    momentum_score=40.0,
                )
            db.commit()
            mom._score_symbols(db, ["X"])
            assert called["n"] == 0
            row = db.get(StockMomentum, "X")
            assert row is not None
            assert row.rank_sector is not None
        finally:
            db.close()
    finally:
        rd.detect_regime = original  # type: ignore[assignment]
        _set_flag("false")


if __name__ == "__main__":
    for name in sorted(n for n in globals() if n.startswith("test_")):
        print("running", name)
        globals()[name]()
    print("ok")
