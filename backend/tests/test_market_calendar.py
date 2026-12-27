"""NSE session timing, intraday volume projection, holiday calendar (market_calendar)."""

from datetime import date, datetime

from app.services import market_calendar as mc

IST = mc.IST


def _t(h, m, d=21):
    return datetime(2026, 12, d, h, m, tzinfo=IST)  # Mon 21 Dec 2026


def test_session_share():
    assert mc.session_elapsed_share(_t(9, 0)) is None          # before open
    assert mc.session_elapsed_share(_t(15, 30)) is None        # closed
    assert mc.session_elapsed_share(_t(13, 0)) == 0.6  # 225 of 375 min
    assert mc.session_elapsed_share(_t(12, 0, d=19)) is None   # Saturday


def test_projected_volume_only_for_todays_open_bar():
    today = date(2026, 12, 21)
    assert mc.projected_day_volume(600.0, today, _t(13, 0)) == 1000.0  # 60 % of the session elapsed
    assert mc.projected_day_volume(100.0, today, _t(9, 20)) == 500.0  # elapsed floored at 20 %
    assert mc.projected_day_volume(500.0, date(2026, 12, 18), _t(13, 0)) == 500.0  # old bar unchanged
    assert mc.projected_day_volume(500.0, today, _t(16, 0)) == 500.0  # after close unchanged
    assert mc.projected_day_volume(None, today, _t(12, 0)) is None


def test_parse_holiday_payload():
    payload = {"CM": [{"tradingDate": "26-Jan-2026"}, {"tradingDate": "bad"}, {"tradingDate": "25-Dec-2026"}],
               "FO": [{"tradingDate": "01-May-2026"}]}
    assert mc.parse_holiday_payload(payload) == ["2026-01-26", "2026-12-25"]


def test_is_trading_day(monkeypatch):
    monkeypatch.setattr(mc, "holidays", lambda refresh=False: {"2026-12-25"})
    assert mc.is_trading_day(date(2026, 12, 25)) is False
    assert mc.is_trading_day(date(2026, 12, 24)) is True
    assert mc.is_trading_day(date(2026, 12, 26)) is False  # Saturday
    monkeypatch.setattr(mc, "holidays", lambda refresh=False: None)  # API blocked, no cache
    assert mc.is_trading_day(date(2026, 12, 24)) is None


def test_holidays_cache_and_blocked_api(monkeypatch, tmp_path):
    path = tmp_path / "h.json"
    monkeypatch.setattr(mc, "_cache_path", lambda: path)
    monkeypatch.setattr(mc, "_fetch_holidays", lambda: None)
    assert mc.holidays() is None  # blocked and nothing cached
    monkeypatch.setattr(mc, "_fetch_holidays", lambda: ["2026-12-25"])
    assert mc.holidays() == {"2026-12-25"} and path.exists()
    monkeypatch.setattr(mc, "_fetch_holidays", lambda: None)
    assert mc.holidays(refresh=True) == {"2026-12-25"}  # keeps last good list


def test_morning_job_sends_closed_announcer_on_holiday(monkeypatch):
    from app.services import snapshot_job as sj

    calls = []
    monkeypatch.setattr("app.services.market_calendar.is_trading_day", lambda d=None: False)
    monkeypatch.setattr(sj, "_ohlcv_eod_refresh_in_session", lambda: calls.append("refresh"))
    monkeypatch.setattr(sj, "SessionLocal", lambda: __import__("contextlib").nullcontext(None))
    monkeypatch.setattr("app.services.scanner_digest.notify_scanner_digest",
                        lambda db, **k: calls.append("send") or {})
    sj._telegram_morning_digest_in_session()
    assert calls == ["send"]          # announcer only: no candle refresh / gap-fill on a closed day


def test_morning_job_unknown_calendar_sends_normally(monkeypatch):
    from app.services import snapshot_job as sj

    calls = []
    monkeypatch.setattr("app.services.market_calendar.is_trading_day", lambda d=None: None)  # unknown -> send
    monkeypatch.setattr(sj, "_ohlcv_eod_refresh_in_session", lambda: calls.append("refresh"))
    monkeypatch.setattr(sj, "_ohlcv_gap_fill_in_session", lambda: None)
    monkeypatch.setattr(sj, "SessionLocal", lambda: __import__("contextlib").nullcontext(None))
    monkeypatch.setattr("app.services.scanner_digest.notify_scanner_digest",
                        lambda db, **k: calls.append("send") or {})
    sj._telegram_morning_digest_in_session()
    assert calls == ["refresh", "send"]


def test_morning_job_sends_the_full_digest_and_keeps_the_baseline(monkeypatch):
    from app.services import snapshot_job as sj

    calls = []
    monkeypatch.setattr("app.services.market_calendar.is_trading_day", lambda d=None: True)
    monkeypatch.setattr(sj, "_ohlcv_eod_refresh_in_session", lambda: None)
    monkeypatch.setattr(sj, "_ohlcv_gap_fill_in_session", lambda: None)
    monkeypatch.setattr(sj, "SessionLocal", lambda: __import__("contextlib").nullcontext(None))
    monkeypatch.setattr("app.services.scanner_digest.notify_scanner_digest",
                        lambda db, **k: calls.append(k) or {})
    sj._telegram_morning_digest_in_session()
    assert calls == [{}]  # defaults: full digest, new/dropped baseline saved


def test_both_morning_messages_go_out_before_the_open_and_apart(monkeypatch):
    from app.services import corporate_filings as cf, snapshot_job as sj

    monkeypatch.delenv("TELEGRAM_FILINGS_TIME", raising=False)
    assert cf.send_time() == (8, 30)
    source = __import__("inspect").getsource(sj.start_scheduler)
    assert 'CronTrigger(day_of_week="mon-fri", hour=8, minute=40, timezone="Asia/Kolkata")' in source
    assert "telegram_scanner_digest" not in __import__("inspect").getsource(sj.eod_pipeline)


def test_momentum_projection_uses_bar_fetch_time():
    import pandas as pd

    from app.services.momentum import _projected

    vol = pd.Series([1000.0, 600.0], index=pd.to_datetime(["2026-12-18", "2026-12-21"]))
    fetched = datetime(2026, 12, 21, 7, 30)  # naive UTC = 13:00 IST, 60 % of the session
    assert _projected(600.0, vol, fetched) == 1000.0
    old = pd.Series([600.0], index=pd.to_datetime(["2026-12-18"]))
    assert _projected(600.0, old, fetched) == 600.0  # not today's bar -> unchanged
