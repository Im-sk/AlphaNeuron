#!/bin/bash
# AlphaNeuron — import Zerodha Console tradebook(s) and rebuild holdings/NAV history.
#
#   1. Download Console → Reports → Tradebook (Equity, CSV) — any range, overlaps are fine.
#   2. Put the CSV(s) in backend/data/tradebooks/
#   3. ./tools/import_tradebook.sh            → dry run: shows old vs new NAV, writes nothing
#      ./tools/import_tradebook.sh --apply    → DB backup (keeps the latest 2), import + rebuild, restart backend
#
# Safety: refuses to write if the trades don't reconcile with your live Kite holdings
# (any stock would go negative on some day).
set -euo pipefail
PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND="$PROJECT/backend"
PY="$BACKEND/.venv/bin/python"
MODE="--dry-run"
[ "${1:-}" = "--apply" ] && MODE="--apply"

cd "$BACKEND"
if [ "$MODE" = "--apply" ]; then
  PYTHONPATH=. "$PY" scripts/rebuild_history_from_tradebook.py data/tradebooks --dry-run > /tmp/alpha_tradebook_check.log 2>&1 || {
    echo "Validation failed — nothing written. Details:"; grep -vE "INFO|yfinance" /tmp/alpha_tradebook_check.log | tail -20; exit 1; }
  mkdir -p data/backups
  dest="data/backups/portfolio_$(date +%Y%m%d_%H%M%S)_before_tradebook_update.db"
  "$PY" -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close()" data/portfolio.db "$dest"
  echo "DB backed up to backend/$dest"
  ls -1t data/backups/*.db | tail -n +2 | while read -r old; do rm -f "$old" "$old-shm" "$old-wal"; echo "removed old backup $old"; done
fi
PYTHONPATH=. "$PY" scripts/rebuild_history_from_tradebook.py data/tradebooks "$MODE" 2>&1 | grep -vE "INFO|yfinance|Failed download|possibly delisted|^\s*$"
if [ "$MODE" = "--apply" ]; then
  python3 "$PROJECT/start.py" restart || echo "The app is not running - the new data shows when you start it (python3 start.py)."
fi
