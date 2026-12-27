"""Re-test the filing signals on the saved data. Downloads nothing and changes nothing.

    backend/.venv/bin/python -I training_data/scripts/run_tests.py [--months 6]

Uses the app's own rule functions, so a changed rule is tested as the app would apply it.
"Beat" = the stock did better than the typical (median) saved stock over the same days.
"""

import argparse
import csv
import gzip
import json
import random
import statistics as st
import sys
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "training_data" / "data"
sys.path.insert(0, str(ROOT / "backend"))

from app.services.corporate_filings import clean_headline, is_routine  # noqa: E402
from app.services.filing_outcome import delivery_multiple, reaction_cutoff  # noqa: E402
from app.services.filing_verdict import is_falling, is_rising, largest_amount_crore, system_verdict  # noqa: E402


def read(name):
    with gzip.open(DATA / name, "rt", encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


def jsonl(name):
    opener = gzip.open if name.endswith(".gz") else open
    with opener(DATA / name, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


price = defaultdict(dict)
for r in read("prices.csv.gz"):
    price[r["symbol"]][date.fromisoformat(r["date"])] = float(r["close"])
delivered = defaultdict(dict)
for r in read("delivery.csv.gz"):
    delivered[r["symbol"]][date.fromisoformat(r["date"])] = float(r["delivered"])
seen_days = Counter(d for m in price.values() for d in m)
sessions = sorted(d for d, n in seen_days.items() if n >= 100)
_typical = {}


def beat(symbol, a, b):
    """The stock's % move from session a to b, minus the typical stock's. None if unknown."""
    if a < 0 or b >= len(sessions):
        return None

    def move(s):
        p, q = price[s].get(sessions[a]), price[s].get(sessions[b])
        pct = (q / p - 1) * 100 if p and q else None
        return pct if pct is not None and -45 < pct < 100 else None

    mine = move(symbol)
    if mine is None:
        return None
    if (a, b) not in _typical:
        _typical[a, b] = st.median(v for s in price if (v := move(s)) is not None)
    return mine - _typical[a, b]


def events(since):
    """One event per stock, reaction day and rule verdict, as the app would read the filing."""
    found = {}
    for r in read("filings.csv.gz"):
        at = datetime.fromisoformat(r["filed_at"])
        if at.date() < since or r["symbol"] not in price:
            continue
        category = " ".join(r["category"].split())
        headline = clean_headline(category, r["text"])
        if is_routine(category, headline):
            continue
        i = bisect_left(sessions, reaction_cutoff(at))
        if not 0 < i < len(sessions):
            continue
        verdict = system_verdict(category, headline)
        order = "Bagging" in category or "Awarding" in category
        found[r["symbol"], i, verdict, order] = dict(s=r["symbol"], i=i, v=verdict, order=order)
    return list(found.values())


def share(values):
    values = [v for v in values if v is not None]
    return f"{100 * sum(v > 0 for v in values) / len(values):3.0f}% ({len(values)})" if len(values) >= 15 else "   -"


def delivery_test(found):
    print("\n1) DELIVERY: share of filings where the stock beat the typical one")
    print(f"{'':34}{'day 1':>12}{'whole week':>14}{'days 2-5 after a day-1 rise':>30}")
    for e in found:
        e["x"] = delivery_multiple(delivered[e["s"]], sessions[e["i"]])
    for name, group in (("GOOD news (rules)", [e for e in found if e["v"] == "good"]),
                        ("order wins", [e for e in found if e["order"]]),
                        ("BAD news (rules)", [e for e in found if e["v"] == "bad"])):
        print(name)
        for label, low, high in (("delivery quiet (under 0.8x)", 0, 0.8), ("delivery normal (0.8-2x)", 0.8, 2),
                                 ("delivery heavy (2x+)", 2, 1e18)):
            part = [e for e in group if e["x"] is not None and low <= e["x"] < high]
            day1 = [beat(e["s"], e["i"] - 1, e["i"]) for e in part]
            week = [beat(e["s"], e["i"] - 1, e["i"] + 4) for e in part]
            later = [beat(e["s"], e["i"], e["i"] + 4) for e, d in zip(part, day1) if d is not None and d > 0]
            print(f"  {label:32}{share(day1):>12}{share(week):>14}{share(later):>30}")


def trend_of(symbol, i):
    closes = [price[symbol][d] for d in sessions[max(0, i - 260):i] if d in price[symbol]]
    return "falling" if is_falling(closes) else "uptrend" if is_rising(closes) else (
        "neither" if len(closes) >= 200 else None)


def trend_test(found):
    print("\n2) TREND before the news: share that beat the typical stock over the next 20 sessions")
    random.seed(5)
    names = sorted(price)
    first = min(e["i"] for e in found)
    ordinary = [dict(s=random.choice(names), i=random.randrange(first, len(sessions) - 20)) for _ in range(8000)]
    groups = (("no news (random days)", ordinary), ("good news", [e for e in found if e["v"] == "good"]),
              ("bad news", [e for e in found if e["v"] == "bad"]))
    print(f"{'':26}{'uptrend':>14}{'neither':>14}{'falling':>14}")
    for name, group in groups:
        cells = defaultdict(list)
        for e in group:
            t = trend_of(e["s"], e["i"])
            if t:
                cells[t].append(beat(e["s"], e["i"], e["i"] + 20))
        print(f"  {name:24}" + "".join(f"{share(cells[t]):>14}" for t in ("uptrend", "neither", "falling")))


def size_test():
    print("\n3) SIZE: order wins, share that beat the typical stock on the day (saved documents)")
    rows = [r for r in jsonl("order_penalty_documents.jsonl.gz") if "Bagging" in r["cat"] or "Awarding" in r["cat"]]
    cells = defaultdict(list)
    for r in rows:
        amount = largest_amount_crore(r["text"])
        if amount and r.get("mcap"):
            key = "1% of market value or more" if 100 * amount / r["mcap"] >= 1 else "under 1% of market value"
            cells[key].append(float(r["on"]) if r["on"] not in (None, "None") else None)
    for key, values in sorted(cells.items()):
        print(f"  {key:32}{share(values):>12}")


def agreement_test():
    print("\n4) AI AND RULES (saved AI readings, app prompt): share where the price moved the dot's way that day")
    rows = jsonl("ai_readings_app_prompt.jsonl")
    for colour, sign in (("good", 1), ("bad", -1)):
        agree = []
        for r in rows:
            amount = float(r["amount"]) if r.get("amount") not in (None, "None", "") else None
            # market value is not in this file, so the size cut-off is shown in test 3, not here
            if r["ai"] == colour and r["rule"] == colour and r.get("on") not in (None, "None"):
                agree.append(sign * float(r["on"]))
        alone = [sign * float(r["on"]) for r in rows if r["ai"] == colour and r.get("on") not in (None, "None")]
        print(f"  {colour:5}: AI alone {share(alone):>12}   AI and rules agree {share(agree):>12}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", type=int, default=6, help="how far back to test (the data holds 12)")
    months = ap.parse_args().months
    since = sessions[-1] - timedelta(days=int(months * 30.5))
    found = events(since)
    print(f"Saved data: {len(price)} stocks, prices {sessions[0]} to {sessions[-1]}. "
          f"Testing {len(found)} filing events since {since}.")
    delivery_test(found)
    trend_test(found)
    size_test()
    agreement_test()


if __name__ == "__main__":
    main()
