"""The one restore copy of portfolio.db: tools/backup_and_cleanup.sh --db-copy and the evening job that runs it."""
import shutil
import sqlite3
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _project(tmp_path):
    (tmp_path / "tools").mkdir()
    shutil.copy(ROOT / "tools/backup_and_cleanup.sh", tmp_path / "tools/backup_and_cleanup.sh")
    data = tmp_path / "backend" / "data"
    (data / "backups" / "weekly").mkdir(parents=True)
    return data


def _run(tmp_path):
    return subprocess.run(["bash", str(tmp_path / "tools/backup_and_cleanup.sh"), "--db-copy"], capture_output=True, text=True)


def test_db_copy_replaces_the_old_copy_with_current_data(tmp_path):
    data = _project(tmp_path)
    with sqlite3.connect(data / "portfolio.db") as con:
        con.execute("pragma journal_mode=wal")  # like the live database
        con.execute("create table t(x)")
        con.execute("insert into t values (1)")
    weekly = data / "backups" / "weekly"
    (weekly / "portfolio_weekly_20200101.db").write_text("old")
    other = data / "backups" / "portfolio_20200101_000000.db"
    other.write_text("pre-change copy")

    res = _run(tmp_path)

    assert res.returncode == 0, res.stderr
    (copy,) = list(weekly.iterdir())  # one file: no old copy, no scratch files
    assert copy.name != "portfolio_weekly_20200101.db"
    assert sqlite3.connect(copy).execute("select x from t").fetchall() == [(1,)]
    assert other.exists()  # --db-copy touches nothing else


def test_failed_db_copy_keeps_the_old_one(tmp_path):
    data = _project(tmp_path)
    (data / "portfolio.db").write_bytes(b"this is not a database" * 100)
    old = data / "backups" / "weekly" / "portfolio_weekly_20200101.db"
    old.write_text("old")

    res = _run(tmp_path)

    assert res.returncode == 1 and "FAILED" in res.stderr
    assert [p.name for p in old.parent.iterdir()] == [old.name]
