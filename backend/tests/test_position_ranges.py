"""Unit tests for pie_config + position_ranges (no pytest required)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest import mock

from app.services import pie_config as pie_config_mod
from app.services.pie_config import (
    PieConfig,
    default_config,
    get_config,
    reset_config_cache,
    validate_config,
)
from app.services.position_ranges import recommend_position_range


def _reset():
    reset_config_cache()


def test_defaults_match_current_config():
    cfg = default_config()
    assert cfg.target_holdings == 10
    assert cfg.max_position_pct == 20.0
    assert cfg.min_position_pct == 5.0
    assert cfg.tier1_pool_pct == 40.0
    assert cfg.tier2_pool_pct == 35.0
    assert cfg.tier3_pool_pct == 25.0
    assert cfg.accumulate_mps == 75.0
    assert cfg.accumulate_growth_visibility == 70.0
    assert cfg.core_hold_mps == 72.0
    assert cfg.hold_score_floor == 48.0
    assert cfg.tier_accumulate_thesis[2] == 70.0
    assert cfg.tier_exit_threshold[3] == 50.0
    assert cfg.conviction_w_biz_quality == 0.25
    assert cfg.alloc_w_conviction == 0.25
    assert cfg.default_manual_score == 5.0
    assert sum(cfg.nms_mb_weights.values()) == 100
    assert sum(cfg.growth_visibility_weights.values()) == 100
    assert validate_config(cfg) == []


def test_get_config_missing_file_uses_defaults():
    _reset()
    with mock.patch.object(pie_config_mod, "_CONFIG_FILE", Path("/nonexistent/pie_config.json")):
        cfg = get_config(force_reload=True)
        assert cfg.target_holdings == 10
        status = pie_config_mod.config_status()
        assert status["source"] == "defaults"
        assert status["exists"] is False


def test_get_config_invalid_json_falls_back():
    _reset()
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "pie_config.json"
        path.write_text("{not-json", encoding="utf-8")
        with mock.patch.object(pie_config_mod, "_CONFIG_FILE", path):
            cfg = get_config(force_reload=True)
            assert cfg.target_holdings == 10
            assert pie_config_mod._cache_source == "defaults_invalid_file"


def test_get_config_valid_override():
    _reset()
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "pie_config.json"
        path.write_text(
            json.dumps({"target_holdings": 20, "max_position_pct": 8.0, "min_position_pct": 2.5}),
            encoding="utf-8",
        )
        with mock.patch.object(pie_config_mod, "_CONFIG_FILE", path):
            cfg = get_config(force_reload=True)
            assert cfg.target_holdings == 20
            assert cfg.max_position_pct == 8.0
            assert cfg.min_position_pct == 2.5
            # unchanged defaults still present
            assert cfg.accumulate_mps == 75.0
            assert pie_config_mod._cache_source == "file"


def test_validate_rejects_bad_min_max():
    cfg = PieConfig(min_position_pct=12.0, max_position_pct=10.0)
    problems = validate_config(cfg)
    assert any("min_position_pct" in p for p in problems)


def test_recommend_accumulate_below_range():
    cfg = default_config()
    # Tier 1 center at n=15 → 40/5 = 8%; range 7–9
    out = recommend_position_range(
        {
            "symbol": "ACUTAAS",
            "allocation_tier": 1,
            "target_weight_pct": 8.0,
            "recommendation": "ACCUMULATE",
        },
        weight_pct=4.2,
        score_inputs={"mps": 80, "conviction_score": 75},
        config=cfg,
        target_holdings=15,
    )
    assert out["action"] == "ACCUMULATE"
    assert out["current_pct"] == 4.2
    assert out["target_low_pct"] >= cfg.min_position_pct
    assert out["target_high_pct"] <= cfg.max_position_pct
    assert out["target_low_pct"] < out["target_high_pct"]
    assert out["gap_pct"] < 0  # underweight vs mid


def test_recommend_never_forces_max():
    cfg = default_config()
    out = recommend_position_range(
        {"allocation_tier": 1, "target_weight_pct": 8.0},
        weight_pct=8.0,
        score_inputs={"mps": 90, "conviction_score": 90},
        config=cfg,
    )
    # High conviction may widen upside, but must not snap center/high to 10 unless center was 10
    assert out["target_high_pct"] < cfg.max_position_pct or out["center_pct"] >= 9.0
    assert out["target_high_pct"] <= cfg.max_position_pct
    assert out["center_pct"] == 8.0


def test_recommend_hold_inside_range():
    cfg = default_config()
    out = recommend_position_range(
        {"allocation_tier": 2, "target_weight_pct": 7.0, "recommendation": "HOLD"},
        weight_pct=7.0,
        config=cfg,
    )
    assert out["action"] == "HOLD"
    assert out["target_low_pct"] <= 7.0 <= out["target_high_pct"]


def test_recommend_trim_overweight():
    cfg = default_config()
    out = recommend_position_range(
        {"allocation_tier": 2, "target_weight_pct": 7.0, "recommendation": "HOLD"},
        weight_pct=9.5,
        config=cfg,
    )
    assert out["action"] in ("TRIM", "REDUCE")
    assert out["gap_pct"] > 0


def test_recommend_reduce_exit_watch():
    cfg = default_config()
    out = recommend_position_range(
        {
            "allocation_tier": 3,
            "target_weight_pct": 5.0,
            "recommendation": "EXIT WATCH",
        },
        weight_pct=5.0,
        config=cfg,
    )
    assert out["action"] == "REDUCE"


def test_recommend_honors_min_max():
    cfg = PieConfig(
        min_position_pct=3.0,
        max_position_pct=10.0,
        range_half_width_pct=5.0,  # would go below min / above max without clamp
    )
    out = recommend_position_range(
        {"allocation_tier": 3, "target_weight_pct": 5.0},
        weight_pct=5.0,
        config=cfg,
    )
    assert out["target_low_pct"] >= 3.0
    assert out["target_high_pct"] <= 10.0


def test_recommend_uses_tier_center_without_target():
    cfg = default_config()
    out = recommend_position_range(
        {"allocation_tier": 1},
        weight_pct=4.0,
        config=cfg,
        target_holdings=15,
    )
    # 40/5 = 8
    assert out["center_pct"] == 8.0
    assert out["action"] == "ACCUMULATE"


def test_excess_holding_position_range_remains_zero():
    """Optimizer target 0 (rank beyond target_holdings) must not snap up to min 3%."""
    _reset()
    r = recommend_position_range(
        {"symbol": "EXCESS", "target_weight_pct": 0.0, "weight_pct": 3.5,
         "allocation_tier": 3, "recommendation": "CONSOLIDATE"},
        config=default_config(),
    )
    assert r["target_low_pct"] == 0.0
    assert r["target_high_pct"] == 0.0
    assert r["center_pct"] == 0.0
    assert r["action"] == "REDUCE"
    assert "outside target holdings" in r["rationale"].lower()
    # Missing target (None) still falls back to the tier center, unchanged.
    r2 = recommend_position_range({"allocation_tier": 3, "weight_pct": 3.5}, config=default_config())
    assert r2["target_low_pct"] >= 3.0


def test_excess_holding_zero_even_when_optimizer_says_hold():
    r = recommend_position_range(
        {"target_weight_pct": 0.0, "weight_pct": 0.0, "recommendation": "HOLD"},
        config=default_config(),
    )
    assert (r["target_low_pct"], r["target_high_pct"]) == (0.0, 0.0)
    assert r["action"] == "REDUCE"


def test_target_holdings_vs_max_cap_warning():
    """target_holdings * max_position_pct < 100 -> portfolio_position_ranges warns."""
    from types import SimpleNamespace
    from app.services import position_ranges as pr

    def run(target_n):
        fake = SimpleNamespace(holdings=[], target_holdings=target_n,
                               account_scope="all", warnings=[], as_of=None)
        with mock.patch.object(pr, "analyze_portfolio", return_value=fake):
            return pr.portfolio_position_ranges(None)["warnings"]

    _reset()
    bad = run(4)  # 4 * 20 = 80 < 100
    assert any("cannot fully allocate" in w for w in bad)
    assert any("at least 5" in w for w in bad)
    assert not any("cannot fully allocate" in w for w in run(10))
    assert not any("cannot fully allocate" in w for w in run(5))  # 100 is enough


def test_user_cap_overrides_config_default():
    """A personal max_position_pct on the analysis wins over the config default."""
    from types import SimpleNamespace
    from app.services import position_ranges as pr

    fake = SimpleNamespace(holdings=[], target_holdings=4, max_position_pct=30.0,
                           account_scope="all", warnings=[], as_of=None)
    _reset()
    with mock.patch.object(pr, "analyze_portfolio", return_value=fake):
        out = pr.portfolio_position_ranges(None)
    assert out["max_position_pct"] == 30.0
    assert not any("cannot fully allocate" in w for w in out["warnings"])  # 4 * 30 = 120


def test_optimizer_settings_personal_cap_roundtrip():
    from app.services import portfolio_optimizer as po
    from tests.test_pie_edge_cases import make_session
    db = make_session()
    try:
        row = po.get_settings(db, "all")
        assert po.effective_max_position_pct(row) == 20.0  # config default
        po.update_settings(db, accounts_param="all", target_holdings=12, max_position_pct=15)
        row = po.get_settings(db, "all")
        assert (row.target_holdings, po.effective_max_position_pct(row)) == (12, 15.0)
        po.update_settings(db, accounts_param="all", reset_max_position_pct=True)
        assert po.effective_max_position_pct(po.get_settings(db, "all")) == 20.0
        assert po.get_settings(db, "all").target_holdings == 12  # untouched by the cap reset
    finally:
        db.close()
