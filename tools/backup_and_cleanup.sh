#!/bin/bash
# AlphaNeuron — keep storage small.
#   * Live DB:   backend/data/portfolio.db
#   * Data copy: exactly ONE copy in backend/data/backups/weekly/ ("weekly" is only the old folder name).
#                The app refreshes it every evening (--db-copy); start/restart refresh it if older than 24 h.
#   * Git:       refs/backups/* limited to the newest 3, then reflog expire + gc
# Safe to run any time (start.py runs it on startup). Uses sqlite .backup, so it is
# consistent even while the backend is running.
set -u

PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
DB="$PROJECT/backend/data/portfolio.db"
WEEKLY_DIR="$PROJECT/backend/data/backups/weekly"
KEEP_REFS=3
COPY_MAX_AGE_MIN=1440
DB_COPY_ONLY=0
NO_GIT=0
[ "${1:-}" = "--db-copy" ] && DB_COPY_ONLY=1   # just refresh the data copy, touch nothing else
[ "${1:-}" = "--no-git" ] && NO_GIT=1          # app start: copies only, leave git history alone

mkdir -p "$WEEKLY_DIR"

# --- the one data copy --------------------------------------------------------
backup_db() {
  find "$WEEKLY_DIR" -name '*.db.tmp*' -mmin +1440 -delete 2>/dev/null   # leftovers of an interrupted copy
  local new tmp old
  new="$WEEKLY_DIR/portfolio_weekly_$(date +%Y%m%d).db"
  tmp="$new.tmp.$$"
  if sqlite3 "$DB" ".timeout 30000" ".backup '$tmp'" && [ "$(sqlite3 "$tmp" 'PRAGMA integrity_check;')" = "ok" ]; then
    rm -f "$new-shm" "$new-wal"   # sidecars of an earlier same-day copy must not be applied to the new one
    mv -f "$tmp" "$new"
    rm -f "$tmp-shm" "$tmp-wal"   # macOS sqlite leaves these behind after the check
    echo "data copy written: $new"
    # keep only the newest copy
    ls -1t "$WEEKLY_DIR"/portfolio_weekly_*.db | tail -n +2 | while read -r old; do
      rm -f "$old" "$old-shm" "$old-wal"; echo "removed old data copy $old"
    done
    return 0
  fi
  rm -f "$tmp" "$tmp-shm" "$tmp-wal"; echo "data copy FAILED — old one kept" >&2
  return 1
}

if [ "$DB_COPY_ONLY" = 1 ]; then
  [ -f "$DB" ] || { echo "no database at $DB" >&2; exit 1; }
  backup_db; exit $?
fi

# --- keep the tracked schema snapshot fresh (small text file committed with the code)
"$PROJECT/tools/database_layout.sh" snapshot >/dev/null 2>&1 || true

latest="$(ls -1t "$WEEKLY_DIR"/portfolio_weekly_*.db 2>/dev/null | head -n1 || true)"
if [ -f "$DB" ] && { [ -z "$latest" ] || [ -n "$(find "$latest" -mmin +$COPY_MAX_AGE_MIN 2>/dev/null)" ]; }; then
  backup_db
fi

# --- pre-change DB copies ----------------------------------------------------------
# Three kinds sit at backups/ top level; keep the single newest of EACH so one kind can never delete another:
#   portfolio_YYYYMMDD_HHMMSS.db                    taken by the app right before a table/column change (backend/app/db.py)
#   portfolio_manual_*.db                           python3 start.py restart --backup
#   portfolio_*_before_tradebook_update.db          tools/import_tradebook.sh
# (the daily data copy lives in weekly/ and is separate)
BK="$PROJECT/backend/data/backups"
keep_newest() {  # $1 = glob, $2 = grep -v pattern ("" = none)
  ls -1t $1 2>/dev/null | { if [ -n "$2" ]; then grep -v "$2" || true; else cat; fi; } | tail -n +2 | while read -r old; do
    rm -f "$old" "$old-shm" "$old-wal"; echo "removed old pre-change backup $old"
  done
}
keep_newest "$BK/portfolio_[0-9]*.db" "_before_tradebook_update.db"
keep_newest "$BK/portfolio_manual_*.db" ""
keep_newest "$BK/portfolio_*_before_tradebook_update.db" ""

[ "$NO_GIT" = 1 ] && exit 0

# --- git restore points -------------------------------------------------------
cd "$PROJECT" || exit 0
if git rev-parse --git-dir >/dev/null 2>&1; then
  refs="$(git for-each-ref --sort=-committerdate --format='%(refname)' refs/backups/ | tail -n +$((KEEP_REFS + 1)))"
  if [ -n "$refs" ]; then
    echo "$refs" | while read -r r; do git update-ref -d "$r"; echo "dropped $r"; done
    git reflog expire --expire=now --all && git gc --prune=now -q
  fi
fi

# --- keep at most 3 commits on main: squash older history into one base ---------
# Keeps the 2 newest commits as-is; everything older becomes a single base commit
# (same tree as the commit it replaces, so no file content changes). Uses
# commit-tree + update-ref only — never touches the working tree or the dirty DB.
# Commits stay signed when commit.gpgsign is on; if signing fails nothing is rewritten.
MAX_COMMITS=3
if git rev-parse --git-dir >/dev/null 2>&1 && [ "$(git symbolic-ref --short HEAD 2>/dev/null)" = "main" ]; then
  n="$(git rev-list --count HEAD)"
  if [ "$n" -gt "$MAX_COMMITS" ] && [ ! -e "$(git rev-parse --git-dir)/index.lock" ]; then
    revs=($(git rev-list --reverse HEAD))
    keep=$((MAX_COMMITS - 1))
    base_src="${revs[$((n - keep - 1))]}"
    # commit-tree ignores commit.gpgsign, so ask for a signature explicitly or the rewrite would drop it.
    SIGN=""
    [ "$(git config --bool commit.gpgsign 2>/dev/null)" = "true" ] && SIGN="-S"
    parent="$(GIT_AUTHOR_NAME="$(git log -1 --format=%an "$base_src")" GIT_AUTHOR_EMAIL="$(git log -1 --format=%ae "$base_src")" \
      GIT_AUTHOR_DATE="$(git log -1 --format=%aI "$base_src")" \
      git commit-tree $SIGN "$base_src^{tree}" -m "base: squashed history (through $(git log -1 --format=%h "$base_src"))")" || parent=""
    for ((i = n - keep; i < n; i++)); do
      [ -n "$parent" ] || break
      c="${revs[$i]}"
      parent="$(GIT_AUTHOR_NAME="$(git log -1 --format=%an "$c")" GIT_AUTHOR_EMAIL="$(git log -1 --format=%ae "$c")" \
        GIT_AUTHOR_DATE="$(git log -1 --format=%aI "$c")" \
        git commit-tree $SIGN "$c^{tree}" -p "$parent" -m "$(git log -1 --format=%B "$c")")" || parent=""
    done
    if [ -z "$parent" ]; then
      # never replace signed history with a half-built or unsigned one; the next run tries again
      echo "history NOT squashed: could not create signed commits (run ussh), left as $n commits" >&2
    else
      git update-ref -m "backup_and_cleanup: squash to $MAX_COMMITS commits" refs/heads/main "$parent" && \
        git reflog expire --expire=now --all && git gc --prune=now -q && echo "history squashed to $MAX_COMMITS commits"
    fi
  fi
fi
