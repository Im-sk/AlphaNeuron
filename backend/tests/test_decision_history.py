"""Unit tests for §28 Decision History + §23 Thesis Change Log helpers."""

from __future__ import annotations

from datetime import date, timedelta

from app.services.decision_history import (
    build_score_changes,
    derive_thesis_lines,
    infer_trigger,
)


class _Cal:
    def __init__(self, latest_quarter, results_date):
        self.latest_quarter = latest_quarter
        self.results_date = results_date


class _Db:
    def __init__(self, cal=None):
        self._cal = cal

    def get(self, _model, symbol):
        return self._cal


def test_build_score_changes_nets():
    sc = build_score_changes(78, 89, 83, 91, 72, 86)
    assert sc["gv"]["net"] == 11
    assert sc["mps"]["before"] == 83
    assert sc["mps"]["after"] == 91
    assert sc["capital_allocation"]["net"] == 14


def test_build_score_changes_none_safe():
    sc = build_score_changes(None, 50, 40, None, None, None)
    assert sc["gv"]["before"] is None
    assert sc["gv"]["after"] == 50
    assert sc["gv"]["net"] is None
    assert sc["mps"]["net"] is None


def test_derive_thesis_lines_groups():
    before = {
        "growth_visibility_groups": {
            "revenue_earnings": 70.0,
            "capacity": 50.0,
            "order_book_visibility": 55.0,
        },
        "sub_scores": {"capex": 7.0, "earnings_visibility": 5.0},
    }
    after = {
        "growth_visibility_groups": {
            "revenue_earnings": 85.0,
            "capacity": 72.0,
            "order_book_visibility": 54.0,
        },
        "sub_scores": {"capex": 4.0, "earnings_visibility": 8.0},
    }
    lines = derive_thesis_lines(before, after)
    assert "+ Growth visibility" in lines
    assert "+ Capacity" in lines
    assert "- Debt/capex" in lines
    assert "+ Earnings acceleration" in lines


def test_derive_thesis_lines_empty_when_flat():
    payload = {
        "growth_visibility_groups": {"capacity": 50.0},
        "sub_scores": {"capex": 5.0},
    }
    assert derive_thesis_lines(payload, payload) == []


def test_infer_trigger_results_recent():
    today = date.today()
    db = _Db(_Cal("Q1FY27", today - timedelta(days=10)))
    assert infer_trigger(db, "ABC", today, 70, 72, 80, 81) == "Q1FY27 results"


def test_infer_trigger_score_change():
    today = date.today()
    db = _Db(_Cal("Q1FY27", today - timedelta(days=120)))
    assert infer_trigger(db, "ABC", today, 70, 80, 80, 81) == "score change"


def test_infer_trigger_price_move():
    today = date.today()
    db = _Db(None)
    assert infer_trigger(db, "ABC", today, 70, 72, 80, 82) == "price move"
