"""The pre-change DB copy must be taken BEFORE the structure changes, once per code-change cycle."""

from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

import pytest
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine

from app import db as appdb
from app.db import backup_before_structure_change, pending_structure_changes


def _make_old_db(path: Path, *, wal: bool = False) -> None:
    c = sqlite3.connect(path)
    if wal:
        c.execute("pragma journal_mode=wal")
    c.execute("create table stocks (id integer primary key, symbol text)")
    c.executemany("insert into stocks (symbol) values (?)", [("AAA",), ("BBB",)])
    c.commit()
    c.close()


def _new_metadata() -> MetaData:
    md = MetaData()
    Table("stocks", md, Column("id", Integer, primary_key=True), Column("symbol", String), Column("sector", String))
    Table("forward_estimates", md, Column("id", Integer, primary_key=True))
    return md


def test_pending_detects_new_table_and_new_column(tmp_path):
    p = tmp_path / "t.db"; _make_old_db(p)
    out = pending_structure_changes(create_engine(f"sqlite:///{p}"), _new_metadata())
    assert "new table forward_estimates" in out and "new column stocks.sector" in out


def test_pending_is_empty_for_fresh_or_up_to_date_db(tmp_path):
    assert pending_structure_changes(create_engine(f"sqlite:///{tmp_path / 'fresh.db'}"), _new_metadata()) == []
    p = tmp_path / "ok.db"; eng = create_engine(f"sqlite:///{p}"); md = _new_metadata(); md.create_all(eng)
    assert pending_structure_changes(eng, md) == []


def test_copy_is_taken_before_the_structure_changes(tmp_path):
    p = tmp_path / "live.db"; _make_old_db(p)
    eng = create_engine(f"sqlite:///{p}"); md = _new_metadata()
    assert pending_structure_changes(eng, md)
    path, status = backup_before_structure_change(p, tmp_path / "backups")
    assert status == "created" and path.exists() and not list((tmp_path / "backups").glob("*.tmp"))
    md.create_all(eng)  # the app now changes the structure
    with eng.begin() as c:
        c.exec_driver_sql("alter table stocks add column sector text")
    live = {r[0] for r in sqlite3.connect(p).execute("select name from sqlite_master where type='table'")}
    copy = sqlite3.connect(path)
    assert "forward_estimates" in live
    assert {r[0] for r in copy.execute("select name from sqlite_master where type='table'")} == {"stocks"}
    assert [r[1] for r in copy.execute("pragma table_info(stocks)")] == ["id", "symbol"]
    assert copy.execute("select count(*) from stocks").fetchone()[0] == 2


def test_copy_includes_uncheckpointed_wal_data(tmp_path):
    p = tmp_path / "wal.db"; _make_old_db(p, wal=True)
    keep = sqlite3.connect(p); keep.execute("insert into stocks (symbol) values ('CCC')"); keep.commit()  # stays in the -wal
    path, _ = backup_before_structure_change(p, tmp_path / "b")
    assert sqlite3.connect(path).execute("select count(*) from stocks").fetchone()[0] == 3
    keep.close()


def test_existing_copy_newer_than_last_commit_is_kept_not_replaced(tmp_path):
    p = tmp_path / "live.db"; _make_old_db(p); b = tmp_path / "b"
    first, s1 = backup_before_structure_change(p, b, last_commit_ts=time.time() - 3600)
    assert s1 == "created"
    second, s2 = backup_before_structure_change(p, b, last_commit_ts=time.time() - 3600)  # same cycle (no commit since)
    assert s2 == "kept-existing" and second == first and len(list(b.glob("portfolio_*.db"))) == 1


def test_new_copy_after_a_commit(tmp_path):
    p = tmp_path / "live.db"; _make_old_db(p); b = tmp_path / "b"
    first, _ = backup_before_structure_change(p, b, last_commit_ts=0)
    os.utime(first, (time.time() - 7200, time.time() - 7200))  # the copy is older than the new commit
    second, status = backup_before_structure_change(p, b, last_commit_ts=time.time() - 60,
                                                    now=__import__("datetime").datetime(2030, 1, 1, 12, 0, 0))
    assert status == "created" and second != first


def test_skips_when_no_db_or_no_space(tmp_path, monkeypatch):
    assert backup_before_structure_change(tmp_path / "missing.db", tmp_path / "b") == (None, "skipped-no-db")
    p = tmp_path / "live.db"; _make_old_db(p)
    monkeypatch.setattr(appdb.shutil, "disk_usage", lambda _p: type("U", (), {"free": 10})())
    assert backup_before_structure_change(p, tmp_path / "b") == (None, "skipped-no-space")


def test_guard_never_touches_real_data_under_pytest():
    appdb._pre_change_done = False
    appdb._ensure_pre_change_backup("test")  # must be a no-op under pytest
    assert appdb._pre_change_done is False


def test_manual_and_tradebook_copies_do_not_count_as_the_cycle_copy(tmp_path):
    p = tmp_path / "live.db"; _make_old_db(p); b = tmp_path / "b"; b.mkdir()
    for name in ("portfolio_manual_20300101_000000.db", "portfolio_20300101_000000_before_tradebook_update.db"):
        (b / name).write_bytes(b"x")  # newer than any commit, but not the app's own kind
    path, status = backup_before_structure_change(p, b, last_commit_ts=time.time() - 3600)
    assert status == "created" and path.name.startswith("portfolio_2") and "manual" not in path.name


def test_missing_nullable_columns_are_added_and_unsafe_ones_reported(tmp_path):
    from app.db import add_missing_columns
    p = tmp_path / "old.db"; _make_old_db(p)
    eng = create_engine(f"sqlite:///{p}")
    md = MetaData()
    Table("stocks", md, Column("id", Integer, primary_key=True), Column("symbol", String),
          Column("sector", String), Column("score", Integer, server_default="0", nullable=False),
          Column("must_have", String, nullable=False))
    added, skipped = add_missing_columns(eng, md)
    assert set(added) == {"stocks.sector", "stocks.score"}
    assert any("must_have" in s for s in skipped)
    cols = {r[1] for r in sqlite3.connect(p).execute("pragma table_info(stocks)")}
    assert {"sector", "score"} <= cols and "must_have" not in cols
    assert sqlite3.connect(p).execute("select count(*), min(score) from stocks").fetchone() == (2, 0)  # existing rows kept
    assert add_missing_columns(eng, md)[0] == []  # idempotent
