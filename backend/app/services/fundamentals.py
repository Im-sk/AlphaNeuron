from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Optional

import httpx
import yfinance as yf
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal
from ..models import FundamentalsSourceValue, Holding, StockFundamentals, WatchlistItem
from ..schemas.common import FundamentalsRead
from .background_refresh import BackgroundRefresh
from .yfinance_client import to_yf_symbol
from app.services.numeric import safe_float

logger = logging.getLogger(__name__)

# When True, only Yahoo (Tier 4) is used regardless of other source enabled flags.
# Set via refresh_stale_fundamentals() to avoid Screener/FinCrux noise in scheduled jobs.
_YAHOO_ONLY_MODE: bool = False


FUNDAMENTAL_FIELDS = (
    "pe",
    "peg",
    "roe",
    "roce",
    "beta",
    "eps",
    "book_value",
    "debt_to_equity",
    "market_cap",
    "dividend_yield",
    "sales_growth",
    "profit_growth",
    "operating_margin",
    "net_profit_margin",
)


@dataclass
class FundamentalsSnapshot:
    symbol: str
    pe: Optional[float] = None
    peg: Optional[float] = None
    roe: Optional[float] = None
    roce: Optional[float] = None
    beta: Optional[float] = None
    eps: Optional[float] = None
    book_value: Optional[float] = None
    debt_to_equity: Optional[float] = None
    market_cap: Optional[float] = None
    dividend_yield: Optional[float] = None
    sales_growth: Optional[float] = None
    profit_growth: Optional[float] = None
    operating_margin: Optional[float] = None
    net_profit_margin: Optional[float] = None
    source: str = "unknown"
    confidence_score: float = 0.0
    validation_status: str = "unknown"
    reconciliation: dict[str, str] | None = None
    updated_at: datetime | None = None


def _clean_symbols(symbols: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in symbols:
        s = (raw or "").strip().upper()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def _fresh(dt: datetime | None) -> bool:
    if dt is None:
        return False
    t = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() < settings.fundamentals_cache_ttl_seconds


def _fnum(value) -> Optional[float]:
    return safe_float(value, reject_inf=False)


def _ratio_pct(value, *, scale: str = "auto") -> Optional[float]:
    """Convert a source value to percent points (e.g. 24.0 for 24%).

    scale:
      "ratio"   — always ×100 (Yahoo returnOnEquity / margins / growth).
      "percent" — already percent points (Screener/Fincrux HTML numbers).
      "auto"    — legacy heuristic only for unknown scrapers; prefer declared
                  scale at call sites. abs(v)<=2 → ×100 is unsafe for tiny
                  legitimate percents (e.g. 0.71% → must not become 71).
    """
    v = _fnum(value)
    if v is None:
        return None
    if scale == "ratio":
        return v * 100.0
    if scale == "percent":
        return v
    # auto: keep heuristic for non-Yahoo scrapers that mix scales, but only
    # treat values clearly in (-1, 1) excluding extremes as ratios. Values
    # with abs in [1, 2] are ambiguous — leave as percent to avoid
    # STLTECH-style 1.24% → 124 mis-scales.
    if abs(v) < 1.0:
        return v * 100.0
    return v


def _yahoo_dividend_yield_pct(value) -> Optional[float]:
    """Yahoo dividendYield: older yfinance used ratio (0.015=1.5%); newer often percent.

    Detect: abs(v) <= 1 → treat as ratio → ×100; else already percent.
    """
    v = _fnum(value)
    if v is None:
        return None
    if abs(v) <= 1.0:
        return v * 100.0
    return v


def _yahoo_debt_to_equity_ratio(value) -> Optional[float]:
    """Yahoo debtToEquity is percent-like (48.3 means 0.483×) → plain ratio."""
    v = _fnum(value)
    if v is None:
        return None
    return v / 100.0


def _positive(value) -> Optional[float]:
    v = _fnum(value)
    if v is None or v <= 0:
        return None
    return v


def _extract_after_label(text: str, labels: tuple[str, ...]) -> Optional[float]:
    for label in labels:
        # "Return on Equity 10 Years: %" is a table heading, not a value of 10.
        pattern = rf"{re.escape(label)}\s*(?:₹|Rs\.?)?\s*([-+]?\d[\d,]*(?:\.\d+)?)(?![\d,.]|\s*Years?\b)"
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            return _fnum(match.group(1).replace(",", ""))
    return None


def _validate(snapshot: FundamentalsSnapshot) -> FundamentalsSnapshot:
    anomalies: list[str] = []

    if snapshot.pe is not None and snapshot.pe <= 0:
        anomalies.append("non_positive_pe")
        snapshot.pe = None
    if snapshot.peg is not None and snapshot.peg <= 0:
        anomalies.append("non_positive_peg")
        snapshot.peg = None
    for field in ("roe", "roce", "operating_margin", "net_profit_margin"):
        value = getattr(snapshot, field)
        if value is not None and abs(value) > 200:
            anomalies.append(f"{field}_outlier")
            setattr(snapshot, field, None)
    if snapshot.debt_to_equity is not None and snapshot.debt_to_equity < 0:
        anomalies.append("negative_debt_to_equity")
        snapshot.debt_to_equity = None
    if snapshot.dividend_yield is not None and snapshot.dividend_yield < 0:
        anomalies.append("negative_dividend_yield")
        snapshot.dividend_yield = None

    available = sum(1 for f in FUNDAMENTAL_FIELDS if getattr(snapshot, f) is not None)
    coverage = available / len(FUNDAMENTAL_FIELDS)
    confidence = 0.25 + coverage * 0.65
    confidence -= min(len(anomalies) * 0.10, 0.35)
    if snapshot.source == "yahoo":
        confidence -= 0.05  # useful fallback, but not a filings-grade source.
    snapshot.confidence_score = max(min(confidence, 1.0), 0.0)
    snapshot.updated_at = snapshot.updated_at or datetime.now(timezone.utc)

    if anomalies:
        snapshot.validation_status = "anomaly"
        logger.info(
            "Fundamentals anomalies for %s from %s: %s",
            snapshot.symbol,
            snapshot.source,
            ",".join(anomalies),
        )
    else:
        snapshot.validation_status = "ok" if available else "missing"
    return snapshot


class FundamentalsSource:
    name = "base"
    enabled = False
    # Lower = higher quality. Reconciler uses this to pick the best value
    # per field when multiple sources provide it.
    quality_tier: int = 99

    def fetch(self, symbols: list[str]) -> dict[str, FundamentalsSnapshot]:
        raise NotImplementedError


_ONCE_MISREAD = ("roe", "sales_growth", "profit_growth")
_RATE_LIMIT_WAITS = (5, 20)  # seconds; Screener answers 429 when pages are asked for too quickly


def screener_get(client, url: str):
    """GET a Screener page, waiting and retrying when rate-limited."""
    resp = client.get(url)
    for wait in _RATE_LIMIT_WAITS:
        if resp.status_code != 429:
            break
        time.sleep(wait)
        resp = client.get(url)
    return resp


def screener_page_rank(text: str) -> int:
    """How complete a Screener page is: 0 empty, 1 price figures only, 2 ratios filled in.

    A company that reports standalone only has an empty or half-empty consolidated page, so the standalone
    page is used when it is the more complete one.
    """
    if not re.search(r"Market Cap\s*₹\s*\d", text):
        return 0
    return 2 if re.search(r"ROCE\s*[-+]?\d", text) else 1


def _screener_growth_pct(text: str, key: str) -> Optional[float]:
    """Period-aware compounded growth (percent points) via screener_refresh's parser."""
    try:
        from .screener_refresh import parse_screener_page_text

        v = parse_screener_page_text(text).get(key)
    except Exception:  # noqa: BLE001 — never break the fundamentals chain
        return None
    return None if v is None else round(float(v) * 100.0, 2)


class ScreenerSource(FundamentalsSource):
    name = "screener"
    # ── ARCHITECTURE READY — PENDING ACTIVATION ───────────────────────────────
    # Screener.in is Tier-1 for Indian fundamentals (PE, ROE, ROCE, margins,
    # compounded growth rates, D/E, book value — far more accurate than Yahoo).
    # Implementation complete in _fetch_one() below. Disabled by default:
    #   - Office network blocks screener.in (SSL/firewall)
    #   - Enable from personal Mac / VPN: SCREENER_API_ENABLED=true in .env
    # When enabled, all Portfolio Intelligence Engine scores automatically improve
    # (Growth Visibility, MPS, Conviction, Thesis Health) — no code changes.
    # ──────────────────────────────────────────────────────────────────────────
    @property
    def enabled(self) -> bool:  # type: ignore[override]
        return settings.screener_api_enabled
    quality_tier = 1   # Primary NSE/BSE filing data — most accurate for India

    _HEADERS = {"User-Agent": "Mozilla/5.0 (AlphaNeuron fundamentals)"}

    def fetch(self, symbols: list[str]) -> dict[str, FundamentalsSnapshot]:
        result: dict[str, FundamentalsSnapshot] = {}
        consecutive_ssl_failures = 0
        for symbol in symbols:
            if consecutive_ssl_failures >= 2:
                # Circuit breaker: Screener SSL is blocked for this session.
                # Log once at INFO, then stay quiet for remaining symbols.
                if consecutive_ssl_failures == 2:
                    logger.info(
                        "Screener SSL blocked (%d consecutive failures) — skipping remaining %d symbols. "
                        "Historical data will be used as fallback. Enable via home network / VPN.",
                        consecutive_ssl_failures, len(symbols) - symbols.index(symbol),
                    )
                consecutive_ssl_failures += 1
                continue
            metrics, ssl_failed = self._fetch_one(symbol)
            if ssl_failed:
                consecutive_ssl_failures += 1
            else:
                consecutive_ssl_failures = 0
            if metrics is None:
                continue
            result[symbol] = _validate(
                FundamentalsSnapshot(symbol=symbol, source=self.name, **metrics)
            )
        return result

    def _fetch_one(self, symbol: str) -> tuple[dict[str, Optional[float]] | None, bool]:
        """Returns (metrics_dict_or_None, ssl_failed_bool)."""
        # Try consolidated first, fall back to standalone, then bare company page.
        urls = [
            f"https://www.screener.in/company/{symbol}/consolidated/",
            f"https://www.screener.in/company/{symbol}/",
        ]
        text: str | None = None
        ssl_failed = False
        for url in urls:
            try:
                with httpx.Client(
                    timeout=15.0,
                    follow_redirects=True,
                    headers=self._HEADERS,
                ) as client:
                    resp = screener_get(client, url)
                    if resp.status_code == 200:
                        page = BeautifulSoup(resp.text, "html.parser").get_text(" ", strip=True)
                        if screener_page_rank(page) > screener_page_rank(text or ""):
                            text = page
                        if screener_page_rank(page) == 2:
                            break
                    # 404 or an incomplete consolidated page → try the next URL
            except Exception as exc:  # noqa: BLE001
                exc_str = str(exc)
                is_ssl = "SSL" in exc_str or "EOF" in exc_str or "Connection reset" in exc_str
                if is_ssl:
                    ssl_failed = True
                    logger.debug("Screener SSL blocked for %s: %s", symbol, exc_str[:80])
                else:
                    logger.debug("Screener fetch failed for %s (%s): %s", symbol, url, exc_str[:120])
        if text is None:
            return None, ssl_failed

        # Screener HTML numbers are already percent points (e.g. ROE 24.5).
        return {
            "pe":               _positive(_extract_after_label(text, ("Stock P/E", "P/E"))),
            "roe":              _ratio_pct(_extract_after_label(text, ("ROE", "Return on equity")), scale="percent"),
            "roce":             _ratio_pct(_extract_after_label(text, ("ROCE", "Return on capital employed")), scale="percent"),
            "eps":              _fnum(_extract_after_label(text, ("EPS",))),
            "book_value":       _fnum(_extract_after_label(text, ("Book Value",))),
            "market_cap":       _fnum(_extract_after_label(text, ("Market Cap", "Market Cap ₹"))),
            "dividend_yield":   _ratio_pct(_extract_after_label(text, ("Dividend Yield",)), scale="percent"),
            "debt_to_equity":   _fnum(_extract_after_label(text, ("Debt to equity", "Debt / Equity"))),
            "operating_margin": _ratio_pct(_extract_after_label(text, ("OPM", "Operating Profit Margin")), scale="percent"),
            "net_profit_margin":_ratio_pct(_extract_after_label(text, ("NPM", "Net Profit Margin")), scale="percent"),
            # Growth — use the dedicated period-aware parser (3Y preferred, TTM fallback).
            # The naive label match below used to read "10" from "10 Years" (constant 10%).
            # screener_refresh returns ratios (0.59); this source stores percent points.
            "sales_growth":     _screener_growth_pct(text, "sales_growth"),
            "profit_growth":    _screener_growth_pct(text, "profit_growth"),
        }, False  # ssl_failed=False when we successfully got text


class TrendlyneSource(FundamentalsSource):
    name = "trendlyne"
    enabled = False
    quality_tier = 2   # Would be tier-2 if API were available

    def fetch(self, symbols: list[str]) -> dict[str, FundamentalsSnapshot]:
        # No free public API available.
        return {}


class TickertapeSource(FundamentalsSource):
    """Tickertape public API — free, no API key required.

    Flow:
    1. Search ``api.tickertape.in/search`` to resolve NSE symbol → sid + slug.
    2. Fetch ``api.tickertape.in/stocks/financials/info/{sid}`` for TTM ratios.
    3. Fetch ``api.tickertape.in/stocks/ratios/{sid}?period=annual`` for
       historical growth rates (sales, profit CAGR).

    All endpoints return JSON without auth.  The scorecard endpoint exists but
    returns locked data for non-subscribers, so we skip it.
    """

    name = "tickertape"
    enabled = False   # DISABLED: api.tickertape.in returning 403 for all endpoints — re-enable when fixed
    quality_tier = 3   # Aggregated from official sources; reliable but indirect

    _BASE = "https://api.tickertape.in"
    _HEADERS = {
        "User-Agent": "Mozilla/5.0 (AlphaNeuron/1.0)",
        "Accept": "application/json",
    }

    # ── resolve NSE ticker → tickertape sid ──────────────────────────────────

    def _resolve_sid(self, client: httpx.Client, symbol: str) -> Optional[str]:
        try:
            r = client.get(
                f"{self._BASE}/search",
                params={"text": symbol, "types": "stock"},
                timeout=8.0,
            )
            r.raise_for_status()
            data = r.json()
            stocks = (data.get("data") or {}).get("stocks") or []
            if not stocks:
                return None
            # Prefer an exact ticker match; otherwise take the first result.
            for s in stocks:
                if str(s.get("sid", "")).upper() == symbol.upper():
                    return str(s["sid"])
            return str(stocks[0]["sid"])
        except Exception as exc:  # noqa: BLE001
            logger.debug("Tickertape sid lookup failed for %s: %s", symbol, exc)
            return None

    # ── fetch TTM key ratios ─────────────────────────────────────────────────

    def _fetch_ratios(self, client: httpx.Client, sid: str) -> dict:
        """Returns a flat dict of the latest available TTM financial metrics."""
        metrics: dict = {}
        endpoints = [
            f"{self._BASE}/stocks/financials/info/{sid}",
            f"{self._BASE}/stocks/financials/ratios/{sid}?period=annual&offset=0&count=1",
        ]
        for url in endpoints:
            try:
                r = client.get(url, timeout=10.0)
                if r.status_code != 200:
                    continue
                payload = r.json()
                # Both endpoints wrap data under "data"; unwrap one level.
                data = payload.get("data") or payload
                if isinstance(data, list) and data:
                    data = data[0]
                if isinstance(data, dict):
                    metrics.update(data)
            except Exception as _tt_err:  # noqa: BLE001
                logger.debug("Tickertape field parse failed: %s", _tt_err)
        return metrics

    def _parse(self, raw: dict) -> dict[str, Optional[float]]:
        """Map Tickertape JSON keys → our FundamentalsSnapshot fields."""

        def g(*keys):
            for k in keys:
                v = raw.get(k)
                if v is not None:
                    return v
            return None

        pe = _positive(g("pe", "ttmPe", "trailingPE"))
        peg = _positive(g("peg", "pegRatio"))
        roe = _ratio_pct(g("roe", "returnOnEquity"))
        roce = _ratio_pct(g("roce", "returnOnCapitalEmployed"))
        dte = _fnum(g("dte", "debtToEquity", "de"))
        opm = _ratio_pct(g("opm", "operatingMargin", "ebitdaMargin"))
        npm = _ratio_pct(g("npm", "netMargin", "profitMargin"))
        bv = _fnum(g("bookValue", "bvps"))
        eps = _fnum(g("eps", "ttmEps"))
        mktcap = _fnum(g("marketCap", "mcap"))
        div_yield = _ratio_pct(g("dividendYield", "divYield"))
        sales_g = _ratio_pct(g("salesGrowth", "revenueGrowth", "salesCagr3yr", "revenueCagr"))
        profit_g = _ratio_pct(g("profitGrowth", "netProfitGrowth", "patCagr3yr", "earningsGrowth"))

        return {
            "pe": pe, "peg": peg, "roe": roe, "roce": roce,
            "debt_to_equity": dte, "operating_margin": opm,
            "net_profit_margin": npm, "book_value": bv, "eps": eps,
            "market_cap": mktcap, "dividend_yield": div_yield,
            "sales_growth": sales_g, "profit_growth": profit_g,
        }

    def fetch(self, symbols: list[str]) -> dict[str, FundamentalsSnapshot]:
        result: dict[str, FundamentalsSnapshot] = {}
        with httpx.Client(headers=self._HEADERS, follow_redirects=True) as client:
            for symbol in symbols:
                sid = self._resolve_sid(client, symbol)
                if not sid:
                    logger.debug("Tickertape: no sid found for %s", symbol)
                    continue
                raw = self._fetch_ratios(client, sid)
                if not raw:
                    continue
                parsed = self._parse(raw)
                if not any(v is not None for v in parsed.values()):
                    continue
                result[symbol] = _validate(
                    FundamentalsSnapshot(symbol=symbol, source=self.name, **parsed)
                )
        return result


class OfficialExchangeSource(FundamentalsSource):
    name = "nse_bse"
    enabled = False
    quality_tier = 1   # Would be tier-1 alongside Screener once implemented

    def fetch(self, symbols: list[str]) -> dict[str, FundamentalsSnapshot]:
        # NSE/BSE filings are best used for future financial statement ingestion.
        return {}


class FincruxSource(FundamentalsSource):
    """Fincrux.org free JSON API — no API key required.

    Endpoint: GET https://fincrux.org/api/financials/{NSE_SYMBOL}
    Returns structured JSON with top_ratios, P&L, balance sheet, ratios array.
    Good fallback for ROCE, ROE, growth data that Screener scraping may miss.

    STATUS: Disabled — fincrux.org returning HTTP 500 for all symbols (API down/changed).
    Re-enable when API is confirmed working.
    """
    name = "fincrux"
    enabled = False   # DISABLED: fincrux.org returning HTTP 500 for all symbols — API down/changed
    quality_tier = 2   # Sources from official filings, structured clean JSON

    _BASE = "https://fincrux.org/api/financials"
    _HEADERS = {"User-Agent": "Mozilla/5.0 (AlphaNeuron/1.0)", "Accept": "application/json"}

    def fetch(self, symbols: list[str]) -> dict[str, FundamentalsSnapshot]:
        result: dict[str, FundamentalsSnapshot] = {}
        with httpx.Client(headers=self._HEADERS, follow_redirects=True, timeout=15.0) as client:
            for symbol in symbols:
                snap = self._fetch_one(client, symbol)
                if snap:
                    result[symbol] = snap
        return result

    def _fetch_one(self, client: httpx.Client, symbol: str) -> Optional[FundamentalsSnapshot]:
        try:
            resp = client.get(f"{self._BASE}/{symbol}")
            if resp.status_code != 200:
                return None
            payload = resp.json()
            if str(payload.get("success", "false")).lower() != "true":
                return None
            data = payload.get("data", {})
        except Exception as exc:  # noqa: BLE001
            logger.debug("Fincrux failed for %s: %s", symbol, exc)
            return None

        top = data.get("top_ratios", {})

        def _ratio_str(key: str) -> Optional[float]:
            """Parse strings like '12.5%' or '₹432' into float."""
            v = top.get(key)
            if not v:
                return None
            cleaned = re.sub(r"[₹%,\s]", "", str(v))
            return _fnum(cleaned)

        # Fincrux strings like '12.5%' are already percent points after strip.
        pe       = _positive(_ratio_str("Stock P/E"))
        roe      = _ratio_pct(_ratio_str("ROE"), scale="percent")
        roce     = _ratio_pct(_ratio_str("ROCE"), scale="percent")
        bv       = _fnum(_ratio_str("Book Value"))
        mktcap   = _fnum(_ratio_str("Market Cap"))
        div_yld  = _ratio_pct(_ratio_str("Dividend Yield"), scale="percent")

        # ── ratios array (annual time-series) ────────────────────────────────
        sales_g: Optional[float] = None
        profit_g: Optional[float] = None
        opm: Optional[float] = None
        dte: Optional[float] = None

        ratios_rows = data.get("ratios", [])
        # Each row is {"metric": "Sales Growth %", "values": [...], "ttm": val}
        # We prefer TTM or the first (most recent) value in values[]
        for row in ratios_rows:
            metric = str(row.get("metric", "")).lower()
            ttm = row.get("ttm")
            first = (row.get("values") or [None])[0]
            val = ttm if ttm is not None else first

            if "sales growth" in metric or "revenue growth" in metric:
                sales_g = _ratio_pct(_fnum(val), scale="percent")
            elif "profit growth" in metric or "pat growth" in metric or "net profit growth" in metric:
                profit_g = _ratio_pct(_fnum(val), scale="percent")
            elif "operating margin" in metric or "opm" in metric:
                opm = _ratio_pct(_fnum(val), scale="percent")
            elif "debt to equity" in metric or "d/e" in metric or "dte" in metric:
                dte = _fnum(val)

        snap = FundamentalsSnapshot(
            symbol=symbol,
            source=self.name,
            pe=pe, roe=roe, roce=roce, book_value=bv,
            market_cap=mktcap, dividend_yield=div_yld,
            sales_growth=sales_g, profit_growth=profit_g,
            operating_margin=opm, debt_to_equity=dte,
        )
        return _validate(snap)


class YahooFundamentalsSource(FundamentalsSource):
    name = "yahoo"
    enabled = True
    quality_tier = 4   # Global aggregator — weakest for India-specific metrics (no ROCE)

    def fetch(self, symbols: list[str]) -> dict[str, FundamentalsSnapshot]:
        result: dict[str, FundamentalsSnapshot] = {}
        for plain in symbols:
            info = self._fetch_info(plain)
            if not info:
                continue

            pe = _positive(info.get("trailingPE"))
            eps = _fnum(info.get("trailingEps"))
            peg = _positive(info.get("pegRatio") or info.get("trailingPegRatio"))
            # Yahoo ratio fields → always ×100 to percent points.
            growth = _ratio_pct(
                info.get("earningsGrowth") or info.get("earningsQuarterlyGrowth"),
                scale="ratio",
            )
            if peg is None and pe is not None and growth not in (None, 0):
                peg = pe / growth

            snapshot = FundamentalsSnapshot(
                symbol=plain,
                pe=pe,
                peg=peg,
                roe=_ratio_pct(info.get("returnOnEquity"), scale="ratio"),
                roce=_ratio_pct(
                    info.get("returnOnCapitalEmployed") or info.get("returnOnInvestedCapital"),
                    scale="ratio",
                ),
                beta=_fnum(info.get("beta")),
                eps=eps,
                book_value=_fnum(info.get("bookValue")),
                debt_to_equity=_yahoo_debt_to_equity_ratio(info.get("debtToEquity")),
                market_cap=_fnum(info.get("marketCap")),
                dividend_yield=_yahoo_dividend_yield_pct(info.get("dividendYield")),
                sales_growth=_ratio_pct(info.get("revenueGrowth"), scale="ratio"),
                profit_growth=growth,
                operating_margin=_ratio_pct(info.get("operatingMargins"), scale="ratio"),
                net_profit_margin=_ratio_pct(info.get("profitMargins"), scale="ratio"),
                source=self.name,
            )
            result[plain] = _validate(snapshot)
        return result

    def _fetch_info(self, plain: str) -> dict:
        """Try NSE (.NS) first; fall back to BSE (.BO) for stocks not listed on NSE."""
        for suffix in (".NS", ".BO"):
            ysym = f"{plain.strip().upper()}{suffix}"
            try:
                info = yf.Ticker(ysym).info or {}
                if not isinstance(info, dict):
                    continue
                # Confirm Yahoo actually has data (not an empty shell)
                has_data = info.get("trailingPE") or info.get("returnOnEquity") or info.get("bookValue")
                if has_data:
                    logger.debug("Yahoo fundamentals: %s found via %s", plain, ysym)
                    return info
            except Exception as exc:  # noqa: BLE001
                logger.debug("Yahoo fundamentals failed for %s (%s): %s", plain, ysym, exc)
        return {}


SOURCES: list[FundamentalsSource] = [
    # ── Ordered by data quality (highest first) ──────────────────────────────
    # Tier 1 — Primary filing data, most accurate for Indian markets
    ScreenerSource(),
    # Tier 2 — Structured clean JSON sourced from official filings
    FincruxSource(),
    # Tier 3 — Aggregated from official sources; reliable but indirect
    TickertapeSource(),
    # Tier 4 — Global aggregator; last resort (no ROCE, growth often wrong)
    YahooFundamentalsSource(),
    # ── Disabled sources ─────────────────────────────────────────────────────
    TrendlyneSource(),          # No free API
    OfficialExchangeSource(),   # Placeholder for future NSE/BSE filings
]


def _snapshot_from_row(row: StockFundamentals) -> FundamentalsSnapshot:
    return FundamentalsSnapshot(
        symbol=row.symbol,
        pe=row.pe,
        peg=row.peg,
        roe=row.roe,
        roce=row.roce,
        beta=row.beta,
        eps=row.eps,
        book_value=row.book_value,
        debt_to_equity=row.debt_to_equity,
        market_cap=row.market_cap,
        dividend_yield=row.dividend_yield,
        sales_growth=row.sales_growth,
        profit_growth=row.profit_growth,
        operating_margin=row.operating_margin,
        net_profit_margin=row.net_profit_margin,
        source=row.source or "cache",
        confidence_score=row.confidence_score or 0.0,
        validation_status=row.validation_status or "unknown",
        reconciliation=json.loads(row.reconciliation_json) if row.reconciliation_json else None,
        updated_at=row.updated_at,
    )


def _upsert(db: Session, snapshots: dict[str, FundamentalsSnapshot]) -> None:
    if not snapshots:
        return
    existing = {
        row.symbol: row
        for row in db.scalars(
            select(StockFundamentals).where(StockFundamentals.symbol.in_(snapshots.keys()))
        ).all()
    }
    now = datetime.now(timezone.utc)
    for symbol, snap in snapshots.items():
        row = existing.get(symbol)
        if row is None:
            row = StockFundamentals(symbol=symbol)
            db.add(row)
        elif all(getattr(snap, field) is None for field in FUNDAMENTAL_FIELDS):
            continue  # the download failed: what is saved stays
        for field in FUNDAMENTAL_FIELDS:
            setattr(row, field, getattr(snap, field))
        row.source = snap.source
        row.confidence_score = snap.confidence_score
        row.validation_status = snap.validation_status
        row.reconciliation_json = json.dumps(snap.reconciliation or {})
        row.updated_at = now
    db.commit()


def _upsert_source_values(db: Session, candidates: dict[str, list[FundamentalsSnapshot]]) -> None:
    now = datetime.now(timezone.utc)
    for symbol, snaps in candidates.items():
        for snap in snaps:
            for metric in FUNDAMENTAL_FIELDS:
                value = getattr(snap, metric)
                if value is None:
                    continue
                db.add(
                    FundamentalsSourceValue(
                        symbol=symbol,
                        metric=metric,
                        value=value,
                        source=snap.source,
                        confidence_score=snap.confidence_score,
                        validation_status=snap.validation_status,
                        payload_json=None,
                        as_of=now,
                        fetched_at=now,
                    )
                )
    db.commit()


def _reconcile(candidates: dict[str, list[FundamentalsSnapshot]]) -> dict[str, FundamentalsSnapshot]:
    # Build priority map from quality_tier so it stays in sync with SOURCES.
    source_priority: dict[str, int] = {
        s.name: s.quality_tier for s in SOURCES
    }
    out: dict[str, FundamentalsSnapshot] = {}
    for symbol, snaps in candidates.items():
        if not snaps:
            continue
        picked_sources: dict[str, str] = {}
        final = FundamentalsSnapshot(symbol=symbol, source="missing", reconciliation=picked_sources)
        for field in FUNDAMENTAL_FIELDS:
            options = [s for s in snaps if getattr(s, field) is not None]
            if not options:
                continue
            # Sort by quality_tier first, then confidence score (higher = better)
            options.sort(key=lambda s: (source_priority.get(s.source, 99), -(s.confidence_score or 0.0)))
            best = options[0]
            value = getattr(best, field)
            numeric = [getattr(s, field) for s in options if getattr(s, field) is not None]
            disagreed = False
            if len(numeric) >= 2 and value not in (None, 0):
                disagreed = (max(numeric) - min(numeric)) / abs(value) > 0.30
            setattr(final, field, value)
            picked_sources[field] = best.source + ("*" if disagreed else "")
        source_set = {s.rstrip("*") for s in picked_sources.values()}
        final.source = "+".join(sorted(source_set)) if source_set else "missing"
        final = _validate(final)
        if any(s.endswith("*") for s in picked_sources.values()):
            final.confidence_score = max(final.confidence_score - 0.15, 0.0)
            final.validation_status = "disagreement"
        out[symbol] = final
    return out


def _refresh_old_fundamentals(symbols: list[str]) -> None:
    with SessionLocal() as db:
        get_fundamentals(db, symbols, force_refresh=True)
        db.commit()


# Company data is "old" after a day and downloads one stock at a time: screens must not wait for that.
_fundamentals_refresh = BackgroundRefresh("fundamentals-refresh", _refresh_old_fundamentals, workers=2, batch=5)


def get_fundamentals(
    db: Session,
    symbols: Iterable[str],
    *,
    force_refresh: bool = False,
) -> dict[str, FundamentalsSnapshot]:
    cleaned = _clean_symbols(symbols)
    if not cleaned:
        return {}

    rows = {
        row.symbol: row
        for row in db.scalars(
            select(StockFundamentals).where(StockFundamentals.symbol.in_(cleaned))
        ).all()
    }
    result: dict[str, FundamentalsSnapshot] = {}
    stale: list[str] = []
    for symbol in cleaned:
        row = rows.get(symbol)
        if not force_refresh and row is not None and _fresh(row.updated_at):
            result[symbol] = _snapshot_from_row(row)
        else:
            stale.append(symbol)

    if not force_refresh:
        # Saved but old: answer with what is saved and update it behind. Only stocks with nothing saved wait.
        old = [s for s in stale if s in rows]
        result.update({s: _snapshot_from_row(rows[s]) for s in old})
        _fundamentals_refresh.add(old)
        stale = [s for s in stale if s not in rows]

    if stale:
        candidates: dict[str, list[FundamentalsSnapshot]] = {s: [] for s in stale}
        # Track which symbols are still missing ALL data (used for logging)
        no_data_at_all = set(stale)
        # Track which symbols still have gaps in critical fields (used for smart skip)
        still_gapped = set(stale)

        for source in sorted(SOURCES, key=lambda s: s.quality_tier):
            if not source.enabled:
                continue
            # In yahoo-only mode (scheduled 6h refresh), skip everything except Yahoo.
            # Screener/FinCrux/Tickertape are called only via explicit buttons or weekly cron.
            if _YAHOO_ONLY_MODE and source.quality_tier < 4:
                continue
            # Higher-tier (lower quality) sources only run for symbols that
            # top-tier sources couldn't fully cover.
            if source.quality_tier >= 3 and not still_gapped:
                break
            targets = sorted(still_gapped) if source.quality_tier >= 3 else sorted(stale)
            if not targets:
                break

            batch = source.fetch(targets)
            for symbol, snap in batch.items():
                if symbol not in candidates:
                    continue
                candidates[symbol].append(snap)
                if any(getattr(snap, f) is not None for f in FUNDAMENTAL_FIELDS):
                    no_data_at_all.discard(symbol)
                # A symbol is no longer "gapped" once all critical fields are covered
                # across the collected snapshots for it.
                covered = {
                    f for snap_ in candidates[symbol]
                    for f in _CRITICAL_FIELDS
                    if getattr(snap_, f) is not None
                }
                if covered >= set(_CRITICAL_FIELDS):
                    still_gapped.discard(symbol)

        # ── Historical Screener fallback ────────────────────────────────────
        # When a live Screener fetch fails (SSL/network error), inject the last
        # known Screener values from fundamentals_source_values.  This ensures
        # ROCE/ROE and other India-specific metrics are NOT lost just because the
        # current fetch failed — the historical snapshot remains the best available.
        historical_screener: dict[str, FundamentalsSnapshot] = {}
        screener_gapped = [
            sym for sym in stale
            if not any(
                snap.source == "screener"
                for snap in candidates.get(sym, [])
            )
        ]
        if screener_gapped:
            hist_rows = db.scalars(
                select(FundamentalsSourceValue)
                .where(
                    FundamentalsSourceValue.symbol.in_(screener_gapped),
                    FundamentalsSourceValue.source == "screener",
                )
                .order_by(FundamentalsSourceValue.fetched_at)
            ).all()
            # Oldest first, so the newest value of each metric wins.
            for row in hist_rows:
                if row.metric in _ONCE_MISREAD and row.value == 10.0:
                    continue  # saved by the old "10 Years" misread; not worth resurrecting
                if row.symbol not in historical_screener:
                    historical_screener[row.symbol] = FundamentalsSnapshot(
                        symbol=row.symbol, source="screener"
                    )
                if row.metric in FUNDAMENTAL_FIELDS and row.value is not None:
                    setattr(historical_screener[row.symbol], row.metric, float(row.value))
            for sym, snap in historical_screener.items():
                if sym in candidates:
                    candidates[sym].append(snap)
                    if any(getattr(snap, f) is not None for f in FUNDAMENTAL_FIELDS):
                        no_data_at_all.discard(sym)
            if historical_screener:
                logger.info(
                    "Fundamentals: injected historical Screener data for %d symbols "
                    "(live Screener unavailable)",
                    len(historical_screener),
                )

        fetched = _reconcile(candidates)
        _upsert_source_values(db, candidates)
        if no_data_at_all:
            logger.info("Fundamentals missing after all sources: %s", ",".join(sorted(no_data_at_all)))
        if still_gapped - no_data_at_all:
            logger.info(
                "Fundamentals partial (some critical fields still null): %s",
                ",".join(sorted(still_gapped - no_data_at_all)),
            )
        _upsert(db, fetched)
        result.update(fetched)

    return result


def get_fundamentals_read(
    db: Session,
    symbols: Iterable[str],
    *,
    force_refresh: bool = False,
) -> list[FundamentalsRead]:
    data = get_fundamentals(db, symbols, force_refresh=force_refresh)
    return [
        FundamentalsRead(
            symbol=s.symbol,
            pe=s.pe,
            peg=s.peg,
            roe=s.roe,
            roce=s.roce,
            beta=s.beta,
            eps=s.eps,
            book_value=s.book_value,
            debt_to_equity=s.debt_to_equity,
            market_cap=s.market_cap,
            dividend_yield=s.dividend_yield,
            sales_growth=s.sales_growth,
            profit_growth=s.profit_growth,
            operating_margin=s.operating_margin,
            net_profit_margin=s.net_profit_margin,
            source=s.source,
            confidence_score=s.confidence_score,
            validation_status=s.validation_status,
            updated_at=s.updated_at,
        )
        for s in data.values()
    ]


def seed_nse_universe_fundamentals(batch_size: int = 50) -> dict[str, int]:
    """Background job: populate stock_fundamentals for the full NSE universe.

    Design principles:
    - DB-first: symbols already in stock_fundamentals (even if stale) are skipped
    - Yahoo only: Screener never called here — reduces log noise and SSL errors
    - Batched: processes batch_size symbols per call; caller loops for full coverage
    - Rate-limited: caller adds sleep between batches (scheduler does this automatically)
    - Never called on button click: triggered by weekly cron or POST /universe/refresh
      which runs in background; UI reads existing DB data immediately

    The button in the UI shows current DB coverage (not live). Clicking it queues
    this job; the scanner immediately re-queries DB with whatever is already there.
    """
    import time as _time
    from .symbol_search_supplement import _load_nse_equity_master
    nse_symbols = [sym for sym, _ in _load_nse_equity_master()]
    if not nse_symbols:
        return {"attempted": 0, "updated": 0, "total_nse": 0}

    with SessionLocal() as db:
        existing_symbols = {r.symbol for r in db.scalars(select(StockFundamentals)).all()}

    # Only process symbols genuinely missing from DB — no stale re-fetch
    # (reduces unnecessary API calls; stale rows still serve for screening)
    missing = [sym for sym in nse_symbols if sym not in existing_symbols][:batch_size]

    if not missing:
        logger.info("NSE universe fundamentals: all %d symbols present in DB", len(nse_symbols))
        return {
            "attempted": 0,
            "updated": 0,
            "total_nse": len(nse_symbols),
            "in_db": len(existing_symbols),
            "remaining": 0,
        }

    logger.info(
        "NSE universe fundamentals: seeding %d/%d missing symbols from Yahoo",
        len(missing), len(nse_symbols) - len(existing_symbols),
    )

    # Yahoo-only for universe seed — Screener/FinCrux/Tickertape skipped
    global _YAHOO_ONLY_MODE
    _YAHOO_ONLY_MODE = True
    try:
        with SessionLocal() as db:
            data = get_fundamentals(db, missing, force_refresh=False)
    finally:
        _YAHOO_ONLY_MODE = False

    remaining = max(0, len(nse_symbols) - len(existing_symbols) - len(data))
    logger.info(
        "NSE universe fundamentals: seeded %d, remaining ~%d",
        len(data), remaining,
    )
    return {
        "attempted": len(missing),
        "updated": len(data),
        "total_nse": len(nse_symbols),
        "in_db": len(existing_symbols) + len(data),
        "remaining": remaining,
    }


def refresh_stale_fundamentals(limit: int = 200) -> dict[str, int]:
    """Smart event-driven fundamentals refresh — like Screener.in does it.

    Professional approach: do NOT refresh all stocks on a fixed schedule.
    Instead, use tiered TTLs based on what type of data changes and when:

    TIER 1 — Price-linked (PE, PB, market cap): updated daily via price_cache
              → fundamentals row is only the source of truth for non-price fields

    TIER 2 — Quarterly result fields (ROCE, ROE, margins, growth):
              → TTL = 90 days (one quarter); only refresh when:
                  a) Stock is in stock_results_calendar with needs_refresh=True
                     (published new results since last fetch)
                  b) OR stock has never been fetched
                  c) OR stock is more than 90 days old (forced catch-up)

    TIER 3 — Annual fields (book value, EPS): TTL = 365 days

    Uses Yahoo only in scheduled jobs — Screener/FinCrux only via explicit buttons.

    This matches how professional data platforms work:
    "Don't scan the whole database every day — track which stocks have new data"
    """
    from datetime import timedelta
    QUARTERLY_TTL_DAYS = 90   # ROCE/ROE/growth change quarterly
    DAILY_PRICE_TTL_DAYS = 1  # PE/PB change with prices — handled separately

    with SessionLocal() as db:
        from ..models import StockResultsCalendar
        holding_symbols = set(db.scalars(select(Holding.symbol)).all())
        watchlist_symbols = set(db.scalars(select(WatchlistItem.symbol)).all())
        all_tracked = sorted(holding_symbols | watchlist_symbols)
        if not all_tracked:
            return {"attempted": 0, "updated": 0}

        now = datetime.now(timezone.utc)
        quarterly_cutoff = now - timedelta(days=QUARTERLY_TTL_DAYS)

        existing = {
            row.symbol: row
            for row in db.scalars(
                select(StockFundamentals).where(StockFundamentals.symbol.in_(all_tracked))
            ).all()
        }

        # Results calendar: which stocks have published new results?
        dirty_from_results = {
            row.symbol
            for row in db.scalars(
                select(StockResultsCalendar).where(
                    StockResultsCalendar.symbol.in_(all_tracked),
                    StockResultsCalendar.needs_refresh == True,
                )
            ).all()
        }

        to_refresh = []
        for sym in all_tracked:
            row = existing.get(sym)
            if row is None:
                # Never fetched — always include
                to_refresh.append((sym, "never_fetched"))
            elif sym in dirty_from_results:
                # New results published since last fetch — event-driven
                to_refresh.append((sym, "new_results"))
            elif row.updated_at:
                updated = row.updated_at if row.updated_at.tzinfo else row.updated_at.replace(tzinfo=timezone.utc)
                if updated < quarterly_cutoff:
                    # >90 days old — forced catch-up
                    to_refresh.append((sym, "quarterly_ttl_expired"))
                # Else: data is current for this quarter — skip
            else:
                to_refresh.append((sym, "no_timestamp"))

        to_refresh = to_refresh[:max(1, min(limit, 500))]

        if not to_refresh:
            logger.info(
                "Smart fundamentals refresh: all %d stocks current (quarterly TTL). "
                "Next refresh triggered by quarterly results or 90-day expiry.",
                len(all_tracked),
            )
            return {"attempted": 0, "updated": 0, "reason": "all_current"}

        reasons = {}
        for sym, reason in to_refresh:
            reasons[reason] = reasons.get(reason, 0) + 1
        logger.info(
            "Smart fundamentals refresh: %d stocks need update — %s",
            len(to_refresh),
            ", ".join(f"{v}×{k}" for k, v in reasons.items()),
        )

        symbols_to_refresh = [sym for sym, _ in to_refresh]

        # Yahoo-only: Screener/FinCrux skipped in scheduled jobs
        global _YAHOO_ONLY_MODE
        _YAHOO_ONLY_MODE = True
        try:
            data = get_fundamentals(db, symbols_to_refresh, force_refresh=True)
        finally:
            _YAHOO_ONLY_MODE = False

        # Clear dirty flags for refreshed symbols
        refreshed = set(data.keys())
        if refreshed:
            dirty_refreshed = dirty_from_results & refreshed
            if dirty_refreshed:
                from sqlalchemy import update as sa_update
                db.execute(
                    sa_update(StockResultsCalendar)
                    .where(StockResultsCalendar.symbol.in_(dirty_refreshed))
                    .values(needs_refresh=False, last_checked_at=now)
                )
                db.commit()
                logger.info("Cleared dirty flags for %d stocks after refresh", len(dirty_refreshed))

        return {"attempted": len(symbols_to_refresh), "updated": len(data), "reasons": reasons}


# Critical fields whose absence means the Fundamental Score will be impaired.
_CRITICAL_FIELDS = ("roe", "roce", "operating_margin", "sales_growth", "profit_growth")


def refill_data_gaps(limit: int = 100) -> dict[str, int]:
    """Re-fetch fundamentals for stocks that have a DB row but are missing
    one or more critical fields (roe, roce, opm, sales_growth, profit_growth).

    This runs AFTER the normal stale refresh and specifically targets partially
    populated rows so every enabled source gets a second chance to fill gaps.
    Returns ``{"attempted": N, "filled": M}`` where M = stocks that gained at
    least one new non-null critical field.
    """
    with SessionLocal() as db:
        holding_symbols = set(db.scalars(select(Holding.symbol)).all())
        watchlist_symbols = set(db.scalars(select(WatchlistItem.symbol)).all())
        all_symbols = sorted(holding_symbols | watchlist_symbols)
        if not all_symbols:
            return {"attempted": 0, "filled": 0}

        rows = {
            row.symbol: row
            for row in db.scalars(
                select(StockFundamentals).where(StockFundamentals.symbol.in_(all_symbols))
            ).all()
        }

        # Find stocks with at least one missing critical field
        gap_symbols = [
            sym for sym in all_symbols
            if sym not in rows
            or any(getattr(rows[sym], f) is None for f in _CRITICAL_FIELDS)
        ][: max(1, min(limit, 300))]

        if not gap_symbols:
            logger.info("refill_data_gaps: no gaps found across %d stocks", len(all_symbols))
            return {"attempted": 0, "filled": 0}

        logger.info(
            "refill_data_gaps: %d/%d stocks have missing critical fields — re-fetching",
            len(gap_symbols), len(all_symbols),
        )

        before_null: dict[str, int] = {
            sym: sum(
                1 for f in _CRITICAL_FIELDS
                if sym not in rows or getattr(rows[sym], f) is None
            )
            for sym in gap_symbols
        }

        # Yahoo-only for gap fill — Screener/FinCrux used only via explicit buttons
        global _YAHOO_ONLY_MODE
        _YAHOO_ONLY_MODE = True
        try:
            get_fundamentals(db, gap_symbols, force_refresh=True)
        finally:
            _YAHOO_ONLY_MODE = False

        # Reload and compare
        after_rows = {
            row.symbol: row
            for row in db.scalars(
                select(StockFundamentals).where(StockFundamentals.symbol.in_(gap_symbols))
            ).all()
        }
        filled = sum(
            1 for sym in gap_symbols
            if sym in after_rows
            and sum(1 for f in _CRITICAL_FIELDS if getattr(after_rows[sym], f) is None)
            < before_null[sym]
        )
        still_missing = [
            sym for sym in gap_symbols
            if sym not in after_rows
            or all(getattr(after_rows[sym], f) is None for f in _CRITICAL_FIELDS)
        ]
        if still_missing:
            logger.info(
                "refill_data_gaps: no data found anywhere for: %s",
                ", ".join(sorted(still_missing)),
            )
        logger.info("refill_data_gaps: attempted=%d filled=%d", len(gap_symbols), filled)
        return {"attempted": len(gap_symbols), "filled": filled}
