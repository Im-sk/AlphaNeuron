"""CLI for the tradebook history rebuild — logic lives in app/services/tradebook_rebuild.py.

The app does the same thing on upload (Home → Lifetime (FIFO) → Upload CSV), so this is
only needed for headless use.

Usage (from backend/, normally via ./tools/import_tradebook.sh):
  .venv/bin/python scripts/rebuild_history_from_tradebook.py [PATH] --dry-run|--apply
PATH = one Console CSV or a folder of them (default: data/tradebooks/).
Options: --from <date> (default: earliest trade) --through <last NAV date> --db
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.services.tradebook_rebuild import RebuildError, read_csv_files, rebuild_history


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default="data/tradebooks")
    ap.add_argument("--from", dest="start", default=None)
    ap.add_argument("--through", default=None)
    ap.add_argument("--db", default="data/portfolio.db")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    files = read_csv_files(a.path)
    if not files:
        print("No tradebook CSV found at", a.path)
        return 1
    print("files:", [f for f, _ in files])
    db: Session = sessionmaker(bind=create_engine(f"sqlite:///{a.db}"), autoflush=False)()
    d = lambda s: datetime.strptime(s[:10], "%Y-%m-%d").date() if s else None  # noqa: E731
    try:
        res = rebuild_history(db, files, apply=a.apply, start=d(a.start), through=d(a.through), say=print)
    except RebuildError as e:
        print("ABORTED —", e)
        return 3
    print(f"\n{'date':10} {'old NAV':>9} {'new NAV':>9} | {'old value':>10} {'new value':>10} | {'old inv':>9} {'new inv':>9} | basket")
    for m in res["month_ends"]:
        print(f"{m['date']} {m['old_nav'] or 0:9.2f} {m['new_nav']:9.2f} | {m['old_value'] or 0:10.0f} "
              f"{m['new_value']:10.0f} | {m['old_invested'] or 0:9.0f} {m['new_invested']:9.0f} | {m['stocks']} stocks")
    if not a.apply:
        print("\nDRY RUN — nothing written.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
