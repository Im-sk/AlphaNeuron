#!/bin/bash
# AlphaNeuron — database STRUCTURE tracking (so code can be rolled back together with its table layout).
#
#   ./tools/database_layout.sh snapshot        write backend/data/schema.sql from the live DB (tracked in git, ~100 KB)
#   ./tools/database_layout.sh diff [commit]   compare that commit's schema.sql (default HEAD) with the live DB:
#                                    columns/tables only in the LIVE DB  = added after that commit
#                                    columns/tables only in the COMMIT   = removed since (need restoring)
#   ./tools/database_layout.sh guide           how to go back (code + data)
#
# The data itself is NOT in git (1.1 GB); it lives in backend/data/backups/ (weekly + pre-change copy).
set -u
PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
DB="$PROJECT/backend/data/portfolio.db"
OUT="$PROJECT/backend/data/schema.sql"

# One stable line per column:  table.column  TYPE  NOTNULL  DEFAULT   (read from a schema file or the live DB)
cols_from_sql() { local m; m="$(mktemp)"; rm -f "$m"; sqlite3 "$m" < "$1" 2>/dev/null
  sqlite3 "$m" "SELECT m.name||'.'||p.name||'  '||p.type||'  notnull='||p.\"notnull\"||'  default='||ifnull(p.dflt_value,'') FROM sqlite_master m JOIN pragma_table_info(m.name) p WHERE m.type='table' AND m.name NOT LIKE 'sqlite_%' ORDER BY m.name,p.cid"; rm -f "$m"; }
cols_from_db() { sqlite3 "file:$DB?mode=ro" "SELECT m.name||'.'||p.name||'  '||p.type||'  notnull='||p.\"notnull\"||'  default='||ifnull(p.dflt_value,'') FROM sqlite_master m JOIN pragma_table_info(m.name) p WHERE m.type='table' AND m.name NOT LIKE 'sqlite_%' ORDER BY m.name,p.cid"; }

case "${1:-}" in
  snapshot)
    [ -f "$DB" ] || { echo "no DB at $DB" >&2; exit 1; }
    tmp="$(mktemp)"
    # deterministic: tables+indexes sorted by name, no sqlite internals
    sqlite3 "file:$DB?mode=ro" "SELECT sql||';' FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY type DESC, name" > "$tmp" \
      && { cmp -s "$tmp" "$OUT" && echo "schema unchanged" || { mv "$tmp" "$OUT"; echo "schema snapshot written: $OUT"; }; }
    rm -f "$tmp" ;;
  diff)
    ref="${2:-HEAD}"
    old="$(mktemp)"; git -C "$PROJECT" show "$ref:backend/data/schema.sql" > "$old" 2>/dev/null \
      || { echo "commit $ref has no backend/data/schema.sql (it predates schema tracking)" >&2; rm -f "$old"; exit 1; }
    d="$(diff <(cols_from_sql "$old") <(cols_from_db))"; rm -f "$old"
    if [ -z "$d" ]; then echo "Live DB structure == structure at $ref"; else
      echo "Structure differences  ( '<' only at $ref   '>' only in LIVE DB ):"; echo "$d"
      echo; echo "Reading: '>' lines are columns/tables ADDED since $ref (old code ignores them if nullable or defaulted)."
      echo "         '<' lines were REMOVED since $ref (old code needs them: restore from a pre-change backup)."; fi ;;
  guide|*)
    cat <<'EOF'
GOING BACK (code + data)
1. Code     git log --oneline                         (3 restore points kept)
            git diff <commit> --stat                  see what changed
            git checkout <commit> -- backend frontend wiki     restore code files from that point
2. Structure ./tools/database_layout.sh diff <commit>           did the table layout change since then?
              only '>' lines (added columns) -> old code usually runs fine on the current DB
              any '<' lines or NOT NULL additions -> restore data from a pre-change copy (step 3)
3. Data     stop the app (python3 start.py stop), then copy a backup over the live DB:
              backend/data/backups/portfolio_*.db        automatic copy taken by the app just before it changes a table/column
              backend/data/backups/weekly/portfolio_weekly_*.db      daily copy (newest data)
            cp <backup> backend/data/portfolio.db ; rm -f backend/data/portfolio.db-wal backend/data/portfolio.db-shm
4. Start    python3 start.py
EOF
    [ "${1:-}" = guide ] || exit 64 ;;
esac
