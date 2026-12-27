"""Regression: get_quotes(serve_stale=True) must not block on Yahoo for stale DB rows.

Run:  cd backend && PYTHONPATH=. python -m unittest tests.test_stale_while_revalidate_quotes -v
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401 — register ORM tables on Base.metadata
from app.db import Base
from app.models import PriceCache
from app.services import yfinance_client as yf_mod


class TestServeStaleQuotes(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()

    def tearDown(self) -> None:
        self.db.close()

    def test_serve_stale_skips_sync_yahoo_for_stale_cached_row(self) -> None:
        with patch.object(yf_mod, "refresh_quotes_background", lambda _syms: None):

            def boom(sym: str) -> yf_mod.QuoteInfo:
                raise AssertionError(f"sync Yahoo fetch should not run: {sym}")

            with patch.object(yf_mod, "_fetch_quote", boom):
                stale_at = datetime.now(timezone.utc) - timedelta(days=2)
                self.db.add(
                    PriceCache(
                        symbol="INFY.NS",
                        price=1500.0,
                        previous_close=1480.0,
                        pe=None,
                        peg=None,
                        beta=None,
                        roe=None,
                        roce=None,
                        sector=None,
                        industry=None,
                        market_cap=None,
                        long_name="Infosys",
                        fetched_at=stale_at,
                    )
                )
                self.db.commit()

                out = yf_mod.get_quotes(self.db, ["INFY.NS"], serve_stale=True)
                self.assertEqual(out["INFY.NS"].price, 1500.0)

    def test_serve_stale_still_syncs_when_no_cache_row(self) -> None:
        calls: list[str] = []

        def capture(sym: str) -> yf_mod.QuoteInfo:
            calls.append(sym)
            return yf_mod.QuoteInfo(
                symbol=sym,
                price=1.0,
                previous_close=1.0,
                pe=None,
                peg=None,
                beta=None,
                roe=None,
                roce=None,
                sector=None,
                industry=None,
                market_cap=None,
                long_name="X",
            )

        with patch.object(yf_mod, "refresh_quotes_background", lambda _syms: None):
            with patch.object(yf_mod, "_fetch_quote", capture):
                yf_mod.get_quotes(self.db, ["NEWSYM.NS"], serve_stale=True)
        self.assertEqual(calls, ["NEWSYM.NS"])


if __name__ == "__main__":
    unittest.main()
