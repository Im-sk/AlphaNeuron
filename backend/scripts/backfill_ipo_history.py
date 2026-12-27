"""One-time (resumable) backfill of IPO/SME daily candles from the NSE bhavcopy.

  cd backend && PYTHONPATH=. .venv/bin/python scripts/backfill_ipo_history.py          # dry run: counts only, writes nothing
  cd backend && PYTHONPATH=. .venv/bin/python scripts/backfill_ipo_history.py --apply  # writes (additive, ON CONFLICT DO NOTHING)

Downloads one NSE file per trading day since the earliest listing (~500 files, about 10 minutes). Safe to re-run:
it continues from each symbol's last stored candle. See app/services/ipo_history_backfill.py.
"""
import json
import sys

from app.db import SessionLocal
from app.services.ipo_history_backfill import backfill_ipo_history

if __name__ == "__main__":
    apply = "--apply" in sys.argv
    with SessionLocal() as db:
        out = backfill_ipo_history(db, dry_run=not apply, progress=lambda m: print(m, flush=True))
    print(json.dumps(out, indent=1, default=str))
