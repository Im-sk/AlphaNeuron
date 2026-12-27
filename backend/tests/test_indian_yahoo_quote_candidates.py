"""Unit tests for India Yahoo quote fallback ordering (.NS / .BO)."""

import unittest

from app.services.yfinance_client import _indian_yahoo_quote_candidates


class TestIndianYahooQuoteCandidates(unittest.TestCase):
    def test_nse_symbol_then_bse(self) -> None:
        self.assertEqual(
            _indian_yahoo_quote_candidates("FOO.NS"),
            ["FOO.NS", "FOO.BO"],
        )

    def test_bse_symbol_then_nse(self) -> None:
        self.assertEqual(
            _indian_yahoo_quote_candidates("FOO.BO"),
            ["FOO.BO", "FOO.NS"],
        )

    def test_plain_symbol_tries_ns_then_bo(self) -> None:
        self.assertEqual(
            _indian_yahoo_quote_candidates("RELIANCE"),
            ["RELIANCE.NS", "RELIANCE.BO"],
        )

    def test_index_no_suffix_chain(self) -> None:
        self.assertEqual(
            _indian_yahoo_quote_candidates("^NSEI"),
            ["^NSEI"],
        )

    def test_other_yahoo_suffix_not_chained(self) -> None:
        self.assertEqual(
            _indian_yahoo_quote_candidates("FOO.L"),
            ["FOO.L"],
        )


if __name__ == "__main__":
    unittest.main()
