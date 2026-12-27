"""Unit tests for IPO fetcher parsing/mapping (no network, in-memory SQLite)."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import IPOListing
from app.services import ipo_fetcher as fetcher


# ── Fixtures (saved sample payloads; no live network) ─────────────────────────

SAMPLE_PAST_ISSUES = [
    {
        "company": "Elevate Campuses Limited",
        "htmSym": "elevate",
        "ipoEndDate": "25-SEP-2026",
        "ipoStartDate": "22-SEP-2026",
        "issuePrice": "   362",
        "linkRemovalDate": "26-SEP-2026",
        "listingDate": "30-SEP-2026",
        "priceRange": "Rs.343 to Rs.362",
        "securityType": "EQ",
        "symbol": "ELEVATE",
    },
    {
        "company": "Coreintegra Consulting Services Limited",
        "htmSym": "corein",
        "ipoEndDate": "25-SEP-2026",
        "ipoStartDate": "22-SEP-2026",
        "issuePrice": "78",
        "linkRemovalDate": "26-SEP-2026",
        "listingDate": "30-SEP-2026",
        "priceRange": "Rs.74 to Rs.78",
        "securityType": "SME",
        "symbol": "COREIN",
    },
    {
        "company": "Tata Capital Housing Finance Limited",
        "htmSym": "tchfl",
        "ipoEndDate": "28-SEP-2026",
        "ipoStartDate": "25-SEP-2026",
        "issuePrice": "######",
        "linkRemovalDate": "29-SEP-2026",
        "listingDate": "29-SEP-2026",
        "priceRange": "Rs.1000\r",
        "securityType": "N0",
        "symbol": "820TCHFL29",
    },
    {
        "company": "Old Co Limited",
        "htmSym": "oldco",
        "ipoEndDate": "01-JAN-2020",
        "ipoStartDate": "01-JAN-2020",
        "issuePrice": "100",
        "linkRemovalDate": "02-JAN-2020",
        "listingDate": "10-JAN-2020",
        "priceRange": "Rs.90 to Rs.100",
        "securityType": "EQ",
        "symbol": "OLDCO",
    },
    {
        "company": "No List Date Ltd",
        "htmSym": "nolist",
        "ipoEndDate": "01-SEP-2026",
        "ipoStartDate": "01-SEP-2026",
        "issuePrice": "50",
        "linkRemovalDate": "02-SEP-2026",
        "listingDate": "-",
        "priceRange": "Rs.45 to Rs.50",
        "securityType": "EQ",
        "symbol": "NOLIST",
    },
    {
        "company": "Band Only Ltd",
        "htmSym": "bandonly",
        "ipoEndDate": "20-SEP-2026",
        "ipoStartDate": "18-SEP-2026",
        "issuePrice": "-",
        "linkRemovalDate": "21-SEP-2026",
        "listingDate": "25-SEP-2026",
        "priceRange": "Rs.110 to Rs.120",
        "securityType": "EQ",
        "symbol": "BANDONLY",
    },
]

SAMPLE_EQUITY_L_CSV = """SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE
ELEVATE,Elevate Campuses Limited,EQ,30-SEP-2026,10,1,INE000A01001,10
OLDCO,Old Company Limited,EQ,10-JAN-2020,10,1,INE000B01001,10
820DEBT,Debt Thing,N0,29-SEP-2026,1000,1,INE000C01001,1000
CENTEXT-RE,Century Extrusions Limited-RE,BE,23-SEP-2026,1,1,INE000D01001,1
"""


def _memory_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    return Session()


# ── Parsing helpers ───────────────────────────────────────────────────────────

def test_parse_date_formats():
    assert fetcher._parse_date("30-SEP-2026") == date(2026, 9, 30)
    assert fetcher._parse_date("30-Sep-2026") == date(2026, 9, 30)
    assert fetcher._parse_date("2026-09-30") == date(2026, 9, 30)
    assert fetcher._parse_date("-") is None
    assert fetcher._parse_date(None) is None


def test_extract_tolerant_keys():
    row = {"companyName": "", "company": "Acme Ltd", "Symbol": "ACME"}
    assert fetcher._extract(row, "companyName", "company") == "Acme Ltd"
    assert fetcher._extract(row, "symbol", "Symbol") == "ACME"
    assert fetcher._extract(row, "missing") is None


def test_parse_issue_price_from_padded_and_band():
    assert fetcher._parse_issue_price({"issuePrice": "   362"}) == 362.0
    assert fetcher._parse_issue_price({"issuePrice": "######", "priceRange": "Rs.1000"}) == 1000.0
    assert fetcher._parse_issue_price({"issuePrice": "-", "priceRange": "Rs.110 to Rs.120"}) == 120.0
    assert fetcher._parse_issue_price({"issuePrice": "Rs.208 to Rs.220"}) == 220.0


def test_normalize_symbol_strips_suffix_and_debt():
    assert fetcher._normalize_symbol("elevate.NS") == "ELEVATE"
    assert fetcher._normalize_symbol("820TCHFL29") is None
    assert fetcher._normalize_symbol("CENTEXT-RE") is None
    assert fetcher._normalize_symbol("-") is None


def test_normalize_past_issue_row_filters():
    eq = fetcher._normalize_past_issue_row(SAMPLE_PAST_ISSUES[0])
    assert eq is not None
    assert eq["symbol"] == "ELEVATE"
    assert eq["issuePrice"] == 362.0
    assert eq["listingDate"] == "2026-09-30"

    debt = fetcher._normalize_past_issue_row(SAMPLE_PAST_ISSUES[2])
    assert debt is None  # N0 debt

    undated = fetcher._normalize_past_issue_row(SAMPLE_PAST_ISSUES[4])
    assert undated is None

    band = fetcher._normalize_past_issue_row(SAMPLE_PAST_ISSUES[5])
    assert band is not None
    assert band["issuePrice"] == 120.0


def test_upsert_filters_old_and_debt_via_normalized():
    db = _memory_db()
    try:
        cutoff = date.today() - timedelta(days=fetcher._LOOKBACK_DAYS)
        recent = []
        for row in SAMPLE_PAST_ISSUES:
            norm = fetcher._normalize_past_issue_row(row)
            if not norm:
                continue
            ld = fetcher._parse_date(norm["listingDate"])
            if ld and ld >= cutoff:
                recent.append(norm)
        # Also pass a raw old row to ensure upsert skips it
        count = fetcher.upsert_ipo_listings(db, recent + [SAMPLE_PAST_ISSUES[3]], source="test")
        rows = db.scalars(select(IPOListing).order_by(IPOListing.symbol)).all()
        symbols = {r.symbol for r in rows}
        assert "ELEVATE" in symbols
        assert "COREIN" in symbols
        assert "BANDONLY" in symbols
        assert "OLDCO" not in symbols
        assert "820TCHFL29" not in symbols
        elevate = db.get(IPOListing, "ELEVATE")
        assert elevate is not None
        assert elevate.issue_price == 362.0
        assert elevate.listing_date == date(2026, 9, 30)
        assert elevate.source == "test"
        assert count == len(symbols)
    finally:
        db.close()


def test_upsert_dedupes_duplicate_symbols():
    db = _memory_db()
    try:
        today = date.today()
        rows = [
            {
                "symbol": "DUPCO",
                "companyName": "Dup Older",
                "listingDate": (today - timedelta(days=10)).isoformat(),
                "issuePrice": 50.0,
            },
            {
                "symbol": "DUPCO",
                "companyName": "Dup Newer",
                "listingDate": today.isoformat(),
                "issuePrice": 55.0,
            },
        ]
        n = fetcher.upsert_ipo_listings(db, rows, source="dup")
        assert n == 1
        row = db.get(IPOListing, "DUPCO")
        assert row is not None
        assert row.company_name == "Dup Newer"
        assert row.issue_price == 55.0
        assert row.listing_date == today
    finally:
        db.close()


def test_upsert_keeps_existing_on_empty_caller_path():
    """refresh_ipo_listings keeps DB when fetch returns []; upsert itself is additive."""
    db = _memory_db()
    try:
        fetcher.upsert_ipo_listings(
            db,
            [
                {
                    "symbol": "KEEPME",
                    "companyName": "Keep Me Ltd",
                    "listingDate": date.today().isoformat(),
                    "issuePrice": 10.0,
                }
            ],
            source="seed",
        )
        assert db.get(IPOListing, "KEEPME") is not None
        # Empty upsert should not delete
        n = fetcher.upsert_ipo_listings(db, [], source="empty")
        assert n == 0
        assert db.get(IPOListing, "KEEPME") is not None
        assert db.get(IPOListing, "KEEPME").company_name == "Keep Me Ltd"
    finally:
        db.close()


def test_equity_l_csv_parse_logic():
    """Exercise EQUITY_L row shaping without network (inline CSV parse)."""
    import csv
    import io

    reader = csv.DictReader(io.StringIO(SAMPLE_EQUITY_L_CSV))
    cutoff = date.today() - timedelta(days=fetcher._LOOKBACK_DAYS)
    out = []
    for row in reader:
        def _col(*names):
            for name in names:
                for k, v in row.items():
                    if k is not None and k.strip().upper() == name.upper():
                        return None if v is None else str(v).strip()
            return None

        symbol = fetcher._normalize_symbol(_col("SYMBOL"))
        if not symbol:
            continue
        listing_date = fetcher._parse_date(_col("DATE OF LISTING"))
        if listing_date is None or listing_date < cutoff:
            continue
        out.append({"symbol": symbol, "listingDate": listing_date.isoformat()})

    symbols = {r["symbol"] for r in out}
    assert "ELEVATE" in symbols
    assert "OLDCO" not in symbols
    assert "820DEBT" not in symbols
    assert "CENTEXT-RE" not in symbols
