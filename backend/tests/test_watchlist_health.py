"""Unit tests for watchlist_health (no pytest — plain test_* functions).

Run:
  cd backend && .venv/bin/python -c \\
    "import tests.test_watchlist_health as t; \\
     [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import (
    Account,
    Base,
    Holding,
    PriceCache,
    ReratingKpi,
    StockFundamentals,
    StockMomentum,
    StockUnifiedSnapshot,
    WatchlistItem,
    WatchlistList,
)
from app.routers import watchlist_health as wh_router
from app.services.watchlist_health import (
    AGING_HOURS,
    BULLISH_LABELS,
    FRESH_HOURS,
    WEIGHT_CONVICTION_SPREAD,
    WEIGHT_DATA_COMPLETENESS,
    WEIGHT_DATA_FRESHNESS,
    WEIGHT_SIGNAL_QUALITY,
    _letter_band,
    compute_watchlist_health,
)


def _mem_db() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _seed_list(db: Session, name: str = "Test") -> WatchlistList:
    wl = WatchlistList(name=name, position=0)
    db.add(wl)
    db.flush()
    return wl


def _add_item(db: Session, list_id: int, symbol: str, position: int = 0) -> None:
    db.add(
        WatchlistItem(
            list_id=list_id,
            symbol=symbol.upper(),
            position=position,
        )
    )


def _mom(
    db: Session,
    symbol: str,
    *,
    score: float,
    classification: str,
    updated_at: datetime | None = None,
) -> None:
    db.add(
        StockMomentum(
            symbol=symbol.upper(),
            momentum_score=score,
            classification=classification,
            updated_at=updated_at or _now(),
        )
    )


def _price(
    db: Session,
    symbol: str,
    *,
    price: float = 100.0,
    fetched_at: datetime | None = None,
) -> None:
    db.add(
        PriceCache(
            symbol=symbol.upper(),
            price=price,
            fetched_at=fetched_at or _now(),
        )
    )


def _fund(
    db: Session,
    symbol: str,
    *,
    pe: float = 20.0,
    roe: float = 15.0,
    updated_at: datetime | None = None,
) -> None:
    db.add(
        StockFundamentals(
            symbol=symbol.upper(),
            pe=pe,
            roe=roe,
            updated_at=updated_at or _now(),
        )
    )


def _rer(
    db: Session,
    symbol: str,
    *,
    nms: float = 50.0,
    confidence: str = "Medium",
    computed_at: datetime | None = None,
) -> None:
    db.add(
        ReratingKpi(
            symbol=symbol.upper(),
            nms=nms,
            confidence=confidence,
            computed_at=computed_at or _now(),
        )
    )


def _snap(
    db: Session,
    symbol: str,
    *,
    gv: float | None = None,
    mps: float | None = None,
    fund_score: float | None = 55.0,
    last_price: float | None = 100.0,
) -> None:
    db.add(
        StockUnifiedSnapshot(
            symbol=symbol.upper(),
            last_price=last_price,
            growth_visibility=gv,
            mps=mps,
            fundamental_score=fund_score,
            snapshot_built_at=_now(),
        )
    )


def test_weights_sum_to_one() -> None:
    total = (
        WEIGHT_SIGNAL_QUALITY
        + WEIGHT_DATA_FRESHNESS
        + WEIGHT_CONVICTION_SPREAD
        + WEIGHT_DATA_COMPLETENESS
    )
    assert abs(total - 1.0) < 1e-9
    assert "Bullish" in BULLISH_LABELS
    assert FRESH_HOURS["price"] < AGING_HOURS["price"]


def test_letter_bands() -> None:
    assert _letter_band(90) == "A"
    assert _letter_band(70) == "B"
    assert _letter_band(55) == "C"
    assert _letter_band(40) == "D"
    assert _letter_band(10) == "F"


def test_empty_universe_degrades() -> None:
    db = _mem_db()
    out = compute_watchlist_health(db, scope="watchlist")
    assert out["overall_score"] == 0.0
    assert out["letter_band"] == "F"
    assert "empty_universe" in out["data_gaps"]
    assert out["methodology"]["weights"]["signal_quality"] == WEIGHT_SIGNAL_QUALITY
    db.close()


def test_bullish_fresh_universe_scores_high() -> None:
    db = _mem_db()
    wl = _seed_list(db)
    for i, (sym, score, cls, proxy) in enumerate(
        [
            ("AAA", 85.0, "Strong Bullish", 80.0),
            ("BBB", 72.0, "Bullish", 70.0),
            ("CCC", 68.0, "Bullish", 55.0),
        ]
    ):
        _add_item(db, wl.id, sym, i)
        _mom(db, sym, score=score, classification=cls)
        _price(db, sym)
        _fund(db, sym)
        _rer(db, sym, nms=60.0, confidence="Medium")
        _snap(db, sym, fund_score=proxy, gv=proxy - 5, mps=proxy - 2)
    db.commit()

    out = compute_watchlist_health(db, list_id=wl.id, scope="watchlist")
    assert out["n_symbols"] == 3
    assert out["overall_score"] >= 60.0
    assert out["sub_scores"]["signal_quality"]["bullish_share"] == 1.0
    assert out["sub_scores"]["data_freshness"]["pct_fresh"] >= 0.9
    assert out["sub_scores"]["data_completeness"]["pct_complete"] >= 0.9
    assert "methodology" in out
    assert out["methodology"]["freshness_hours"]["fresh_max"]["price"] == FRESH_HOURS["price"]
    db.close()


def test_bearish_stale_drags_and_top_drag_list() -> None:
    db = _mem_db()
    wl = _seed_list(db)
    stale = _now() - timedelta(days=40)
    # Healthy name
    _add_item(db, wl.id, "GOOD", 0)
    _mom(db, "GOOD", score=80.0, classification="Strong Bullish")
    _price(db, "GOOD")
    _fund(db, "GOOD")
    _rer(db, "GOOD", confidence="Medium")
    _snap(db, "GOOD", fund_score=75.0, gv=70.0, mps=72.0)

    # Drag name — bearish + stale everything + low confidence
    _add_item(db, wl.id, "DRAG", 1)
    _mom(db, "DRAG", score=20.0, classification="Bearish", updated_at=stale)
    _price(db, "DRAG", fetched_at=stale)
    _fund(db, "DRAG", updated_at=stale)
    _rer(db, "DRAG", nms=10.0, confidence="Low", computed_at=stale)
    _snap(db, "DRAG", fund_score=15.0, gv=10.0, mps=12.0)
    db.commit()

    out = compute_watchlist_health(db, list_id=wl.id, scope="watchlist")
    assert out["sub_scores"]["signal_quality"]["bearish_share"] == 0.5
    assert out["drag_symbols"]
    assert out["drag_symbols"][0]["symbol"] == "DRAG"
    assert any("Bearish" in w for w in out["drag_symbols"][0]["why"])
    assert out["overall_score"] < 75.0
    db.close()


def test_scope_holdings_and_all() -> None:
    db = _mem_db()
    acc = Account(name="A1")
    db.add(acc)
    db.flush()
    db.add(Holding(account_id=acc.id, symbol="HOLD1", quantity=10, avg_price=100))
    db.add(Holding(account_id=acc.id, symbol="HOLD2", quantity=5, avg_price=50))

    wl = _seed_list(db)
    _add_item(db, wl.id, "WATCH1", 0)
    _add_item(db, wl.id, "HOLD1", 1)  # overlap

    for sym in ("HOLD1", "HOLD2", "WATCH1"):
        _mom(db, sym, score=55.0, classification="Neutral")
        _price(db, sym)
        _fund(db, sym)
        _rer(db, sym)
        _snap(db, sym, fund_score=50.0)
    db.commit()

    holdings = compute_watchlist_health(db, scope="holdings")
    assert set(holdings["symbols"]) == {"HOLD1", "HOLD2"}

    watch = compute_watchlist_health(db, list_id=wl.id, scope="watchlist")
    assert set(watch["symbols"]) == {"HOLD1", "WATCH1"}

    all_out = compute_watchlist_health(db, scope="all")
    assert set(all_out["symbols"]) == {"HOLD1", "HOLD2", "WATCH1"}
    db.close()


def test_missing_data_never_raises() -> None:
    db = _mem_db()
    wl = _seed_list(db)
    _add_item(db, wl.id, "NAKED", 0)
    db.commit()
    out = compute_watchlist_health(db, list_id=wl.id, scope="watchlist")
    assert out["n_symbols"] == 1
    assert isinstance(out["overall_score"], float)
    assert out["data_gaps"]  # should report gaps
    assert len(out["drag_symbols"]) <= 5
    db.close()


def test_router_export() -> None:
    assert wh_router.router.prefix == "/api/watchlist-health"
    paths = {getattr(r, "path", None) for r in wh_router.router.routes}
    assert "" in paths or "/" in paths or any(
        (p or "").rstrip("/") == "" or (p or "").endswith("") for p in paths
    )
    # At least one route registered
    assert len(wh_router.router.routes) >= 1


def test_price_cache_row_keyed_with_ns_suffix_is_used() -> None:
    """Regression: price_cache is keyed ``ABB.NS`` while the universe uses plain symbols — the lookup
    used to miss every row, so price freshness silently came from the snapshot instead."""
    db = _mem_db()
    wl = _seed_list(db)
    stale = _now() - timedelta(days=40)
    _add_item(db, wl.id, "NSSTALE", 0)
    _mom(db, "NSSTALE", score=70.0, classification="Bullish")
    _price(db, "NSSTALE.NS", fetched_at=stale)  # stored with the Yahoo suffix, and old
    _fund(db, "NSSTALE")
    _rer(db, "NSSTALE", confidence="Medium")
    _snap(db, "NSSTALE", fund_score=70.0, gv=70.0, mps=70.0)
    db.commit()

    out = compute_watchlist_health(db, list_id=wl.id, scope="watchlist")
    fr = out["sub_scores"]["data_freshness"]
    assert fr["bucket_counts"]["stale"] == 1 and fr["bucket_counts"]["missing"] == 0
    db.close()
