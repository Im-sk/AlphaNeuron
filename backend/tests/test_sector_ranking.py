"""Sector ranking unit tests (no pytest — run via python -c import).

Run:
  cd backend && .venv/bin/python -c "import tests.test_sector_ranking as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from app.services.sector_ranking import (
    RANK_METRICS,
    _percentile_and_rank,
    build_sector_ranking,
    build_sector_ranking_for_symbol,
)


def test_rank_metrics_expected() -> None:
    assert RANK_METRICS == ("growth", "quality", "momentum_score")


def test_percentile_and_rank_ordering() -> None:
    values = [("A", 10.0), ("B", 20.0), ("C", 30.0)]
    pct_c, rank_c, n = _percentile_and_rank(values, "C")
    assert n == 3
    assert rank_c == 1
    assert pct_c == 100.0
    pct_a, rank_a, _ = _percentile_and_rank(values, "A")
    assert rank_a == 3
    assert pct_a == round(100.0 * 1 / 3, 1)


def test_percentile_empty() -> None:
    pct, rank, n = _percentile_and_rank([], "X")
    assert pct is None and rank is None and n == 0


def test_build_never_raises() -> None:
    from app.db import SessionLocal

    with SessionLocal() as db:
        out = build_sector_ranking(db, symbols=["ZZZZNOTEXIST999"])
    assert "items" in out
    assert "assumptions" in out
    assert isinstance(out["data_gaps"], list)


def test_build_for_symbol_shape() -> None:
    from app.db import SessionLocal
    from app.models import WatchlistItem
    from sqlalchemy import select

    with SessionLocal() as db:
        sym = db.scalars(select(WatchlistItem.symbol).limit(1)).first()
        if not sym:
            return
        out = build_sector_ranking_for_symbol(db, sym)
    assert out["symbol"]
    assert "ranking" in out
    assert "assumptions" in out
    assert set(out.keys()) >= {"symbol", "ranking", "assumptions", "data_gaps"}
    if out["ranking"]:
        assert "metrics" in out["ranking"]
        assert "composite" in out["ranking"]
        assert set(out["ranking"].keys()) >= {
            "symbol", "sector", "peer_count", "metrics", "composite", "data_gaps",
        }
        for m in RANK_METRICS:
            assert m in out["ranking"]["metrics"]
            mr = out["ranking"]["metrics"][m]
            assert set(mr.keys()) >= {"value", "percentile", "rank", "n"}


def test_bulk_metric_inputs_prefers_unified_sector() -> None:
    from app.db import SessionLocal
    from app.models import StockUnifiedSnapshot
    from app.services.sector_ranking import _bulk_metric_inputs
    from sqlalchemy import select

    with SessionLocal() as db:
        row = db.scalars(
            select(StockUnifiedSnapshot)
            .where(StockUnifiedSnapshot.sector.isnot(None))
            .where(StockUnifiedSnapshot.sector != "")
            .limit(1)
        ).first()
        if not row:
            return  # skip until snapshot rebuild populates sector
        data = _bulk_metric_inputs(db, [row.symbol])
    assert data[row.symbol]["sector"] == row.sector


def _inputs(**over):
    base = {"sales_growth": 10.0, "profit_growth": 10.0, "roe": 15.0, "roce": 15.0, "operating_margin": 15.0,
            "debt_to_equity": 0.5, "momentum_score": 40.0, "pe": 30.0}
    return {**base, **over}


def test_an_expensive_strong_company_ranks_high_and_is_labelled_expensive() -> None:
    from app.services.sector_ranking import _peer_scores, _standing, _valuation

    data = {"STAR": _inputs(sales_growth=45.0, profit_growth=70.0, momentum_score=60.0, pe=120.0),
            "DULL": _inputs(pe=12.0), "OK": _inputs(sales_growth=15.0, pe=30.0)}
    peers = list(data)
    standing = _standing(_peer_scores(peers, data, "Industrials"))
    assert standing["STAR"]["composite"]["rank"] == 1
    assert _valuation("STAR", peers, data)["label"] == "expensive"
    assert _valuation("DULL", peers, data) == {"pe": 12.0, "sector_pe": 30.0, "label": "cheap"}


def test_debt_is_not_held_against_lenders_and_one_part_is_not_a_rank() -> None:
    from app.services.sector_ranking import _peer_scores, _standing

    data = {"LOW": _inputs(debt_to_equity=0.1), "HIGH": _inputs(debt_to_equity=6.0)}
    assert _peer_scores(["LOW", "HIGH"], data, "Industrials")["LOW"]["quality"] > \
        _peer_scores(["LOW", "HIGH"], data, "Industrials")["HIGH"]["quality"]
    lenders = _peer_scores(["LOW", "HIGH"], data, "Financial Services")
    assert lenders["LOW"]["quality"] == lenders["HIGH"]["quality"]
    only_price = {p: {"momentum_score": v} for p, v in (("A", 50.0), ("B", 20.0))}
    assert _standing(_peer_scores(["A", "B"], only_price, "Energy"))["A"]["composite"]["percentile"] is None


def test_pledged_shares_cost_only_a_few_quality_points() -> None:
    from app.services.sector_ranking import _detail, _peer_scores

    data = {"CLEAN": _inputs(pledged_pct=0.0), "PLEDGED": _inputs(pledged_pct=40.0), "UNKNOWN": _inputs()}
    quality = {s: v["quality"] for s, v in _peer_scores(list(data), data, "Industrials").items()}
    assert quality["CLEAN"] == quality["UNKNOWN"]
    assert round(quality["CLEAN"] - quality["PLEDGED"], 6) == 4.0
    assert "40.0% of promoter shares pledged" in _detail("quality", data["PLEDGED"])
    assert "pledged" not in _detail("quality", data["CLEAN"])


def test_debt_free_and_strong_gets_a_bonus_but_not_for_lenders() -> None:
    from app.services.sector_ranking import _peer_scores

    strong = {"debt_to_equity": 0.0, "roce": 25.0, "profit_growth": 30.0}
    data = {"STRONG": _inputs(**strong), "BORROWER": _inputs(**{**strong, "debt_to_equity": 0.5}),
            "IDLE": _inputs(**{**strong, "profit_growth": 2.0})}
    industrial = {s: v["quality"] for s, v in _peer_scores(list(data), data, "Industrials").items()}
    assert industrial["STRONG"] - industrial["BORROWER"] > 10.0
    lenders = {s: v["quality"] for s, v in _peer_scores(list(data), data, "Financial Services").items()}
    assert lenders["STRONG"] == lenders["BORROWER"]


def test_equal_scores_share_a_rank() -> None:
    values = [("A", 50.0), ("B", 70.0), ("C", 70.0), ("D", 10.0)]
    assert [_percentile_and_rank(values, s)[1] for s in "BCAD"] == [1, 1, 3, 4]


def test_band_is_a_third_and_needs_enough_stocks() -> None:
    from app.services.sector_ranking import _band

    assert [_band(r, 11) for r in (1, 4, 5, 7, 8, 11)] == ["top", "top", "middle", "middle", "bottom", "bottom"]
    assert _band(1, 5) is None
    assert _band(None, 20) is None
