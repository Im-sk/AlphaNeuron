"""Company filings: routine ones are dropped, numbers are checked, and nothing is sent twice."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.models import Account, DeliveryDailyMetric, Holding, OhlcvDaily, StockFundamentals, WatchlistItem, WatchlistList
from app.models_filings import CorporateFiling
from app.services import corporate_filings as cf
from app.services import delivery
from app.services import filing_outcome as fo
from app.services import filing_verdict as fv
from app.services import llm


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)()
    account, watchlist = Account(name="a"), WatchlistList(name="w")
    session.add_all([account, watchlist])
    session.flush()
    session.add(WatchlistItem(list_id=watchlist.id, symbol="AAA"))
    session.add(Holding(account_id=account.id, symbol="HELD.NS", quantity=1, avg_price=1,
                        uploaded_at=datetime.now(timezone.utc)))
    session.commit()
    return session


def nse_row(symbol, seq, desc, text="Company has informed the Exchange about an order", age_days=0, url=None):
    when = cf.now_ist() - timedelta(days=age_days, minutes=5)
    return {"symbol": symbol, "seq_id": seq, "desc": desc, "attchmntText": text, "sm_name": f"{symbol} Limited",
            "an_dt": when.strftime("%d-%b-%Y %H:%M:%S"),
            "attchmntFile": url if url is not None else f"https://nsearchives.nseindia.com/corporate/{seq}.pdf"}


def test_routine_filings_are_dropped():
    assert cf.is_routine("Trading Window", "x")
    assert cf.is_routine("Copy of Newspaper Publication", "x")
    assert cf.is_routine("Analysts/Institutional Investor Meet/Con. Call Updates", "Schedule of meet")
    assert not cf.is_routine("Analysts/Institutional Investor Meet/Con. Call Updates", "Transcript")
    assert cf.is_routine("General Updates", "Analyst(s)/Investor(s) meet")
    assert not cf.is_routine("General Updates", "General Updates")
    assert not cf.is_routine("Press Release", "press release on receipt of order")
    assert cf.clean_headline("Updates", "ABC Ltd has informed the Exchange regarding 'New plant'.") == "New plant"


def test_documents_are_downloaded_from_nse_hosts_only():
    assert cf.is_nse_url("https://nsearchives.nseindia.in/corporate/a.pdf")
    assert cf.is_nse_url("https://nsearchives.nseindia.com/corporate/a.pdf")
    assert not cf.is_nse_url("https://nseindia.in.example.org/a.pdf")


def test_points_with_figures_missing_from_the_document_are_dropped():
    source = "Order worth Rs. 40,50,00,000 to be executed by 2027."
    reply = "- Order of Rs. 40,50,00,000 by 2027.\n- Order book now Rs. 999 crore.\nSome chatter"
    assert cf.parse_points(reply, source) == ["Order of Rs. 40,50,00,000 by 2027."]
    assert cf.parse_points("NONE", source) == []
    assert cf.parse_points("I cannot summarise this.", source) is None


def test_only_followed_new_filings_are_stored_once(db):
    rows = [nse_row("AAA", "1", "Press Release"), nse_row("HELD", "2", "Acquisition"),
            nse_row("OTHER", "3", "Press Release"), nse_row("AAA", "4", "Trading Window")]
    assert cf.store_filings(db, rows) == 2
    assert cf.store_filings(db, rows) == 0
    assert sorted(db.scalars(select(CorporateFiling.symbol)).all()) == ["AAA", "HELD"]


class Reply:
    def __init__(self, text):
        self.text = text


@pytest.fixture()
def fake(monkeypatch):
    """NSE, the PDF, the AI and Telegram replaced; nothing leaves the machine."""
    sent: list[str] = []
    rows: list[dict] = []
    monkeypatch.setenv("TELEGRAM_LLM_SUMMARIES_ENABLED", "true")
    monkeypatch.setattr(cf, "_sleep", lambda seconds: None)
    monkeypatch.setattr(delivery, "_cache_missing_daily_rows", lambda *a, **kw: None)
    monkeypatch.setattr(cf, "fetch_announcements", lambda days: (rows, []))
    monkeypatch.setattr(cf, "read_document", lambda url: "The company won a <big> order from a customer.")
    monkeypatch.setattr(llm, "chat", lambda messages, **kw: Reply(
        "NONE" if "Filing type: Updates" in messages[0]["content"] else "- Won a <big> order."))
    monkeypatch.setattr(cf.tn, "is_configured", lambda: True)
    monkeypatch.setattr(cf.tn, "send_rich_message", lambda html: sent.append(html) or {"ok": True})
    return rows, sent


def test_the_summary_repeats_daily_and_marks_only_what_is_new(db, fake):
    rows, sent = fake
    rows += [nse_row("AAA", "1", "Press Release"), nse_row("HELD", "2", "Acquisition"),
             nse_row("AAA", "3", "Updates", "something minor"), nse_row("AAA", "4", "Appointment", age_days=30)]
    preview = cf.notify_filings(db, dry_run=True)
    assert preview["filings"] == 2 and not sent  # AI said NONE to one; the 30-day-old one is history only

    assert cf.notify_filings(db)["sent"]
    html = sent[0]
    assert "Latest corporate movements" in html
    assert html.count("<details>") == 2 and html.index("⭐ HELD") < html.index("<summary>⚪ AAA")
    assert "<li>Won a &lt;big&gt; order.</li>" in html
    assert "🆕</summary>" in sent[0]
    assert cf.notify_filings(db)["sent"] and len(sent) == 2  # the whole week again, nothing marked new
    assert "<summary>⚪ ⭐ HELD" in sent[1] and "🆕</summary>" not in sent[1]

    page = cf.recent_for_symbol(db, "aaa.ns")
    assert [i["category"] for i in page["items"]] == ["Press Release", "Appointment"]
    assert page["followed"] and page["items"][0]["points"] == ["Won a <big> order."]


def test_a_failed_send_is_retried_and_a_dead_ai_still_sends_the_headline(db, fake, monkeypatch):
    rows, sent = fake
    rows.append(nse_row("AAA", "1", "Press Release", "Company has informed the Exchange about a new order"))

    def down(*a, **kw):
        raise llm.LLMError("down")

    monkeypatch.setattr(llm, "chat", down)
    monkeypatch.setattr(cf.tn, "send_rich_message", lambda html: {"ok": False, "error": "x"})
    monkeypatch.setattr(cf.tn, "send_message", lambda text, **kw: {"ok": False, "error": "x"})
    assert not cf.notify_filings(db)["sent"]
    monkeypatch.setattr(cf.tn, "send_rich_message", lambda html: sent.append(html) or {"ok": True})
    assert cf.notify_filings(db)["sent"]
    assert "<li>a new order</li>" in sent[0]


def test_at_the_ai_rate_limit_it_retries_then_waits_for_the_next_run(db, fake, monkeypatch):
    rows, sent = fake
    rows += [nse_row("AAA", "1", "Press Release"), nse_row("HELD", "2", "Acquisition")]
    calls = []

    def limited(*a, **kw):
        calls.append(1)
        raise llm.LLMError("HTTP 429: rate_limited")

    monkeypatch.setattr(llm, "chat", limited)
    assert cf.notify_filings(db)["messages"] == 0 and len(calls) == 2  # one retry, then stop
    assert [f.attempts for f in db.scalars(select(CorporateFiling)).all()] == [0, 0]


def test_news_filed_under_two_headings_is_shown_once():
    def filing(i, category, points):
        return CorporateFiling(id=i, seq_id=str(i), symbol="AAA", category=category, headline=category, url="",
                               filed_at=datetime(2026, 12, 23, 10), points_json=json.dumps(points))

    rows = [filing(1, "Press Release", ["Capacity rises from 30,000 to 40,000 pieces by March 2028."]),
            filing(2, "Capacity addition", ["Capacity to increase from 30,000 to 40,000 pieces, by March 2028."])]
    plain = cf.build_messages(rows, set())[0]["plain"]
    assert plain.count("40,000") == 1 and plain.count("AAA ·") == 1


def test_the_plain_fallback_loses_nothing():
    text = "\n".join(f"line {i} " + "x" * 90 for i in range(200))
    parts = cf.split_plain(text)
    assert len(parts) > 1 and all(len(p) <= cf.tn.MAX_TEXT_LEN for p in parts)
    assert "\n".join(parts) == text


def test_a_colour_needs_the_ai_and_the_rules_to_agree_and_a_size_that_matters():
    order = "Bagging/Receiving of orders/contracts"
    assert fv.dot(order, "good", "good", amount_crore=50, market_cap_crore=1000) == "good"
    assert fv.dot(order, "good", "good", amount_crore=5, market_cap_crore=1000) is None  # too small
    assert fv.dot(order, "bad", "good", amount_crore=50, market_cap_crore=1000) is None  # they disagree
    assert fv.dot("Action(s) taken or orders passed", "bad", "bad", 1, 1000) is None     # small tax order
    assert fv.dot("Resignation of Statutory Auditor", "bad", "bad") == "bad"
    assert fv.dot("Dividend", "good", "good") is None


def test_the_rules_read_the_category_and_the_document():
    assert fv.system_verdict("Action(s) taken or orders passed", "", "A penalty was imposed.") == "bad"
    assert fv.system_verdict("Action(s) taken or orders passed", "", "The demand was set aside.") is None
    assert fv.system_verdict("Credit Rating- Revision", "", "Ratings may be upgraded or downgraded later.") is None
    assert fv.system_verdict("Credit Rating- Revision", "", "The long term rating has been upgraded.") == "good"
    assert fv.system_verdict("Press Release", "A great quarter") is None


def test_amounts_are_read_in_rupees_crore():
    assert fv.largest_amount_crore("Order of Rs. 40,50,00,000/- for 45 crore pages") == pytest.approx(45)
    assert fv.largest_amount_crore("worth ₹ 14,25,38,291/- (Including Tax)") == pytest.approx(14.2538291)
    assert fv.largest_amount_crore("penalty of Rs. 310 lakh") == pytest.approx(3.1)
    assert fv.largest_amount_crore("USD 10 million contract") == pytest.approx(85)
    assert fv.largest_amount_crore("supply of 3 million units, 2027") is None


def test_the_dot_shows_on_the_closed_line_and_the_filing(db, fake, monkeypatch):
    rows, sent = fake
    db.add(StockFundamentals(symbol="AAA", market_cap=1000))
    db.commit()
    rows.append(nse_row("AAA", "1", "Bagging/Receiving of orders/contracts"))
    monkeypatch.setattr(cf, "read_document", lambda url: "The company won an order of Rs. 200 crore.")
    monkeypatch.setattr(llm, "chat", lambda *a, **kw: Reply(
        "- Won an order of Rs. 200 crore.\nHEADLINE: Wins Rs. 200 crore order\nVERDICT: GOOD BIG"))
    assert cf.notify_filings(db)["sent"]
    assert "<summary>🟢 AAA · Wins Rs. 200 crore order · Big 🆕</summary>" in sent[0]
    assert "HEADLINE" not in sent[0]
    assert "not where the price will go" in sent[0] and "VERDICT" not in sent[0]
    assert cf.recent_for_symbol(db, "AAA")["items"][0]["verdict"] == "good"


def test_good_news_on_a_falling_stock_is_marked(db):
    falling = [300 - i for i in range(220)]
    assert fv.is_falling(falling) is True
    assert fv.is_falling(falling[::-1]) is False
    assert fv.is_falling(falling[:100]) is None
    start = datetime(2026, 1, 1).date()
    db.add_all([OhlcvDaily(symbol="AAA", trade_date=start + timedelta(days=i), close=c, source="t")
                for i, c in enumerate(falling)])
    db.commit()
    filing_ = CorporateFiling(symbol="AAA", filed_at=datetime(2026, 12, 1, 10))
    fo.set_trend(filing_, fo.candles_of(db, "AAA", start))
    assert filing_.falling is True and filing_.rising is False

    def filing(i, verdict, falls):
        return CorporateFiling(id=i, seq_id=str(i), symbol="AAA", category="Acquisition", headline="Acquisition",
                               url="", filed_at=datetime(2026, 12, 1, 10), points_json=json.dumps([f"Point {i}"]),
                               verdict=verdict, falling=falls)

    message = cf.build_messages([filing(1, "good", True)], set())[0]
    assert "<summary>🟢 AAA · Acquisition 🆕</summary>" in message["rich"]
    assert "Over months: downtrend (good news often did not hold)" in message["plain"]


def test_a_long_day_is_split_into_several_messages():
    rows = [CorporateFiling(id=i, seq_id=str(i), symbol=f"S{i:03d}", category="Press Release", headline="h" * 200,
                            url="", filed_at=datetime(2026, 12, 26, 10), points_json=None) for i in range(60)]
    messages = cf.build_messages(rows, set())
    assert len(messages) == 4 and sorted(i for m in messages for i in m["ids"]) == list(range(60))
    assert all(len(m["rich"]) < cf.tn.RICH_MAX_CHARS for m in messages)


def test_the_headline_is_dropped_if_it_quotes_a_figure_the_document_does_not_have():
    assert cf.parse_headline("- a\nHEADLINE: Wins Rs. 200 crore order\nVERDICT: GOOD BIG", "Rs. 200 crore") \
        == "Wins Rs. 200 crore order"
    assert cf.parse_headline("**HEADLINE:** New plant opens.", "") == "New plant opens"
    assert cf.parse_headline("HEADLINE: Wins Rs. 999 crore order", "Rs. 200 crore") is None
    assert cf.parse_headline("- a\nVERDICT: GOOD BIG", "") is None


def closed(day):
    return datetime(day.year, day.month, day.day, 11)  # UTC, after 15:30 IST


def test_day_one_and_week_count_from_the_close_before_the_market_could_react():
    days = [date(2026, 12, d) for d in (7, 8, 9, 10, 11, 14, 15)]
    candles = {d: (c, closed(d)) for d, c in zip(days, (100, 100, 110, 111, 112, 113, 121))}
    # filed after the close on the 8th: the 9th reacts
    assert fo.price_moves(candles, datetime(2026, 12, 8, 18)) == (days[2], 10.0, 21.0)
    # filed during market hours: the same day reacts
    assert fo.price_moves(candles, datetime(2026, 12, 9, 11))[:2] == (days[2], 10.0)
    # nothing yet for a filing after the last candle
    assert fo.price_moves(candles, datetime(2026, 12, 15, 18)) == (None, None, None)
    # a candle saved before the close is not used
    candles[days[2]] = (110, datetime(2026, 12, 9, 6))
    assert fo.price_moves(candles, datetime(2026, 12, 9, 11)) == (None, None, None)


def test_delivery_is_compared_with_the_days_before():
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(16)]
    delivered = {d: 100.0 for d in days[:-1]} | {days[-1]: 420.0}
    assert fo.delivery_multiple(delivered, days[-1]) == 4.2
    assert fo.delivery_multiple(delivered, days[5]) is None  # too little history
    assert fo.delivery_multiple(delivered, date(2026, 12, 1)) is None


def test_results_are_stored_on_the_filing(db):
    now = datetime(2026, 12, 18, 20, 30)
    sessions = [date(2026, 11, 1) + timedelta(days=i) for i in range(47)]  # to 17 Dec
    for i, d in enumerate(sessions):
        move = 100.0 if d < date(2026, 12, 9) else 106.0 if d < date(2026, 12, 13) else 103.0
        db.add(OhlcvDaily(symbol="AAA", trade_date=d, close=move, source="t", fetched_at=closed(d)))
        db.add(DeliveryDailyMetric(symbol="AAA", trade_date=d, traded_quantity=1000, delivery_pct=50,
                                   delivered_quantity=420 if d == date(2026, 12, 9) else 100))
    filing = CorporateFiling(seq_id="1", symbol="AAA", category="Acquisition", headline="Acquisition",
                             filed_at=datetime(2026, 12, 8, 18), status="summarised",
                             points_json=json.dumps(["Buys a firm."]), short="Buys a firm",
                             sent_at=datetime(2026, 12, 8, 20, 30))
    db.add(filing)
    db.commit()
    assert fo.update_outcomes(db, now) == {"day1": 1, "week": 1, "delivery": 1}
    assert (filing.day1_pct, filing.week_pct, filing.delivery_x) == (6.0, 3.0, 4.2)

def test_the_weeks_around_a_filing_count_as_news_is_often_out_first():
    days = [date(2026, 11, 1) + timedelta(days=i) for i in range(30)]
    closes = [100.0] * 27 + [115.0, 108.0, 102.0]  # jumps on the third-last day, then eases
    candles = {d: (c, closed(d)) for d, c in zip(days, closes)}
    delivered = {d: 100.0 for d in days} | {days[27]: 900.0}
    after_the_jump = datetime.combine(days[29], datetime.min.time()).replace(hour=16)
    view = fo.week_view(candles, delivered, after_the_jump)
    assert (view["from"], view["to"], view["price_pct"], view["big_pct"]) == (days[25], days[29], 2.0, 15.0)
    assert cf.week_rows(view, "uptrend") == [("📅 Week", "26 Nov to 30 Nov"), ("📈 Price", "+2.0% (+15.0% on 28 Nov)"),
                                             ("📦 Delivery", "rising, 2.6x usual (9.0x on 28 Nov)"),
                                             ("Over months", "uptrend")]
    # a filing just before the jump sees it in the week after
    ahead = fo.week_view(candles, delivered, datetime.combine(days[24], datetime.min.time()))
    assert (ahead["from"], ahead["to"], ahead["big_day"]) == (days[19], days[28], days[27])
    assert cf.week_rows(ahead)[2] == ("📦 Delivery", "rising, 1.8x usual (9.0x on 28 Nov)")
    jumped = cf.week_rows({**ahead, "delivery_x": 1.2, "peak_x": 4.0})[2]
    assert jumped == ("📦 Delivery", "one-day jump, 4.0x usual on 28 Nov")
    assert cf.week_rows(None) == [("📦 Delivery", "no NSE figure for this stock")]
    assert fo.week_view(candles, delivered, datetime(2027, 1, 30)) is None  # stale prices


def test_a_stock_is_one_entry_with_one_week_view(db):
    def filing(i, points, **kw):
        return CorporateFiling(id=i, seq_id=str(i), symbol="AAA", category="Press Release", headline="Press Release",
                               url=f"https://nsearchives.nseindia.in/{i}.pdf", filed_at=datetime(2026, 12, 20 + i, 10),
                               points_json=json.dumps(points), **kw)

    rows = [filing(1, ["Wins a port order."], verdict="good", short="Wins port order"),
            filing(2, ["Opens a new plant in Pune."])]
    view = {"from": date(2026, 12, 14), "to": date(2026, 12, 24), "price_pct": -3.0,
            "big_day": date(2026, 12, 22), "big_pct": -2.0,
            "delivery_x": 0.6, "peak_day": date(2026, 12, 22), "peak_x": 0.9}
    message = cf.build_messages(rows, set(), views={"AAA": view})[0]
    assert message["rich"].count("<details>") == 1 and message["rich"].count("<table ") == 1
    assert "<tr><th>📅 Week</th><th>14 Dec to 24 Dec</th></tr><tr><td>📉 Price</td>" in message["rich"]
    assert "<summary>🟢 AAA · Wins port order 📉 🆕</summary>" in message["rich"]
    assert "📦 Delivery: low, 0.6x usual" in message["plain"]
    assert "Wins a port order." in message["plain"] and "new plant" in message["plain"]


def test_long_rupee_figures_are_shown_in_crore():
    assert cf.readable("Order of Rs. 1,45,74,94,130 from Railway") == "Order of ₹145.7 crore from Railway"
    assert cf.readable("Penalty of Rs. 5,00,000/- and ₹ 443.36 crore") == "Penalty of Rs. 5,00,000/- and ₹ 443.36 crore"
