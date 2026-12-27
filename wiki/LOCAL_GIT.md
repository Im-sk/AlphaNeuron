# Local-only Git (no remote)

This project can use Git **only on your machine**: do not run `git remote add` unless you intend to publish.

## What is tracked

- Application source, config, and wiki.
- **`backend/data/schema.sql`** — the database *structure* (tables/columns/indexes, ~30 KB). Regenerated automatically on every commit (git `pre-commit` hook) and by `./tools/backup_and_cleanup.sh`.
- **NOT tracked: `backend/data/portfolio.db`** (1.1 GB). Data lives in `backend/data/backups/` — one copy refreshed every evening (`weekly/`), plus a pre-change copy when the app has just changed a table. Run `./tools/database_layout.sh guide` for the roll-back steps.

History is limited to **3 commits** (`./tools/backup_and_cleanup.sh` squashes older ones into a base commit on `main`, keeping them signed when `commit.gpgsign` is on; if signing fails it changes nothing).

## Going back (code + data)

```bash
git log --oneline                         # the restore points
./tools/database_layout.sh diff <commit>            # did the table layout change since then?
git checkout <commit> -- backend frontend wiki          # restore code from that point
# data: python3 start.py stop, copy a backup over the live DB, then python3 start.py
cp backend/data/backups/portfolio_<...>.db backend/data/portfolio.db ; rm -f backend/data/portfolio.db-wal backend/data/portfolio.db-shm
```

- The app changes table structure at startup, mostly by **adding columns**. Old code normally runs fine on a DB with extra nullable/defaulted columns (`diff` shows only `>` lines).
- If a column/table was **removed or made NOT NULL** (`<` lines in `diff`), restore data from the pre-change copy. The **app itself** takes that copy automatically, right before it first adds/changes a table or column (any start path: `python3 start.py`, `--reload`, VS Code tasks). Look for the log line "Saved a pre-change copy" in `backend/logs/alphaneuron.log`.
- One pre-change copy is kept per code-change cycle: if you change structure twice before committing, the FIRST copy (oldest structure) is kept, not replaced. After the next commit a new copy is taken and the older one is pruned. `./restart_backend.sh --backup` still makes an extra manual copy.

## Security

The database can contain **broker tokens and secrets** copied from your environment. Anyone with a copy of the repo has that data. Keep the repo folder private; do not add a public remote with this history.

## Everyday workflow

```bash
git status
git add -p          # or: git add path/to/file
git commit -m "Describe the change"
git log --oneline -10
```

No `git push` → nothing is published.

## If commits fail on GPG signing

Commits here are signed. If signing fails ("no ssh cert"), run `ussh` and commit again. Only if you cannot, and you accept an unsigned **local** snapshot, you can disable signing for one command (does not change any config file):

```bash
git -c commit.gpgsign=false commit -m "Your message"
```

Or set `commit.gpgsign false` **only in this repo** if you prefer (`git config commit.gpgsign false` inside the project — that does write `.git/config`).

