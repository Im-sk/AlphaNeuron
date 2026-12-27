"""Scanner digest: rule filters, setups, new/dropped diff, rendering, send + state."""

from __future__ import annotations

import os
import tempfile
from types import SimpleNamespace as NS

from app.services import scanner_digest as sd
from app.services import telegram_notifier as tn


import pytest


@pytest.fixture(autouse=True)
def _trading_day_by_default(monkeypatch):
    """Digest tests must not depend on today's real NSE calendar (holiday => announcer path)."""
    from app.services import market_calendar as mc
    monkeypatch.setattr(mc, "is_trading_day", lambda d=None: True)


def _m(sym, **kw):
    base = dict(symbol=sym, last_price=100.0, day_change_pct=1.2, distance_from_52w_high=None,
                high_vol_days_30d=None, return_from_52w_low_pct=None, ema_50_price=90.0,
                ema_220_price=80.0, relative_volume=1.0, return_3m_pct=None, return_1m_pct=5.0,
                pct_vs_pivot=None, pivot_age_sessions=60, pivot_base_depth_pct=10.0,
                sessions_above_pivot=0)
    base.update(kw)
    return NS(**base)


def _t(sym, **kw):
    """Trend-template technicals row."""
    base = dict(symbol=sym, as_of="2026-12-18", close=100.0, criteria_passed=8, criteria_total=8,
                pct_below_high=0.5, pct_of_high=99.5, high_52w=100.5, relvol=2.0,
                ema20=97.0, sma50=94.0)
    base.update(kw)
    return base


# ── scanners ─────────────────────────────────────────────────────────────────
def test_breakout_filter_order_and_relvol_from_candles():
    tech = {"NEAR": _t("NEAR", relvol=1.8)}
    rows = sd._breakout([
        _m("NEAR", distance_from_52w_high=0.99, pct_vs_pivot=0.5, high_vol_days_30d=4),
        _m("FAR", distance_from_52w_high=0.85, pct_vs_pivot=-15.0, high_vol_days_30d=9),  # DIXON-like
        _m("NOVOL", distance_from_52w_high=0.99, pct_vs_pivot=-1.0, high_vol_days_30d=1),  # no volume
        _m("MID", distance_from_52w_high=0.96, pct_vs_pivot=-4.0, high_vol_days_30d=3),
        _m("DOWN", distance_from_52w_high=0.99, pct_vs_pivot=-1.0, high_vol_days_30d=6, ema_50_price=70.0),
        _m("FALLING", distance_from_52w_high=0.95, pct_vs_pivot=-3.0, high_vol_days_30d=5,
           return_1m_pct=-2.0),  # GLAND-like: drifting lower
        _m("UNDER50", distance_from_52w_high=0.95, pct_vs_pivot=-3.0, high_vol_days_30d=5,
           ema_50_price=101.0, ema_220_price=90.0),  # below its 50-day average
    ], tech)
    assert [r["symbol"] for r in rows] == ["NEAR", "MID"]
    assert rows[0]["score"] > rows[1]["score"]
    assert rows[0]["stage"] == "Breaking out" and rows[1]["stage"] == "Near pivot"
    assert rows[0]["below_high_pct"] == 0.5  # candle-based 52W high when available
    assert rows[1]["below_high_pct"] == 4.0  # falls back to the metrics distance
    assert rows[0]["relvol"] == 1.8 and rows[1]["relvol"] is None


def test_recovery_filter():
    ok = dict(return_from_52w_low_pct=35, distance_from_52w_high=0.8, last_price=120,
              ema_50_price=110, ema_20_price=118, return_3m_pct=-5, return_1m_pct=4, high_vol_days_30d=2)
    rows = sd._recovery([
        _m("OK", **ok),
        _m("TOOHIGH", **{**ok, "return_from_52w_low_pct": 70}),
        _m("NEARHIGH", **{**ok, "distance_from_52w_high": 0.97}),
        _m("BELOW50", **{**ok, "last_price": 100}),
        _m("FALLING1M", **{**ok, "return_1m_pct": -3}),
    ])
    assert [r["symbol"] for r in rows] == ["OK"] and rows[0]["return_1m_pct"] == 4
    assert rows[0]["weak"] is False  # exactly 20% below is not marked
    far = sd._recovery([_m("FAR", **{**ok, "distance_from_52w_high": 0.6})])
    assert far[0]["weak"] is True  # still listed, only marked


def test_trend_template_uses_min_criteria():
    tech = {"A": _t("A"), "B": _t("B", criteria_passed=7), "C": _t("C", criteria_passed=6)}
    rows = sd._trend_template(tech, {})
    assert [r["symbol"] for r in rows] == ["A", "B"] and rows[0]["criteria"] == "8/8"


# ── setups ───────────────────────────────────────────────────────────────────
def test_classify_setup_types():
    assert sd._classify(_t("X"), 100.0, False, None)[0] == "breakout"
    piv = sd._classify(_t("X", pct_below_high=3.0, high_52w=103.0, relvol=0.8), 100.0, False, None)
    assert piv[0] == "pivot" and piv[2] == 103.0  # entry = buy above the 52W high
    pb = sd._classify(_t("X", pct_below_high=10.0, relvol=0.8, ema20=98.5), 100.0, False, None)
    assert pb[0] == "pullback"
    assert sd._classify(_t("X", criteria_passed=3, pct_below_high=30), 100.0, True, 40.0)[0] == "reversal"
    assert sd._classify(_t("X", criteria_passed=3, pct_below_high=30), 100.0, False, None) is None


def _sections(**rows_by_key):
    keys = ("breakout", "in_trend", "downtrend", "trend_template", "recovery", "turnaround")
    return {k: {"rows": rows_by_key.get(k, [])} for k in keys}


def test_setups_rank_risk_and_extended():
    tech = {
        "TIGHT": _t("TIGHT", sma50=95.0),                 # 5% above 50-DMA -> best
        "WIDE": _t("WIDE", sma50=80.0),                   # 25% above 50-DMA -> extended
        "WEAK": _t("WEAK", criteria_passed=3, pct_below_high=40, relvol=0.5),  # not a setup
    }
    secs = _sections(
        breakout=[{"symbol": "TIGHT"}, {"symbol": "WIDE"}],
        trend_template=[{"symbol": "TIGHT"}, {"symbol": "WIDE"}],
        turnaround=[{"symbol": "WEAK"}],
    )
    by_sym = {s: _m(s) for s in tech}
    out = sd._setups(secs, tech, by_sym, lambda s: "Pharma")
    assert [s["symbol"] for s in out] == ["TIGHT", "WIDE"]
    t, w = out
    assert t["kind"] == "breakout" and t["stop"] == 97.0 and t["stop_basis"] == "20-EMA"
    assert t["risk_pct"] == 3.0 and not t["extended"] and t["above_50dma_pct"] == 5.3
    assert t["scanners"] == ["Breakout", "Stage2"] and t["sector"] == "Pharma"
    assert w["extended"] and w["score"] < t["score"]


def test_stop_capped_at_max_risk_and_families():
    # 20-EMA 15% below entry -> fixed 8% stop instead
    stop, basis = sd._stop_for("breakout", 100.0, _t("X", ema20=85.0), _m("X"))
    assert stop == 92.0 and basis == "8% max"
    stop, basis = sd._stop_for("pullback", 100.0, _t("X", sma50=95.0), _m("X"))
    assert (stop, basis) == (95.0, "50-DMA")
    stop, basis = sd._stop_for("reversal", 100.0, _t("X"), _m("X", ema_50_price=93.0))
    assert (stop, basis) == (93.0, "50-EMA")
    # Breakout + Stage2 = one family (no confluence points); + Turnaround = +5
    tech = {"A": _t("A", sma50=95.0), "B": _t("B", sma50=95.0)}
    secs = _sections(breakout=[{"symbol": "A"}, {"symbol": "B"}],
                     trend_template=[{"symbol": "A"}, {"symbol": "B"}], turnaround=[{"symbol": "B"}])
    out = {x["symbol"]: x["score"] for x in sd._setups(secs, tech, {s: _m(s) for s in tech}, lambda s: None)}
    assert out["B"] - out["A"] == 5


def test_setups_respect_min_score_and_top_n(monkeypatch):
    monkeypatch.setattr(sd, "TOP_SETUPS", 2)
    tech = {f"S{i}": _t(f"S{i}") for i in range(4)}
    secs = _sections(trend_template=[{"symbol": s} for s in tech])
    assert len(sd._setups(secs, tech, {s: _m(s) for s in tech}, lambda s: None)) == 2
    monkeypatch.setattr(sd, "MIN_SETUP_SCORE", 101)
    assert sd._setups(secs, tech, {}, lambda s: None) == []


# ── collect ──────────────────────────────────────────────────────────────────
def _patch_collect(monkeypatch, syms, tech, sectors=None):
    monkeypatch.setattr("app.services.trend_template_scanner._universe_symbols", lambda db, s: syms)
    monkeypatch.setattr("app.services.momentum.get_watchlist_metrics",
                        lambda db, ss: [_m(x, distance_from_52w_high=0.99, pct_vs_pivot=0.5,
                                           high_vol_days_30d=5) for x in ss])
    monkeypatch.setattr("app.services.momentum._resolve_sector_map", lambda db: sectors or {})
    monkeypatch.setattr(sd, "_tech_map", lambda db: tech)
    monkeypatch.setattr(sd, "_turnaround", lambda db, by: [])
    monkeypatch.setattr("app.services.scanner_data_guard.run_scanner_data_guard",
                        lambda db, **k: {"ok": True, "issues": [], "healed": {}})


def test_collect_diff_moving_and_setups(monkeypatch):
    tech = {"A": _t("A", relvol=2.5), "B": _t("B", relvol=0.4)}
    _patch_collect(monkeypatch, ["A", "B"], tech, {"A": "Pharma", "B": "Pharma"})
    first = sd.collect_scanner_digest(None, None)
    bo = first["sections"]["breakout"]
    assert bo["count"] == 2 and bo["new"] == [] and bo["prev_count"] is None
    assert first["moving"]["volume_surges"] == [["A", 2.5]]
    assert first["moving"]["themes"] == [["Pharma", 2]]
    assert first["setups"] and first["setups"][0]["symbol"] == "A"
    assert first["as_of"] == "2026-12-18"

    prev = {"breakout": ["B", "Z"], "in_trend": [], "downtrend": [], "trend_template": [], "recovery": [], "turnaround": []}
    again = sd.collect_scanner_digest(None, prev)
    bo = again["sections"]["breakout"]
    assert bo["new"] == ["A"] and bo["dropped"] == ["Z"] and bo["prev_count"] == 2
    assert bo["rows"][0]["symbol"] == "A" and bo["rows"][0]["is_new"]


def test_collect_survives_technicals_failure(monkeypatch):
    _patch_collect(monkeypatch, ["A"], {})

    def boom(db):
        raise RuntimeError("db locked")

    monkeypatch.setattr(sd, "_tech_map", boom)
    d = sd.collect_scanner_digest(None, None)
    assert d["errors"]["technicals"] == "RuntimeError" and d["errors"]["trend_template"]
    assert d["sections"]["breakout"]["count"] == 1  # other tabs still work
    assert "setup data unavailable" in sd.render_digest_text(d)


# ── render ───────────────────────────────────────────────────────────────────
def _data(n_rows=9, errors=None):
    row = {"symbol": "GROWW", "price": 246.0, "day_pct": 2.1, "is_new": True, "relvol": 2.0,
           "below_high_pct": 1.5, "high_vol_days": 4, "criteria": "8/8",
           "off_low_pct": 33.0, "return_3m_pct": 18.0, "stage": "Re-rating underway", "score": 77}
    rows = [row] + [{**row, "symbol": f"S{i}", "is_new": False} for i in range(n_rows - 1)]

    def sec(rs, new=(), dropped=(), prev=None):
        return {"count": len(rs), "prev_count": prev, "new": list(new), "dropped": list(dropped), "rows": rs}

    setup = {"symbol": "GROWW", "kind": "pivot", "why": "1.5% below 52W high", "score": 80,
             "price": 246.0, "day_pct": 2.1, "entry": 250.0, "stop": 214.0, "risk_pct": 14.4,
             "extended": True, "relvol": 2.0, "scanners": ["Breakout", "Stage2"], "sector": "Finance"}
    return {"date": "2026-12-19", "as_of": "2026-12-18", "universe": 102, "has_previous": True,
            "errors": errors or {},
            "moving": {"volume_surges": [["GROWW", 2.0]], "leaders": [["GROWW", 2.1]],
                       "themes": [["Pharma", 5], ["IT", 3]]},
            "setups": [setup],
            "sections": {"breakout": sec(rows, ["GROWW"], ["OLD1", "OLD2", "OLD3", "OLD4", "OLD5"], prev=6),
                         "in_trend": sec([{**r, "zone": "Buy zone", "strength": 70} for r in rows[:2]], prev=2),
                         "downtrend": sec([{**r, "zone": "Multiple bottoms", "quality": 65, "support_touches": 3,
                                            "bouncing": True} for r in rows[:1]]),
                         "trend_template": sec(rows[:3], prev=3),
                         "recovery": sec([]), "turnaround": sec(rows[:2], ["GROWW"])}}


def test_render_evening_digest():
    text = sd.render_digest_text(_data(errors={"recovery": "ValueError"}))
    assert len(sd.render_digest_messages(_data())) == 1 and len(text) < tn.MAX_TEXT_LEN
    assert "close of Fri 18 Dec" in text
    # what's moving
    assert "Breakout 9 \\(\\+3\\)" in text and "Uptrend 2 ·" in text and "Downtrend 1 ·" in text
    assert "Stage 2" not in text  # hidden from Telegram since 2026-12-21 (duplicates Breakout + In Trend)
    assert "New: GROWW \\(Breakout\\); GROWW \\(Turnaround\\)" in text
    assert "Volume surge: GROWW 2\\.0x" in text and "Themes: Pharma 5 · IT 3" in text
    # setups
    assert "1\\. *GROWW*" in text and "buy above ₹250" in text and "stop ₹214 \\(50\\-DMA\\)" in text
    assert "extended, wait for a pullback" in text and "Breakout\\+Stage2" in text
    # tables: top 7 rows + header, new marker, more/dropped, failed tab
    assert all(f"\n S{i} " in text for i in range(6)) and " S6 " not in text  # 1 new + 6 = top 7
    assert "*GROWW" in text and "Stock" in text and "Pivot" in text
    assert "\\+2 more in the app · dropped: OLD1, OLD2, OLD3, OLD4 \\+1" in text
    assert "data unavailable" in text and "ReRate" in text
    assert "PNL" not in text and "Portfolio" not in text


def test_render_first_run_and_no_setups():
    d = _data()
    d["has_previous"] = False
    d["setups"] = []
    text = sd.render_digest_text(d)
    assert "First digest" in text and "No clean setups today" in text
    assert sd.render_morning_text(d) is None  # nothing to send in the morning


def test_render_splits_when_too_long(monkeypatch):
    monkeypatch.setattr(tn, "MAX_TEXT_LEN", 900)
    msgs = sd.render_digest_messages(_data())
    assert len(msgs) == 3 and "Top setups" in msgs[0] and msgs[1].startswith("📋 *Scanner tables*")
    assert msgs[2].startswith("*Key*")   # the key goes in its own message when it doesn't fit


def test_render_morning_watch():
    text = sd.render_morning_text(_data())
    assert "Today's watch" in text and "Fri 18 Dec close" in text and "buy above ₹250" in text
    assert "Breakout" not in text  # no tables / scanner tags in the morning reminder


# ── send ─────────────────────────────────────────────────────────────────────
def _env():
    d = tempfile.mkdtemp()
    os.environ["TELEGRAM_STATE_PATH"] = os.path.join(d, "s.json")
    os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"] = "1:x", "2"
    os.environ.pop("TELEGRAM_ALERTS_ENABLED", None)


def test_evening_send_saves_state_only_on_success(monkeypatch):
    _env()
    monkeypatch.setattr(sd, "collect_scanner_digest", lambda db, prev: _data())
    monkeypatch.setattr(tn, "send_rich_message", lambda h: {"ok": False, "error": "http_500"})
    monkeypatch.setattr(tn, "send_message", lambda t, **k: {"ok": False, "error": "http_500"})
    r = sd.notify_scanner_digest(None)
    assert not r["sent"] and "scanners" not in tn.load_state()
    monkeypatch.setattr(tn, "send_rich_message", lambda h: {"ok": True})
    r = sd.notify_scanner_digest(None)
    assert r["sent"] and r["format"] == "rich" and r["messages"] == 1
    assert r["setups"] == ["GROWW"] and tn.load_state()["scanners"]["breakout"][0] == "GROWW"
    dry = sd.notify_scanner_digest(None, dry_run=True)
    assert dry["preview"] and not dry["sent"]


def test_send_now_does_not_overwrite_baseline(monkeypatch):
    """Manual send (save_baseline=False) must leave the scheduled digest's new/dropped baseline alone."""
    _env()
    monkeypatch.setattr(sd, "collect_scanner_digest", lambda db, prev: _data())
    monkeypatch.setattr(tn, "send_rich_message", lambda h: {"ok": True})
    r = sd.notify_scanner_digest(None, save_baseline=False)
    assert r["sent"] and "scanners" not in tn.load_state()
    r = sd.notify_scanner_digest(None)  # the scheduled run still saves it
    assert r["sent"] and tn.load_state()["scanners"]["breakout"][0] == "GROWW"
    before = tn.load_state()["scanners"]
    sd.notify_scanner_digest(None, save_baseline=False)
    assert tn.load_state()["scanners"] == before


def test_llm_failure_falls_back_to_full_rich_scanner_digest(monkeypatch):
    _env()
    sent = []
    monkeypatch.setattr(sd, "collect_scanner_digest", lambda db, prev: _data())
    monkeypatch.setattr(tn, "llm_summaries_enabled", lambda: True)
    monkeypatch.setattr(tn, "summarize_for_telegram", lambda *args, **kwargs: (None, "LLMError"))
    monkeypatch.setattr(tn, "send_rich_message", lambda html: sent.append(html) or {"ok": True})
    r = sd.notify_scanner_digest(None)
    assert r["sent"] and r["format"] == "rich" and r["llm_summary"]["error"] == "LLMError"
    assert len(sent) == 1 and "Scanner digest" in sent[0]


def test_llm_summary_is_added_to_full_rich_scanner_digest(monkeypatch):
    _env()
    sent = []
    monkeypatch.setattr(sd, "collect_scanner_digest", lambda db, prev: _data())
    monkeypatch.setattr(tn, "llm_summaries_enabled", lambda: True)
    monkeypatch.setattr(tn, "summarize_for_telegram", lambda *args, **kwargs: ("Breakouts lead today.", None))
    monkeypatch.setattr(tn, "send_rich_message", lambda html: sent.append(html) or {"ok": True})
    r = sd.notify_scanner_digest(None)
    assert r["sent"] and r["format"] == "rich" and r["llm_summary"]["used"] is True
    assert "<b>AI summary:</b> Breakouts lead today." in sent[0]
    assert "<details open><summary>🚀 Breakout" in sent[0] and "<table" in sent[0]


def test_morning_send_never_touches_baseline(monkeypatch):
    _env()
    sent = []
    monkeypatch.setattr(sd, "collect_scanner_digest", lambda db, prev: _data())
    monkeypatch.setattr(tn, "send_rich_message", lambda h: sent.append(h) or {"ok": True})
    r = sd.notify_scanner_digest(None, mode="morning")
    assert r["sent"] and len(sent) == 1 and "Today's watch" in sent[0] and "<table" in sent[0]
    assert "scanners" not in tn.load_state()


def test_rich_falls_back_to_markdown(monkeypatch):
    _env()
    sent = []
    monkeypatch.setattr(sd, "collect_scanner_digest", lambda db, prev: _data())
    monkeypatch.setattr(tn, "send_rich_message", lambda h: {"ok": False, "error": "http_400: unknown method"})
    monkeypatch.setattr(tn, "send_message", lambda t, **k: sent.append(t) or {"ok": True})
    r = sd.notify_scanner_digest(None)
    assert r["sent"] and r["format"] == "markdown" and "unknown method" in r["rich_error"]
    assert len(sent) == 1 and "Scanner digest" in sent[0]


def test_render_rich_html():
    d = _data(errors={"recovery": "ValueError"})
    t_rows = d["sections"]["turnaround"]["rows"]
    t_rows[0] = {**t_rows[0], "symbol": "GVT&D", "is_new": False}
    h = sd.render_digest_rich(d)
    assert h.startswith("<h3>📊 Scanner digest · Fri 18 Dec close</h3>")
    assert "<li><b>New:</b> GROWW (Breakout); GROWW (Turnaround)</li>" in h
    assert h.count("<table bordered striped compact>") == 5  # setups + 4 shown tabs with rows (Stage 2 hidden)
    assert "📶 Uptrend: 2" in h and "Buy zone" in h
    assert "📉 Downtrend: 1" in h and "Bottoms x3" in h and "↗" in h
    assert "<details open><summary>🚀 Breakout: 9 (+3) · 1 new</summary>" not in h  # delta only in headline
    assert "<summary>🚀 Breakout: 9 · 1 new</summary>" in h
    assert "<b>GROWW 🆕</b>" in h and "▲2.1%" in h
    assert "GVT&amp;D" in h and "GVT&D" not in h
    assert "above ₹250" in h and "14% ⚠️" in h and "wait for a pullback" in h
    assert "+2 more in the app · dropped: OLD1, OLD2, OLD3, OLD4 +1" in h
    assert "<summary>🔄 Recovery: 0</summary><p>data unavailable</p>" in h
    assert h.count("<tr>") == 1 + 1 + 1 + 7 + 1 + 2 + 1 + 1 + 1 + 2  # header+rows per table
    assert "<footer>" in h and "Portfolio" not in h
    # legend: one bullet per term, term bold, description plain
    assert "<h4>Key</h4><ul><li><b>🆕</b> — new since the last digest</li>" in h
    assert "<li><b>Bottoms xN</b> — bounced N times from the same price level</li>" in h
    assert "<li><b>1M</b> — 1-month return</li>" in h


def test_render_morning_rich():
    h = sd.render_morning_rich(_data())
    assert "Today's watch" in h and "<table" in h and "Fri 18 Dec close" in h
    d = _data()
    d["setups"] = []
    assert sd.render_morning_rich(d) is None


def test_data_check_line_in_messages():
    d = _data()
    d["data_check"] = {"ok": False, "issues": [{"check": "candles", "severity": "error",
                       "message": "Latest candle saved before the close", "count": 2,
                       "examples": ["AAA", "BBB"]}], "healed": {}}
    h = sd.render_digest_rich(d)
    assert "<p><b>❌ Data check: Latest candle saved before the close [2: AAA, BBB]</b></p>" in h
    assert h.index("Data check") < h.index("What's moving")  # errors shown first
    assert "Data check" in sd.render_morning_rich(d)
    assert "Data check" in sd.render_digest_text(d)
    d["data_check"] = {"ok": True, "issues": [], "healed": {"candles_refetched": 3}}
    h = sd.render_digest_rich(d)
    assert "✅ Data check passed (re-fetched 3 candles)" in h and h.index("Data check") > h.index("Scanners")
    assert "Data check" not in sd.render_morning_rich(d)  # morning stays short when all is fine


def test_downtrend_section_lists_only_buying_zones():
    base = dict(distance_from_52w_high=0.75, last_price=100.0, ema_50_price=105.0, ema_220_price=110.0,
                ema_20_price=101.0, fundamental_score=65.0, return_1m_pct=-3.0, range_25d_pct=14.0,
                ema_220_slope_20d_pct=-0.5, return_from_52w_low_pct=8.0, support_level=None,
                support_touches=None, pct_above_support=None, support_last_touch_sessions=None)
    rows = sd._downtrend([
        _m("BOTTOMS", **{**base, "support_level": 98.0, "support_touches": 3, "pct_above_support": 2.0,
                         "support_last_touch_sessions": 4}),
        _m("FALLING", **base),                                   # no zone → app only
        _m("JUNK", **{**base, "support_touches": 3, "support_level": 98.0, "pct_above_support": 2.0,
                      "support_last_touch_sessions": 4, "fundamental_score": 30.0}),   # low quality
    ])
    assert [r["symbol"] for r in rows] == ["BOTTOMS"] and rows[0]["zone"] == "Multiple bottoms"


def test_markdown_fallback_has_bullet_key():
    msgs = sd.render_digest_messages(_data())
    assert all(len(m) <= tn.MAX_TEXT_LEN for m in msgs)
    joined = "\n".join(msgs)
    assert "*Key*" in joined and "• *Bottoms xN* — bounced N times from the same price level" in joined


def test_turnaround_price_gate_attaches_chart_and_falls_back():
    from app.services.turnaround_detector import _apply_price_gate

    m = NS(last_price=80.0, ema_50_price=90.0, ema_220_price=100.0, ema_220_slope_20d_pct=-2.0,
           return_1m_pct=-5.0, return_3m_pct=-12.0, trend_3m=[1.0, 0.9, 0.8])
    row = _apply_price_gate({"symbol": "X", "stage": "Confirming", "score": 70}, m)
    assert row["stage"] == "Early turnaround" and row["fundamental_stage"] == "Confirming"
    assert row["price_state"] == "Falling" and row["trend_3m"] == [1.0, 0.9, 0.8]
    none = _apply_price_gate({"symbol": "Y", "stage": "Confirming", "score": 70}, None)
    assert none["stage"] == "Confirming" and none["price_state"] is None and none["trend_3m"] == []


def test_market_closed_sends_announcer_not_zero_digest(monkeypatch):
    """On a holiday/weekend every send path gives ONE short 'market closed' message with next session."""
    from datetime import date
    from app.services import market_calendar as mc, scanner_digest as sd, telegram_notifier as tn

    data = {"as_of": "2026-12-24", "date": "2026-12-25", "sections": {}, "errors": [], "setups": [], "data_check": {}}
    monkeypatch.setattr(sd, "collect_scanner_digest", lambda db, prev: data)
    monkeypatch.setattr(mc, "is_trading_day", lambda d=None: False if d is None else (d.weekday() < 5))
    monkeypatch.setattr(mc, "now_ist", lambda: __import__("datetime").datetime(2026, 12, 25, 9, 0))
    sent = []
    monkeypatch.setattr(tn, "is_configured", lambda: True)
    monkeypatch.setattr(tn, "summarize_for_telegram", lambda *a, **k: (None, "disabled"))
    monkeypatch.setattr(tn, "send_rich_message", lambda rich: sent.append(rich) or {"ok": True})
    monkeypatch.setattr(tn, "load_state", lambda: {})
    saved = []
    monkeypatch.setattr(tn, "save_state", lambda st: saved.append(st))

    out = sd.notify_scanner_digest(None, mode="evening", save_baseline=False)   # manual "send now"
    assert out["sent"] and out["closed"]
    assert len(sent) == 1 and "Market closed" in sent[0] and "Mon 28 Dec" in sent[0]
    assert not saved                                                             # baseline untouched
