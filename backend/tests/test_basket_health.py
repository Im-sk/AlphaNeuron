"""Regression: KPI basket health detects empty series and identical cadence curves.

Run:  cd backend && PYTHONPATH=. python -m unittest tests.test_basket_health -v
"""

from __future__ import annotations

import unittest
from datetime import date, datetime, timezone

from app.schemas.common import BasketPerformanceSeries, BasketPoint, BasketSeries
from app.services.basket_health import (
    _curve_signature,
    validate_basket_snapshot,
    snapshot_has_errors,
)


def _kpi_series(
    series_id: str,
    values: list[float],
    *,
    cadence: str = "W",
) -> BasketPerformanceSeries:
    start = date(2026, 7, 1)
    points = [
        BasketPoint(date=date(start.year, start.month, start.day + i), index_value=v)
        for i, v in enumerate(values)
    ]
    bench = BasketSeries(
        id="nifty50",
        label="NIFTY 50",
        basket_type="benchmark",
        points=points,
        method="benchmark",
    )
    kpi = BasketSeries(
        id=series_id,
        label=series_id.title(),
        basket_type="kpi",
        points=points,
        method="reshuffle",
    )
    return BasketPerformanceSeries(
        range="1M",
        top_n=7,
        cadence=cadence,
        series=[kpi, bench],
        warnings=[],
        as_of=datetime.now(timezone.utc),
    )


class TestBasketHealth(unittest.TestCase):
    def test_validate_flags_empty_kpi_series(self) -> None:
        empty = BasketPerformanceSeries(
            range="1M",
            top_n=7,
            cadence="W",
            series=[
                BasketSeries(
                    id="momentum",
                    label="Momentum",
                    basket_type="kpi",
                    points=[],
                    method="reshuffle",
                ),
                BasketSeries(
                    id="nifty50",
                    label="NIFTY 50",
                    basket_type="benchmark",
                    points=[BasketPoint(date=date(2026, 7, 1), index_value=100.0)],
                    method="benchmark",
                ),
            ],
            warnings=[],
            as_of=datetime.now(timezone.utc),
        )
        issues = validate_basket_snapshot(empty)
        self.assertTrue(snapshot_has_errors(issues))
        self.assertTrue(any(i.code == "kpi_series_empty" for i in issues))

    def test_cadence_signatures_differ_for_different_curves(self) -> None:
        w = _kpi_series("momentum", [100.0, 101.0, 102.5], cadence="W")
        m = _kpi_series("momentum", [100.0, 100.5, 101.0], cadence="M")
        self.assertNotEqual(_curve_signature(w, "momentum"), _curve_signature(m, "momentum"))

    def test_cadence_signatures_match_for_identical_curves(self) -> None:
        w = _kpi_series("momentum", [100.0, 101.0, 102.0], cadence="W")
        m = _kpi_series("momentum", [100.0, 101.0, 102.0], cadence="M")
        self.assertEqual(_curve_signature(w, "momentum"), _curve_signature(m, "momentum"))


if __name__ == "__main__":
    unittest.main()
