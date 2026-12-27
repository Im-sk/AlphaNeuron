"""V2-5: flags only on a clear disagreement with enough analysts; failed lookups keep the last figures."""

from __future__ import annotations

from datetime import date, datetime, timezone

from app.models import HoldingThesisState, OhlcvDaily, StockMomentum, WatchlistItem
from app.models_financials import ForwardEstimateCache, ensure_table
from app.services import analyst_view as av
from app.services import forward_estimates as fe
from tests.fixtures_pie import make_session


def test_flag_rules():
    assert av.flag_for("positive", "negative", 10) == av.APP_KEENER
    assert av.flag_for("positive", "neutral", 3) == av.APP_KEENER
    assert av.flag_for("negative", "positive", 3) == av.ANALYSTS_KEENER
    assert av.flag_for("positive", "positive", 9) is None
    assert av.flag_for("neutral", "negative", 9) is None
    assert av.flag_for("positive", "negative", 2) is None          # too few analysts
    assert (av.analyst_stance(0.15), av.analyst_stance(0.0), av.analyst_stance(-0.05)) == (
        "positive", "neutral", "negative")


def test_app_view_uses_recommendation_then_phase_and_trend():
    assert av.app_view("CORE HOLD", "Dormant", "Bearish") == ("CORE HOLD", "positive")
    assert av.app_view(None, "Recognition", "Neutral") == ("Recognition phase, neutral trend", "positive")
    assert av.app_view(None, "Recognition", "Bearish")[1] == "neutral"      # they pull in opposite directions
    assert av.app_view(None, "Dormant", "Bearish")[1] == "negative"
    assert av.app_view(None, None, None) == ("No view yet", None)


def test_rows_compare_target_with_latest_close():
    db = make_session()
    ensure_table(db)
    now = datetime.now(timezone.utc)
    db.add(WatchlistItem(symbol="ABC", list_id=1))
    db.add(StockMomentum(symbol="ABC", classification="Bearish"))
    for day, close in ((date(2026, 12, 23), 50.0), (date(2026, 12, 24), 100.0)):
        db.add(OhlcvDaily(symbol="ABC", trade_date=day, close=close, source="yahoo", fetched_at=now))
    db.add(ForwardEstimateCache(symbol="ABC", target_mean_price=130.0, analyst_count=5, source="yahoo_consensus",
                                consensus_eps_growth_1y=0.29, fetched_at=now))
    db.commit()
    row = av.build_rows(db)[0]
    assert (row["gap_pct"], row["profit_growth_next_pct"], row["flag"]) == (30.0, 29.0, av.ANALYSTS_KEENER)
    assert av.signal_rows(db)[0]["signal_type"] == "div_analysts_keener"
    db.add(HoldingThesisState(account_scope="all", symbol="ABC", recommendation="ACCUMULATE", score_date=date(2026, 12, 24)))
    db.commit()
    assert av.build_rows(db)[0]["app_view"] != "ACCUMULATE"         # not held: the recommendation is not used


def test_failed_lookup_keeps_the_last_good_estimate(monkeypatch):
    db = make_session()
    ensure_table(db)
    db.add(ForwardEstimateCache(symbol="ABC", forward_eps=5.0, target_mean_price=130.0, analyst_count=5,
                                source="yahoo_consensus", fetched_at=datetime.now(timezone.utc)))
    db.commit()
    monkeypatch.setattr(fe, "_fetch_yf_forward", lambda s: None)
    assert fe.get_forward_estimates(db, "ABC", force_refresh=True)["forward_eps"] == 5.0
    assert db.query(ForwardEstimateCache).one().source == "yahoo_consensus"
