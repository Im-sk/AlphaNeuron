"""How training_data/data was made (26 Dec 2026). Kept as a record; it is not needed to re-run tests.

    backend/.venv/bin/python -I training_data/scripts/save_data.py <filings dir> <delivery dir>

<filings dir> holds filings.json (NSE corporate announcements) and the AI readings; <delivery dir>
holds delivery.json (NSE MTO files). Prices are copied from the app's database (read only).
"""

import csv
import gzip
import io
import json
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "training_data" / "data"


def table(name, header, rows):
    with gzip.open(OUT / name, "wb") as raw, io.TextIOWrapper(raw, encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        n = 0
        for row in rows:
            w.writerow(row)
            n += 1
    print(f"{name}: {n} rows")


def main(filings_dir: Path, delivery_dir: Path) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    filings = []
    for f in json.loads((filings_dir / "filings.json").read_text()):
        at = datetime.strptime(f["an_dt"], "%d-%b-%Y %H:%M:%S")
        filings.append((f["symbol"], at.isoformat(" "), f.get("desc"), f.get("attchmntText"),
                        f.get("sm_name"), f.get("attchmntFile"), f.get("seq_id")))
    filings.sort(key=lambda r: (r[1], r[0]))  # everything downloaded, nothing trimmed
    table("filings.csv.gz", ["symbol", "filed_at", "category", "text", "company", "url", "seq_id"], filings)
    symbols = {r[0] for r in filings}

    delivery = json.loads((delivery_dir / "delivery.json").read_text())
    table("delivery.csv.gz", ["symbol", "date", "traded", "delivered"],
          ((s, day, q[0], q[1]) for day in sorted(delivery) for s, q in sorted((delivery[day] or {}).items())))

    con = sqlite3.connect(f"file:{ROOT}/backend/data/portfolio.db?mode=ro", uri=True)
    prices = {}
    for s, day, close in con.execute(
            "select symbol, trade_date, close from ohlcv_daily where close>0 "
            "and symbol not like '^%' order by trade_date, fetched_at"):
        s = s.removesuffix(".NS")
        if s in symbols:
            prices[s, day] = close
    table("prices.csv.gz", ["symbol", "date", "close"], ((s, d, c) for (s, d), c in sorted(prices.items())))

    shutil.copyfile(filings_dir / "tone.jsonl", OUT / "ai_readings_first_prompt.jsonl")
    shutil.copyfile(filings_dir / "ai2.jsonl", OUT / "ai_readings_app_prompt.jsonl")
    with open(filings_dir / "docs.jsonl", "rb") as src, gzip.open(OUT / "order_penalty_documents.jsonl.gz", "wb") as dst:
        shutil.copyfileobj(src, dst)

    # Worked-out files of the earlier tests (can be re-made from the above, kept so nothing is lost).
    (OUT / "derived").mkdir(exist_ok=True)
    for folder, name, saved_as in ((filings_dir, "rules.json", "filing_moves_by_rules.json"),
                                   (filings_dir, "events.json", "filing_events_1.json"),
                                   (filings_dir, "events2.json", "filing_events_2.json"),
                                   (filings_dir, "own.json", "filing_moves_with_app_readings.json"),
                                   (delivery_dir, "events.json", "delivery_events.json")):
        with open(folder / name, "rb") as src, gzip.open(OUT / "derived" / f"{saved_as}.gz", "wb") as dst:
            shutil.copyfileobj(src, dst)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
