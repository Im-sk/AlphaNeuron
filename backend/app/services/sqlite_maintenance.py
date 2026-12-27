from __future__ import annotations

from sqlalchemy import text

from ..db import engine


def run_sqlite_maintenance(*, vacuum: bool = False) -> dict[str, str]:
    """Run lightweight SQLite maintenance.

    `VACUUM` is intentionally opt-in because it can take longer and needs an
    exclusive lock. Scheduled maintenance uses checkpoint + ANALYZE only.
    """
    with engine.begin() as conn:
        conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
        conn.execute(text("ANALYZE"))
        if vacuum:
            conn.execute(text("VACUUM"))
    return {"ok": "true", "vacuum": str(vacuum).lower()}
