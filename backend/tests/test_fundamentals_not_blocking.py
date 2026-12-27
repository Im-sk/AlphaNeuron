"""Regression: a screen waited minutes (baskets blank) while day-old company data was downloaded stock by stock."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, StockFundamentals
from app.services import fundamentals


def test_old_saved_data_is_shown_at_once_and_updated_behind(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/t.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)
    with Session() as db:
        db.add(StockFundamentals(symbol="OLD", pe=12.0, updated_at=datetime.now(timezone.utc) - timedelta(days=2)))
        db.commit()
    queued: list[str] = []
    monkeypatch.setattr(fundamentals._fundamentals_refresh, "add", lambda symbols: queued.extend(symbols))

    def no_download(self, symbols):
        raise AssertionError(f"the screen waited for a download of {symbols}")

    for source in fundamentals.SOURCES:
        monkeypatch.setattr(type(source), "fetch", no_download)

    with Session() as db:
        got = fundamentals.get_fundamentals(db, ["OLD"])

    assert got["OLD"].pe == 12.0
    assert queued == ["OLD"]
