"""G5 spot-check fix: an empty consolidated Screener page must not become "ROE 10"."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models import FundamentalsSourceValue
from app.services import fundamentals as f
from app.services import screener_refresh as sr
from tests.fixtures_pie import make_session

EMPTY = ("Market Cap ₹ Cr. Current Price ₹ Stock P/E Book Value ₹ ROCE % ROE % Face Value ₹ "
         "Return on Equity 10 Years: % 5 Years: % 3 Years: % Last Year: %")
FULL = "Market Cap ₹ 24,697 Cr. Current Price ₹ 2,156 ROCE 42.8 % ROE 31.7 % Return on Equity 10 Years: 22%"


def test_table_heading_is_not_read_as_a_value():
    assert f._extract_after_label(EMPTY, ("ROE", "Return on equity")) is None
    assert f._extract_after_label(FULL, ("ROE", "Return on equity")) == 31.7
    assert f._extract_after_label("Return on equity 12.5 % 5 Years: 3%", ("Return on equity",)) == 12.5


def test_more_complete_page_ranks_higher():
    half = "Market Cap ₹ 1,666 Cr. ROCE % ROE % Face Value"
    assert (f.screener_page_rank(EMPTY), f.screener_page_rank(half), f.screener_page_rank(FULL)) == (0, 1, 2)


def test_rate_limited_page_is_asked_again(monkeypatch):
    waits = []
    monkeypatch.setattr(f.time, "sleep", waits.append)
    answers = iter([429, 429, 200])

    class Client:
        def get(self, url):
            return type("R", (), {"status_code": next(answers)})()

    assert f.screener_get(Client(), "u").status_code == 200 and waits == [5, 20]


HALF = "Market Cap ₹ 1,666 Cr. ROCE % ROE % Face Value Compounded Sales Growth 10 Years: % 3 Years: %"
STANDALONE = "Market Cap ₹ 1,666 Cr. ROCE 50.6 % ROE 39.5 % Compounded Sales Growth 10 Years: 24% 3 Years: 44%"


def test_weekly_refresh_takes_the_standalone_page_when_consolidated_is_half_empty(monkeypatch):
    asked = []

    class Client:
        def __init__(self, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, url):
            asked.append(url)
            return type("R", (), {"status_code": 200, "text": HALF if "consolidated" in url else STANDALONE})()

    monkeypatch.setattr(sr.httpx, "Client", Client)
    data, status = sr._fetch_screener_one("ABC")
    assert status == "ok" and len(asked) == 2
    assert (data["roe"], data["roce"], data["sales_growth"]) == (0.395, 0.506, 0.44)


def test_saved_values_use_the_newest_and_never_bring_back_an_old_ten(monkeypatch):
    db = make_session()
    old, new = datetime.now(timezone.utc) - timedelta(days=9), datetime.now(timezone.utc) - timedelta(days=1)
    for symbol, metric, value, at in (("ABC", "roe", 38.2, new), ("ABC", "roe", 21.0, old),
                                      ("ABC", "roce", 29.6, old), ("XYZ", "roe", 10.0, old)):
        db.add(FundamentalsSourceValue(symbol=symbol, metric=metric, value=value, source="screener",
                                       confidence_score=0.8, as_of=at, fetched_at=at))
    db.commit()
    monkeypatch.setattr(f, "SOURCES", [])                      # every live source unavailable
    got = f.get_fundamentals(db, ["ABC", "XYZ"], force_refresh=True)
    assert (got["ABC"].roe, got["ABC"].roce) == (38.2, 29.6)
    assert "XYZ" not in got or got["XYZ"].roe is None


def test_pledge_sentence_is_read_into_the_latest_quarter() -> None:
    from app.services.shareholding.screener_adapter import ScreenerShareholdingAdapter

    html = (
        "<section id='shareholding'><table><tr><th></th><th>Jun 2026</th><th>Sep 2026</th></tr>"
        "<tr><td>Promoters</td><td>50.0%</td><td>49.9%</td></tr></table></section>"
        "<ul><li>Promoters have pledged 35.6% of their holding.</li></ul>"
    )
    rows = ScreenerShareholdingAdapter()._parse(html)
    assert [r.pledged_pct for r in rows] == [None, 35.6]
