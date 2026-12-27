from app.services.symbols import plain_symbol, yf_symbol
from app.services.yfinance_client import from_yf_symbol, to_yf_symbol


def test_plain_symbol_strips_only_trailing_suffix():
    assert plain_symbol(" reliance.ns ") == "RELIANCE"
    assert plain_symbol("TCS.BO") == "TCS"
    assert plain_symbol("INFY") == "INFY"
    assert plain_symbol("M&M.NS") == "M&M"
    assert plain_symbol("^NSEI") == "^NSEI"
    assert plain_symbol(None) == ""


def test_yf_symbol():
    assert yf_symbol("reliance") == "RELIANCE.NS"
    assert yf_symbol("TCS", exchange="BSE") == "TCS.BO"
    assert yf_symbol("INFY.NS") == "INFY.NS"
    assert yf_symbol("^NSEI") == "^NSEI"


def test_legacy_names_delegate():
    assert from_yf_symbol is plain_symbol
    assert to_yf_symbol is yf_symbol
