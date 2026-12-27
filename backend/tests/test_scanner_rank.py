"""Breakout / Recovery ranking scores (mirrored in frontend/src/lib/scannerRank.ts)."""

from types import SimpleNamespace as NS

from app.services import scanner_rank as sr


def _m(**kw):
    base = dict(last_price=100.0, ema_50_price=95.0, ema_220_price=80.0, distance_from_52w_high=1.0,
                relative_volume=1.0, high_vol_days_30d=5, return_from_52w_low_pct=30.0,
                return_3m_pct=20.0, return_1m_pct=8.0, pct_vs_pivot=1.0, pivot_age_sessions=60,
                pivot_base_depth_pct=12.0, sessions_above_pivot=2, day_change_pct=0.5)
    base.update(kw)
    return NS(**base)


def test_breakout_ties_at_high_broken_by_volume():
    quiet = _m(relative_volume=0.4)
    loud = _m(relative_volume=4.0, pct_vs_pivot=-2.4)  # BSE-like: just under an old pivot on volume
    assert sr.breakout_score(loud) > sr.breakout_score(quiet)


def test_breakout_components():
    perfect = _m(relative_volume=2.0, high_vol_days_30d=8, return_1m_pct=15.0)
    assert sr.breakout_score(perfect) >= 98
    assert sr.breakout_score(_m(pct_vs_pivot=-4.5)) < sr.breakout_score(_m())     # further below pivot
    assert sr.breakout_score(_m(pct_vs_pivot=7.0)) < sr.breakout_score(_m())      # already ran past it
    assert sr.breakout_score(_m(pivot_age_sessions=11)) < sr.breakout_score(_m())  # no real base


def test_breakout_candidate_rules_reject_dixon_and_gland_like():
    assert sr.is_breakout_candidate(_m())
    dixon = _m(pct_vs_pivot=-14.9, return_1m_pct=-2.4, ema_50_price=100.7)
    gland = _m(pct_vs_pivot=-6.2, return_1m_pct=-0.1)
    bse = _m(pct_vs_pivot=-2.4, return_1m_pct=13.9, high_vol_days_30d=2, pivot_age_sessions=145)
    assert sr.breakout_reject_reason(dixon) == "below EMA50"
    assert not sr.is_breakout_candidate(gland)
    assert sr.is_breakout_candidate(bse) and sr.breakout_stage(bse) == "Near pivot"


def test_breakout_rejects_heavy_volume_selloff_and_ignores_down_day_volume():
    nh = _m(day_change_pct=-6.5, relative_volume=13.6, pct_vs_pivot=-4.9)  # NH on 2026-12-21
    assert sr.breakout_reject_reason(nh) == "heavy-volume selloff today"
    up = _m(day_change_pct=1.0, relative_volume=2.0)
    down = _m(day_change_pct=-1.0, relative_volume=2.0)
    assert sr.breakout_score(up) - sr.breakout_score(down) == 20.0


def test_breakout_stages():
    assert sr.breakout_stage(_m(pct_vs_pivot=1.0, sessions_above_pivot=2)) == "Breaking out"
    assert sr.breakout_stage(_m(pct_vs_pivot=3.0, sessions_above_pivot=9)) == "Above pivot"
    assert sr.breakout_stage(_m(pct_vs_pivot=-1.0)) == "At pivot"
    assert sr.breakout_stage(_m(pct_vs_pivot=-3.0)) == "Near pivot"
    assert sr.breakout_stage(_m(pivot_age_sessions=10, pivot_base_depth_pct=2.0)) == "New high (trend)"


def test_recovery_prefers_sweet_spot_not_most_extended():
    sweet = _m(return_from_52w_low_pct=30.0, distance_from_52w_high=0.75)
    stretched = _m(return_from_52w_low_pct=54.0, distance_from_52w_high=0.75)
    assert sr.recovery_score(sweet) > sr.recovery_score(stretched)


def test_extended_and_uptrend_flags():
    assert sr.is_extended(_m(ema_50_price=85.0)) and not sr.is_extended(_m())
    assert sr.is_uptrend(_m()) and not sr.is_uptrend(_m(ema_50_price=70.0))
    assert sr.breakout_score(_m(last_price=None, ema_50_price=None)) >= 0  # missing data never crashes


def test_python_and_typescript_constants_match():
    from pathlib import Path

    ts = (Path(__file__).resolve().parents[2] / "frontend/src/lib/scannerRank.ts").read_text()
    # every numeric constant in scanner_rank.py must exist with the same value in scannerRank.ts
    backend_only = {"TURN_FALLING_1M", "TURN_PROMOTE_SCORE"}   # turnaround gate runs server-side only
    checked = 0
    for name, val in vars(sr).items():
        if not name.isupper() or name in backend_only or isinstance(val, bool) or not isinstance(val, (int, float)):
            continue
        num = int(val) if float(val).is_integer() else val
        assert f"export const {name} = {num};" in ts, f"{name} = {num} missing/different in scannerRank.ts"
        checked += 1
    assert checked >= 35
    for frag in ("30 * clamp(r3 / 40)", "20 * clamp(r6 / 60)", "20 * clamp(rs / 20)", "15 * clamp(al)",
                 "clamp((pv + 5) / 4)", "clamp((8 - pv) / 5)", "30 * zone", "15 * clamp(age / 40)",
                 "20 * clamp(rv / 2)", "15 * clamp(vd / 8)", "10 * clamp(r1 / 15)",
                 "10 * clamp(1 - Math.max(0, (ext ?? 20) - 5) / 15)",
                 "30 * clamp(1 - Math.abs(rec - 30) / 25)", "25 * clamp(r1 / 12)",
                 "20 * clamp(vd / 8)", "10 * clamp(rv / 2)", "15 * clamp(room / 25)"):
        assert frag in ts, frag


# ── In Trend ────────────────────────────────────────────────────────────────
def _tr(**kw):
    base = dict(last_price=100.0, ema_50_price=93.0, ema_220_price=80.0, ema_20_price=98.0,
                range_25d_pct=15.0, ema_220_slope_20d_pct=0.5, return_1y_pct=30.0,
                distance_from_52w_high=0.95, return_3m_pct=25.0, return_6m_pct=40.0,
                benchmark_relative_3m=10.0, ema_alignment=1.0, return_1m_pct=3.0,
                pct_vs_pivot=-5.5, pivot_age_sessions=12, pivot_base_depth_pct=6.0,
                sessions_above_pivot=0, high_vol_days_30d=3, relative_volume=1.0, day_change_pct=0.2)
    base.update(kw)
    return NS(**base)


def test_in_trend_zones():
    assert sr.is_in_trend(_tr()) and sr.trend_zone(_tr()) == "Buy zone"        # 5% off high, near EMA20
    assert sr.trend_zone(_tr(distance_from_52w_high=0.99)) == "Riding highs"
    assert sr.trend_zone(_tr(ema_20_price=90.0)) == "Pulling back"             # 11% above EMA20
    assert sr.trend_zone(_tr(ema_50_price=85.0)) == "Extended"
    assert sr.trend_zone(_tr(distance_from_52w_high=0.88)) == "Pulling back"   # 12% off high: not a buy zone


def test_in_trend_excludes_breakout_setups_and_weak_trends():
    base_setup = _tr(pct_vs_pivot=-2.0, pivot_age_sessions=60, pivot_base_depth_pct=12.0)  # BSE-like
    assert sr.is_breakout_candidate(base_setup) and not sr.is_in_trend(base_setup)
    assert not sr.is_in_trend(_tr(return_3m_pct=5.0))
    assert not sr.is_in_trend(_tr(last_price=92.0))                 # below EMA50
    assert not sr.is_in_trend(_tr(distance_from_52w_high=0.80))     # 20% off the high


def test_trend_strength_bounds():
    assert sr.trend_strength(_tr(return_3m_pct=40, return_6m_pct=60, benchmark_relative_3m=20,
                                 distance_from_52w_high=1.0)) == 100.0
    assert 0 <= sr.trend_strength(_tr(return_3m_pct=None, return_6m_pct=None)) <= 100


def test_long_term_extension_and_badges():
    # 53 % above EMA220 but only 7 % above EMA50 → still Extended (LAURUSLABS-like)
    lt = _tr(ema_220_price=65.0)
    assert sr.extension_kind(lt) == "long" and sr.trend_zone(lt) == "Extended"
    assert sr.stock_badges(lt) == ["Extended"]
    assert sr.extension_kind(_tr(ema_50_price=85.0)) == "short"


def test_consolidating_zone():
    base = _tr(distance_from_52w_high=0.98, range_25d_pct=8.0, return_6m_pct=30.0, ema_220_price=80.0)
    assert sr.is_consolidating(base) and sr.trend_zone(base) == "Consolidating"
    assert not sr.is_consolidating(_tr(range_25d_pct=8.0, return_6m_pct=5.0))      # no prior run
    assert not sr.is_consolidating(_tr(range_25d_pct=14.0, return_6m_pct=30.0))    # too loose


def test_200dma_moved_to_downtrend_not_uptrend():
    # CGPOWER-like: good quality, 18 % off the high, sitting on the 200-day average
    cg = _tr(last_price=100.0, ema_220_price=99.0, ema_50_price=105.0, ema_20_price=101.0,
             distance_from_52w_high=0.82, ema_220_slope_20d_pct=0.3, return_1y_pct=40.0,
             range_25d_pct=7.0, return_1m_pct=-2.0, return_3m_pct=-8.0, fundamental_score=60.0)
    assert not sr.is_in_trend(cg) and sr.trend_zone(cg) != "At 200-DMA"
    assert sr.is_downtrend_watch(cg) and sr.downtrend_zone(cg) == "At 200-DMA"
    assert "At 200-DMA" in sr.stock_badges(cg)
    knife = _tr(**{**cg.__dict__, "return_1m_pct": -16.0, "range_25d_pct": 25.0})   # STLTECH-like
    assert sr.downtrend_zone(knife) == "Still falling"
    weak = _tr(**{**cg.__dict__, "fundamental_score": 35.0})                         # low quality
    assert not sr.is_downtrend_watch(weak)


def test_downtrend_multiple_bottoms_and_stage4():
    base = dict(last_price=100.0, ema_220_price=110.0, ema_50_price=104.0, ema_20_price=101.0,
                distance_from_52w_high=0.75, ema_220_slope_20d_pct=-0.5, range_25d_pct=14.0,
                return_1m_pct=-4.0, fundamental_score=65.0, support_level=98.0, support_touches=3,
                pct_above_support=2.0, support_last_touch_sessions=5)
    mb = _tr(**base)
    assert sr.downtrend_zone(mb) == "Multiple bottoms" and not sr.is_bouncing(mb)
    both = _tr(**{**base, "ema_220_price": 101.0, "range_25d_pct": 9.0})   # CGPOWER: bottoms on the 200-DMA
    assert sr.downtrend_signals(both)[:2] == ["Multiple bottoms", "At 200-DMA"]
    assert {"Multiple bottoms", "At 200-DMA"} <= set(sr.stock_badges(both))
    assert sr.downtrend_zone(_tr(**{**base, "support_touches": 1})) == "Still falling"
    far = _tr(**{**base, "pct_above_support": 9.0})          # support too far below
    assert sr.downtrend_zone(far) == "Still falling"
    stale = _tr(**{**base, "support_last_touch_sessions": 120})
    assert sr.downtrend_zone(stale) == "Still falling"
    stage4 = _tr(**{**base, "ema_220_price": 120.0, "ema_220_slope_20d_pct": -2.0})
    assert sr.is_stage4(stage4) and sr.downtrend_zone(stage4) == "Still falling"
    basing = _tr(**{**base, "support_touches": None, "range_25d_pct": 8.0, "return_1m_pct": -1.0})
    assert sr.downtrend_zone(basing) == "Basing"
    uptrend = _tr(**{**base, "distance_from_52w_high": 0.95})   # only 5 % off the high
    assert not sr.is_downtrend_watch(uptrend)


def test_recovery_uses_1m_not_3m():
    ok = _tr(return_from_52w_low_pct=30.0, distance_from_52w_high=0.8, last_price=120.0,
             ema_50_price=110.0, ema_20_price=118.0, return_1m_pct=5.0, return_3m_pct=-6.0,
             high_vol_days_30d=1)
    assert sr.is_recovery_candidate(ok)   # bottomed ~2 months ago: 3M negative, still a recovery
    assert sr.recovery_reject_reason(_tr(**{**ok.__dict__, "return_1m_pct": -1.0})) == "1m"
    assert sr.recovery_reject_reason(_tr(**{**ok.__dict__, "ema_20_price": 125.0})) == "below-ema20"
    assert sr.recovery_reject_reason(_tr(**{**ok.__dict__, "high_vol_days_30d": 0})) == "volume"
    # a recovering stock is not also a Downtrend name
    assert not sr.is_downtrend_watch(_tr(**{**ok.__dict__, "fundamental_score": 70.0}))


def test_turnaround_price_gate():
    falling = _tr(last_price=80.0, ema_50_price=90.0, ema_220_price=100.0, ema_220_slope_20d_pct=-2.0)
    confirmed = _tr(last_price=110.0, ema_50_price=100.0, ema_220_price=95.0)
    stabilising = _tr(last_price=98.0, ema_50_price=100.0, ema_220_price=97.0, ema_220_slope_20d_pct=0.1,
                      return_1m_pct=-2.0)
    assert sr.turnaround_price_state(falling) == "Falling"
    assert sr.turnaround_price_state(confirmed) == "Confirmed"
    assert sr.turnaround_price_state(stabilising) == "Stabilising"
    assert sr.gated_turnaround_stage("Confirming", 70, "Falling") == "Early turnaround"
    assert sr.gated_turnaround_stage("Re-rating underway", 80, "Falling") == "Early turnaround"
    assert sr.gated_turnaround_stage("Confirming", 66, "Confirmed") == "Re-rating underway"
    assert sr.gated_turnaround_stage("Confirming", 60, "Confirmed") == "Confirming"
    assert sr.gated_turnaround_stage("Confirming", 70, None) == "Confirming"   # no price data → unchanged
    assert sr.gated_turnaround_stage("Late / priced in", 70, "Falling") == "Late / priced in"


def test_multiple_bottoms_needs_the_bounce_to_start():
    base = dict(last_price=100.0, ema_220_price=110.0, ema_50_price=104.0, ema_20_price=101.0,
                distance_from_52w_high=0.75, ema_220_slope_20d_pct=-0.5, range_25d_pct=14.0,
                return_1m_pct=-4.0, fundamental_score=65.0, support_level=99.5, support_touches=4,
                pct_above_support=0.5, support_last_touch_sessions=0)
    assert not sr.has_multiple_bottoms(_tr(**base))                                  # POLYCAB: fresh low today
    assert sr.has_multiple_bottoms(_tr(**{**base, "support_last_touch_sessions": 3}))   # bounced 3 days ago
    assert sr.has_multiple_bottoms(_tr(**{**base, "ema_20_price": 99.0}))               # already above EMA20
    assert sr.downtrend_zone(_tr(**{**base, "support_last_touch_sessions": 3, "return_1m_pct": -11.0})) == "Still falling"


def test_still_growing_needs_both_sales_and_profit() -> None:
    from types import SimpleNamespace

    m = lambda sales, profit: SimpleNamespace(sales_growth=sales, profit_growth=profit)
    assert sr.is_still_growing(m(10.0, 15.0))
    assert not sr.is_still_growing(m(9.0, 40.0))
    assert not sr.is_still_growing(m(40.0, 14.0))
    assert not sr.is_still_growing(m(None, 40.0))
