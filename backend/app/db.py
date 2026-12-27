from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Generator
from datetime import datetime
from pathlib import Path
from typing import Optional

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base class for all ORM models."""


_engine_kwargs: dict = {"future": True}
_db_url = settings.finalized_database_url()
if _db_url.startswith("sqlite"):
    # SQLite needs this to be usable from the FastAPI thread pool + APScheduler jobs.
    _engine_kwargs["connect_args"] = {"check_same_thread": False}
    if ":memory:" not in _db_url:
        # one screen fires many requests at once; the default (5 + 10) ran out and screens came up empty
        _engine_kwargs.update(pool_size=20, max_overflow=30)

engine = create_engine(_db_url, **_engine_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ── Pre-change database copy ─────────────────────────────────────────────────────────────────────
# Why here: the table structure is changed by the app itself on startup (create_all + the migrations below),
# and the app can be started in many ways (uvicorn --reload, the supervised loop, VS Code tasks, another agent).
# A copy taken by a launcher script can therefore be taken AFTER the structure already changed. Taking it right
# before the first structural change — inside the app — is the only point that is always "before".
#
# Rules: at most one copy per code-change cycle. If a pre-change copy already exists that is NEWER than the last
# git commit, it is kept (it holds the oldest structure of this cycle); a second model edit must not replace it with a
# half-migrated copy. After the next commit a fresh copy is taken and tools/backup_and_cleanup.sh keeps only the newest one.
PRE_CHANGE_PREFIX = "portfolio_"
_pre_change_done = False


def pending_structure_changes(eng, metadata) -> list[str]:
    """Tables / columns that the models define but the existing database lacks (empty list on a fresh DB)."""
    insp = inspect(eng)
    have = set(insp.get_table_names())
    if not have:
        return []  # brand-new database: nothing to protect
    out: list[str] = []
    for table in metadata.sorted_tables:
        if table.name not in have:
            out.append(f"new table {table.name}")
            continue
        cols = {c["name"] for c in insp.get_columns(table.name)}
        out.extend(f"new column {table.name}.{c.name}" for c in table.columns if c.name not in cols)
    return out


def _last_commit_ts(repo_dir: Path) -> Optional[float]:
    try:
        r = subprocess.run(["git", "-C", str(repo_dir), "log", "-1", "--format=%ct"],
                           capture_output=True, text=True, timeout=5)
        return float(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None
    except Exception:  # noqa: BLE001 - no git / not a repo: fall back to "always copy"
        return None


def backup_before_structure_change(
    db_path: Path, backups_dir: Path, *, last_commit_ts: Optional[float] = None, now: Optional[datetime] = None
) -> tuple[Optional[Path], str]:
    """Copy the database (SQLite online-backup API, WAL-safe). Returns (path, status).

    status: "created" | "kept-existing" | "skipped-no-db" | "skipped-no-space".
    """
    if not db_path.exists() or db_path.stat().st_size == 0:
        return None, "skipped-no-db"
    backups_dir.mkdir(parents=True, exist_ok=True)
    # only the app's own copies (portfolio_<digits>.db); manual / tradebook-update copies have their own names
    existing = sorted((p for p in backups_dir.glob(f"{PRE_CHANGE_PREFIX}[0-9]*.db") if not p.name.endswith("_before_tradebook_update.db")),
                      key=lambda p: p.stat().st_mtime, reverse=True)
    if existing and last_commit_ts is not None and existing[0].stat().st_mtime > last_commit_ts:
        return existing[0], "kept-existing"
    if shutil.disk_usage(backups_dir).free < db_path.stat().st_size * 1.2:
        return None, "skipped-no-space"
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    final = backups_dir / f"{PRE_CHANGE_PREFIX}{stamp}.db"
    tmp = backups_dir / f"{PRE_CHANGE_PREFIX}{stamp}.db.tmp"  # not matched by *.db until complete
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(tmp))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    os.replace(tmp, final)
    return final, "created"


def add_missing_columns(eng, metadata) -> tuple[list[str], list[str]]:
    """Add model columns that an OLDER database lacks (``create_all`` only creates whole tables, never columns).

    Only nullable columns (or ones with a plain server default) are added — that is what SQLite can do safely.
    Returns (added, skipped); skipped ones are logged by the caller and need a hand-written migration.
    """
    insp = inspect(eng)
    have = set(insp.get_table_names())
    prep = eng.dialect.identifier_preparer
    added: list[str] = []
    skipped: list[str] = []
    for table in metadata.sorted_tables:
        if table.name not in have:
            continue
        cols = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in cols:
                continue
            ddl_type = col.type.compile(dialect=eng.dialect)
            default = ""
            if col.server_default is not None:
                arg = getattr(col.server_default, "arg", None)
                default = f" DEFAULT {getattr(arg, 'text', arg)}"
            elif not col.nullable:
                skipped.append(f"{table.name}.{col.name} (NOT NULL without a default)")
                continue
            if col.primary_key:
                skipped.append(f"{table.name}.{col.name} (primary key)")
                continue
            with eng.begin() as conn:
                conn.execute(text(f"ALTER TABLE {prep.quote(table.name)} ADD COLUMN {prep.quote(col.name)} {ddl_type}{default}"))
            added.append(f"{table.name}.{col.name}")
    return added, skipped


def _ensure_pre_change_backup(reason: str) -> None:
    """Called right before the first structural change in this process. Never raises, never blocks startup."""
    global _pre_change_done
    if _pre_change_done or not _db_url.startswith("sqlite") or "pytest" in sys.modules:
        return
    _pre_change_done = True
    try:
        db_file = engine.url.database
        if not db_file or db_file == ":memory:":
            return
        db_path = Path(db_file)
        path, status = backup_before_structure_change(
            db_path, db_path.parent / "backups", last_commit_ts=_last_commit_ts(Path(__file__).resolve().parent.parent.parent))
        if status == "created":
            logger.info("Database structure is about to change (%s). Saved a pre-change copy: %s", reason, path)
        elif status == "kept-existing":
            logger.info("Database structure is about to change (%s). Keeping the earlier pre-change copy %s (newer than the last commit).", reason, path)
        elif status == "skipped-no-space":
            logger.warning("Database structure is about to change (%s) but there is not enough free disk space for a pre-change copy.", reason)
    except Exception:  # noqa: BLE001
        logger.exception("Could not take the pre-change database copy (continuing; the weekly backup still exists)")


def _sqlite_add_column_if_missing(table: str, col_def: str) -> None:
    if not _db_url.startswith("sqlite"):
        return
    with engine.connect() as conn:
        rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
        existing = {r[1] for r in rows}
    # col_def is "name TYPE ..." — first token is column name
    col_name = col_def.split()[0]
    if col_name in existing:
        return
    _ensure_pre_change_backup(f"add column {table}.{col_name}")
    with engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_def}"))


def _migrate_schema() -> None:
    """Lightweight migrations for local SQLite (no Alembic in Phase 1)."""
    if not _db_url.startswith("sqlite"):
        return
    _sqlite_add_column_if_missing(
        "accounts", "kite_access_token TEXT"
    )
    _sqlite_add_column_if_missing("accounts", "kite_user_id VARCHAR(32)")
    _sqlite_add_column_if_missing("accounts", "kite_user_name VARCHAR(120)")
    _sqlite_add_column_if_missing("accounts", "kite_token_set_at TIMESTAMP")
    _sqlite_add_column_if_missing("accounts", "kite_api_key TEXT")
    _sqlite_add_column_if_missing("accounts", "kite_api_secret TEXT")
    _sqlite_add_column_if_missing("accounts", "kite_session_api_key TEXT")
    _sqlite_add_column_if_missing("holdings", "kite_last_price FLOAT")
    _sqlite_add_column_if_missing("holdings", "kite_close_price FLOAT")
    _sqlite_add_column_if_missing("price_cache", "roe FLOAT")
    _sqlite_add_column_if_missing("price_cache", "roce FLOAT")
    _sqlite_add_column_if_missing("accounts", "kite_last_sync_at TIMESTAMP")
    _sqlite_add_column_if_missing(
        "accounts", "kite_session_status VARCHAR(20) DEFAULT 'unknown'"
    )
    for col_def in (
        "raw_momentum_score FLOAT",
        "previous_score FLOAT",
        "return_1y FLOAT",
        "rank_1m FLOAT",
        "rank_3m FLOAT",
        "rank_6m FLOAT",
        "rank_1y FLOAT",
        "rank_rvol FLOAT",
        "rank_52w FLOAT",
        "rank_ema FLOAT",
        "rank_benchmark FLOAT",
        "rank_sector FLOAT",
        "benchmark_relative_3m FLOAT",
        "sector VARCHAR(80)",
        "delivery_participation FLOAT",
        "volatility_3m FLOAT",
        "drawdown_from_52w_high FLOAT",
        "avg_volume_1m FLOAT",
        "penalty_total FLOAT",
        "penalties_json TEXT",
        "confidence_score FLOAT",
        "ema_220_price FLOAT",
        "high_vol_days_30d INTEGER",
        "high_vol_days_20d INTEGER",
        "high_vol_days_10d INTEGER",
        "prior_52w_low_completed FLOAT",
        "prior_26w_low_completed FLOAT",
        "return_from_26w_low_pct FLOAT",
        "ema_50_price FLOAT",
    ):
        _sqlite_add_column_if_missing("stock_momentum", col_def)
    _sqlite_add_column_if_missing(
        "kpi_basket_cache_snapshots", "cadence VARCHAR(4) DEFAULT 'W'"
    )
    for col_def in (
        "validation_status VARCHAR(40)",
        "reconciliation_json TEXT",
    ):
        _sqlite_add_column_if_missing("stock_fundamentals", col_def)
    for col_def in (
        "delivery_spike FLOAT",
        "delivery_divergence VARCHAR(40)",
        "delivery_signal_detail VARCHAR(120)",
    ):
        _sqlite_add_column_if_missing("delivery_metrics", col_def)
    for col_def in ("pledged_pct FLOAT", "pledged_change FLOAT"):
        _sqlite_add_column_if_missing("shareholding_history", col_def)
        _sqlite_add_column_if_missing("institutional_momentum", col_def)
    # Phase 4d: portfolio_nav_daily is the single daily portfolio table (NAV + value + invested).
    _sqlite_add_column_if_missing("holdings_snapshot_daily", "avg_price FLOAT")
    _sqlite_add_column_if_missing("portfolio_nav_daily", "invested FLOAT")
    with engine.begin() as conn:
        conn.execute(text("PRAGMA journal_mode=WAL"))
        conn.execute(text("PRAGMA synchronous=NORMAL"))
        conn.execute(text("PRAGMA busy_timeout=5000"))
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_stock_momentum_score "
                "ON stock_momentum(momentum_score)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_stock_momentum_updated "
                "ON stock_momentum(updated_at)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_momentum_history_symbol_created "
                "ON momentum_score_history(symbol, created_at)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_delivery_daily_symbol_date "
                "ON delivery_daily_metrics(symbol, trade_date)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_delivery_metrics_updated "
                "ON delivery_metrics(updated_at)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_watchlist_items_position "
                "ON watchlist_items(position)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_stock_fundamentals_updated "
                "ON stock_fundamentals(updated_at)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_stock_fundamentals_confidence "
                "ON stock_fundamentals(confidence_score)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_ohlcv_daily_symbol_date "
                "ON ohlcv_daily(symbol, trade_date)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_fund_source_symbol_metric "
                "ON fundamentals_source_values(symbol, metric, source, as_of)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_audit_symbol_created "
                "ON data_audit_log(symbol, created_at)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_corporate_actions_symbol_date "
                "ON corporate_actions(symbol, action_date)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_analytics_snapshots_symbol_date "
                "ON analytics_snapshots(symbol, snapshot_date, signal_type)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_shareholding_history_symbol_quarter "
                "ON shareholding_history(symbol, quarter)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_institutional_momentum_updated "
                "ON institutional_momentum(updated_at)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_portfolio_nav_scope_date "
                "ON portfolio_nav_daily(account_scope, nav_date)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_holdings_snap_acct_date "
                "ON holdings_snapshot_daily(account_id, snapshot_date)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_kpi_basket_snapshot_range_top_cad_cached "
                "ON kpi_basket_cache_snapshots(range_key, top_n, cadence, cached_at)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_kpi_basket_point_snap_series_date "
                "ON kpi_basket_cache_points(snapshot_id, series_id, trade_date)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_kpi_basket_holding_snap_series_date "
                "ON kpi_basket_holdings(snapshot_id, series_id, rebalance_date)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_kpi_basket_membership_log_date_series "
                "ON kpi_basket_membership_log(series_id, top_n, log_date)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_kpi_basket_index_daily_series_range_date "
                "ON kpi_basket_index_daily(series_id, range_key, top_n, cadence, trade_date)"
            )
        )
        _migrate_watchlist_multi_list_sqlite(conn)


def _migrate_watchlist_multi_list_sqlite(conn) -> None:
    """Add watchlist_lists + list_id on items; rebuild watchlist_items if upgrading."""
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS watchlist_lists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name VARCHAR(120) NOT NULL DEFAULT 'List 1',
                position INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    )

    def _ensure_at_least_one_list() -> int:
        n_lists = conn.execute(text("SELECT COUNT(*) FROM watchlist_lists")).scalar_one()
        if n_lists == 0:
            conn.execute(text("INSERT INTO watchlist_lists (name, position) VALUES ('List 1', 0)"))
        return int(
            conn.execute(
                text("SELECT id FROM watchlist_lists ORDER BY position ASC, id ASC LIMIT 1")
            ).scalar_one()
        )

    rows = conn.execute(text("PRAGMA table_info(watchlist_items)")).fetchall()
    if not rows:
        _ensure_at_least_one_list()
        return
    col_names = {r[1] for r in rows}
    if "list_id" not in col_names:
        _ensure_pre_change_backup("rebuild watchlist_items")
        default_list_id = _ensure_at_least_one_list()
        conn.execute(
            text(
                """
                CREATE TABLE watchlist_items_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    list_id INTEGER NOT NULL REFERENCES watchlist_lists(id) ON DELETE CASCADE,
                    symbol VARCHAR(30) NOT NULL,
                    company_name VARCHAR(160),
                    note TEXT,
                    position INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (list_id, symbol)
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO watchlist_items_new (id, list_id, symbol, company_name, note, position, created_at)
                SELECT id, :lid, symbol, company_name, note, position, created_at
                FROM watchlist_items
                """
            ),
            {"lid": default_list_id},
        )
        conn.execute(text("DROP TABLE watchlist_items"))
        conn.execute(text("ALTER TABLE watchlist_items_new RENAME TO watchlist_items"))
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_watchlist_items_list_position "
                "ON watchlist_items(list_id, position)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_watchlist_items_list_symbol "
                "ON watchlist_items(list_id, symbol)"
            )
        )

    _ensure_at_least_one_list()


def init_db() -> None:
    """Create all tables. Models must be imported before this is called."""
    # Import models so they register with Base.metadata.
    from . import models  # noqa: F401
    from . import models_decisions  # noqa: F401
    from . import models_filings  # noqa: F401
    from . import models_alerts, models_financials  # noqa: F401
    from . import models_reco_log  # noqa: F401
    from . import models_signal_track  # noqa: F401
    from . import models_thesis_tracker  # noqa: F401

    try:
        pending = pending_structure_changes(engine, Base.metadata) if _db_url.startswith("sqlite") else []
    except Exception:  # noqa: BLE001
        logger.exception("could not compare the database with the models (continuing)")
        pending = []
    if pending:
        _ensure_pre_change_backup(f"{len(pending)} change(s), e.g. {pending[0]}")
    Base.metadata.create_all(bind=engine)
    _migrate_schema()
    if _db_url.startswith("sqlite"):
        try:
            added, skipped = add_missing_columns(engine, Base.metadata)
            if added:
                logger.info("Added %d missing column(s) to the existing database: %s", len(added), ", ".join(added))
            if skipped:
                logger.warning("Model columns that need a hand-written migration (not added automatically): %s", ", ".join(skipped))
        except Exception:  # noqa: BLE001
            logger.exception("automatic column migration failed (continuing)")
    if _db_url.startswith("sqlite"):
        # Auto-cleanup: remove delisted symbols from watchlist and cache tables.
        # Runs on every startup — fast (just NSE CSV + DB queries, no Yahoo calls).
        # Self-healing: watchlist never accumulates dead symbols.
        with SessionLocal() as db:
            try:
                from .services.symbol_cleanup import cleanup_delisted_symbols
                from .services.yfinance_client import seed_delisted_skipset
                result = cleanup_delisted_symbols(db)
                if result.get("removed_from_watchlist"):
                    logger.warning(
                        "startup cleanup: removed %d delisted symbols from watchlist — %s",
                        len(result["removed_from_watchlist"]),
                        [r["symbol"] for r in result["removed_from_watchlist"]],
                    )
                    # Pre-seed skip-set so momentum job never hits Yahoo for these
                    seed_delisted_skipset([r["symbol"] for r in result["removed_from_watchlist"]])
            except Exception:
                logger.exception("symbol_cleanup: startup cleanup failed (non-fatal)")
