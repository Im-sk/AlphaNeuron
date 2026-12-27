"""The app's own good/bad reading of a company filing, by fixed rules (no AI).

Used beside the AI's reading: a filing only gets a coloured dot when both agree
(corporate_filings.dot_for). Rules look at NSE's category, the headline and the document text.
They say nothing when unsure; "good"/"bad" describes the news, not where the price will go.
"""

from __future__ import annotations

import re
from typing import Optional

GOOD = "good"
BAD = "bad"

_BAD_CATEGORIES = (
    "resignation of statutory auditor", "fraud", "default", "strikes", "disruption of operations",
    "suspension of trading", "rescission", "insolvency",
)
_PENALTY_CATEGORIES = ("action(s) taken", "action(s) initiated", "orders passed")
_GOOD_CATEGORIES = (
    "buyback", "buy back", "buy-back", "bonus", "stock split", "sub-division", "dividend",
    "capacity addition", "commencement of commercial", "preferential issue",
    "qualified institutional placement",
)
# A penalty or insolvency filing that went the company's way.
_FAVOURABLE = re.compile(
    r"set aside|quashed|in favou?r of the company|(?:demand|penalty|proceedings)\W+(?:\w+\W+){0,6}?dropped"
    r"|dropped\W+(?:\w+\W+){0,4}?(?:demand|penalty|proceedings)|nil demand|allowed the appeal", re.I)
_LOST_ORDER = re.compile(r"cancel|terminat|rescind|foreclos", re.I)
# "has been upgraded", not the "may be upgraded or downgraded" of a rating letter's small print.
_RATING_MOVE = r"(?:rating|ratings|outlook)\b[^.]{0,80}?\b(?:has been|have been|is|are|stands?)?\s*%s\b|\b%s\b[^.]{0,40}?\b(?:the|its)\b[^.]{0,40}?rating"


def _rating_moved(word: str, text: str) -> bool:
    return bool(re.search(_RATING_MOVE % (word, word), text, re.I))


def system_verdict(category: str, headline: str, text: str = "") -> Optional[str]:
    """"good", "bad" or None (no rule fits)."""
    cat, head = (category or "").lower(), (headline or "").lower()
    body = " ".join((text or "").split())[:6000]
    both = f"{head} {body}"

    if any(w in cat for w in _PENALTY_CATEGORIES) or any(w in cat for w in _BAD_CATEGORIES):
        return None if _FAVOURABLE.search(both) else BAD
    if "auditor" in cat and re.search(r"resign", both):
        return BAD
    if "credit rating" in cat:
        down, up = _rating_moved("downgraded", both), _rating_moved("upgraded", both)
        if "downgrad" in head or (down and not up):
            return BAD
        if "upgrad" in head or (up and not down):
            return GOOD
        return None
    if "bagging" in cat or "awarding of order" in cat:
        return BAD if _LOST_ORDER.search(head) else GOOD
    if any(w in cat for w in _GOOD_CATEGORIES):
        return GOOD
    return None


# ── the dot: AI and rules agree, and past prices back that kind of news ──
# Backtest 2026-12-26 (2.5 years of filings): small order wins and most tax orders did not move the
# price, and dividends/bonus/capacity were close to a coin flip, so they stay without a colour.
MIN_ORDER_PCT = 1.0    # order value, % of market value
MIN_PENALTY_PCT = 2.0  # tax/penalty demand, % of market value (too rare to test)
_PROVEN_GOOD = ("buyback", "buy back", "buy-back", "preferential issue", "qualified institutional placement")


def dot(category: str, ai: Optional[str], rule: Optional[str], amount_crore: Optional[float] = None,
        market_cap_crore: Optional[float] = None) -> Optional[str]:
    """"good" / "bad" only when the AI and the rules agree and it is a kind of news worth a colour."""
    if ai not in (GOOD, BAD) or ai != rule:
        return None
    cat = (category or "").lower()
    share = 100 * amount_crore / market_cap_crore if amount_crore and market_cap_crore else None
    if any(w in cat for w in _PENALTY_CATEGORIES):
        return BAD if ai == BAD and share is not None and share >= MIN_PENALTY_PCT else None
    if ai == BAD:
        return BAD
    if "bagging" in cat or "awarding of order" in cat:
        return GOOD if share is not None and share >= MIN_ORDER_PCT else None
    return GOOD if any(w in cat for w in _PROVEN_GOOD) else None


# ── falling stock: good news on it did worse than no news at all ──
# Backtest 2026-12-26 with the app's own candles: with good news, a falling stock beat the typical one
# only ~40% of the time over the next 20 days (48-51% on days without news); same in 2024-25 and 2026.
def is_falling(closes: list[float]) -> Optional[bool]:
    """Last close below the 50-day average, which is below the 200-day one. None if under 200 closes."""
    if len(closes) < 200:
        return None
    m50, m200 = sum(closes[-50:]) / 50, sum(closes[-200:]) / 200
    return closes[-1] < m50 < m200


def is_rising(closes: list[float]) -> Optional[bool]:
    """Last close above the 50-day average, which is above the 200-day one. None if under 200 closes."""
    if len(closes) < 200:
        return None
    m50, m200 = sum(closes[-50:]) / 50, sum(closes[-200:]) / 200
    return closes[-1] > m50 > m200


# ── size: the filing's largest rupee amount against the company's market value ──
USD_TO_INR = 85.0  # rough; only used to rank size
_UNIT_CRORE = {"crore": 1.0, "cr": 1.0, "lakh": 0.01, "lac": 0.01, "million": 0.1, "mn": 0.1,
               "billion": 100.0, "bn": 100.0}
_AMOUNT = re.compile(
    r"(?P<cur>₹|`|\brs\b\.?|\binr\b|\brupees\b|\busd\b|us\$|\$)?\s*"
    r"(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?:/-)?\s*"
    r"(?P<unit>crores?\b|cr\b\.?|lakhs?\b|lacs?\b|millions?\b|mn\b|billions?\b|bn\b)?", re.I)


def largest_amount_crore(text: str) -> Optional[float]:
    """The biggest money amount written in the text, in rupees crore. None if there is none."""
    best: Optional[float] = None
    for m in _AMOUNT.finditer(" ".join((text or "").split())):
        currency = (m.group("cur") or "").lower().rstrip(".")
        unit = (m.group("unit") or "").lower().rstrip(".").rstrip("s")
        if not currency and unit not in ("crore", "cr", "lakh", "lac"):
            continue  # a plain number, or "million units" with no currency
        try:
            value = float(m.group("num").replace(",", ""))
        except ValueError:
            continue
        dollars = currency in ("usd", "us$", "$")
        if unit:
            crore = value * _UNIT_CRORE[unit] * (USD_TO_INR if dollars else 1.0)
        elif dollars:
            crore = value * USD_TO_INR / 1e7
        else:
            crore = value / 1e7  # written out in rupees
        if best is None or crore > best:
            best = crore
    return best
