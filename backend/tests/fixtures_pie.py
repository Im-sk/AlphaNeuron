"""Shared builders for Portfolio Intelligence Engine tests.

Isolated in-memory SQLite only — never touches backend/data/portfolio.db.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 — register ORM tables
import app.models_decisions  # noqa: F401 — decision_history
from app.db import Base
from app.models import (
    Account,
    Holding,
    HoldingThesisState,
    InstitutionalMomentum,
    MultibaggerResearch,
    PortfolioOptimizerSettings,
    PriceCache,
    ReratingKpi,
    StockFundamentals,
    StockMomentum,
)
from app.services.portfolio import invalidate_summary_cache

# Spec §43 name list used only as decorative labels for generated holdings —
# portfolios are always built dynamically from caller-supplied symbols.
EXAMPLE_NAMES = [
    "ACUTAAS",
    "PARAS",
    "ASTRAMICRO",
    "AZAD",
    "KIRLOSENG",
    "DEEPAKNTR",
    "APOLLO",
    "GABRIEL",
    "KMEW",
    "MOTILALOFS",
    "DIXON",
    "SGFINSERV",
    "CGPOWER",
    "GRANULES",
    "SHRIPISTON",
    "SONATSOFTW",
    "SYRMA",
    "ALKYLAMINE",
    "PAUSHAK",
    "SENORES",
    "BSE",
    "RISHABH",
    "OLECTRA",
]


def make_engine():
    """In-memory SQLite shared across connections (StaticPool)."""
    return create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )


def make_session() -> Session:
    """Fresh schema + session. Clears portfolio summary cache."""
    engine = make_engine()
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    invalidate_summary_cache()
    return SessionLocal()


def clear_caches() -> None:
    invalidate_summary_cache()


def make_account(db: Session, name: str = "test") -> Account:
    acc = Account(name=name, broker="zerodha")
    db.add(acc)
    db.flush()
    return acc


def make_price(
    db: Session,
    symbol: str,
    *,
    price: float = 100.0,
    previous_close: Optional[float] = None,
    sector: str = "Misc",
    long_name: Optional[str] = None,
    fetched_at: Optional[datetime] = None,
) -> PriceCache:
    plain = symbol.upper().replace(".NS", "").replace(".BO", "")
    yf = f"{plain}.NS"
    now = fetched_at or datetime.now(timezone.utc)
    row = PriceCache(
        symbol=yf,
        price=price,
        previous_close=previous_close if previous_close is not None else price * 0.99,
        sector=sector,
        long_name=long_name or plain,
        fetched_at=now,
    )
    db.add(row)
    db.flush()
    return row


def make_holding(
    db: Session,
    account_id: int,
    symbol: str,
    *,
    quantity: float = 10.0,
    avg_price: float = 100.0,
    last_price: Optional[float] = None,
    close_price: Optional[float] = None,
    sector: str = "Misc",
    ensure_price_cache: bool = True,
) -> Holding:
    px = last_price if last_price is not None else avg_price * 1.1
    h = Holding(
        account_id=account_id,
        symbol=symbol.upper(),
        quantity=quantity,
        avg_price=avg_price,
        exchange="NSE",
        kite_last_price=px,
        kite_close_price=close_price if close_price is not None else px * 0.99,
        kite_quote_at=datetime.now(timezone.utc),
    )
    db.add(h)
    if ensure_price_cache:
        existing = db.get(PriceCache, f"{symbol.upper()}.NS")
        if existing is None:
            make_price(db, symbol, price=px, sector=sector)
    db.flush()
    return h


def make_fundamentals(
    db: Session,
    symbol: str,
    *,
    quality: str = "mid",
    updated_at: Optional[datetime] = None,
    **overrides: Any,
) -> StockFundamentals:
    """quality: strong | mid | weak — presets for earnings / growth scenarios."""
    presets = {
        "strong": dict(
            pe=18.0,
            peg=0.9,
            roe=25.0,
            roce=28.0,
            sales_growth=40.0,
            profit_growth=45.0,
            operating_margin=22.0,
            net_profit_margin=14.0,
            debt_to_equity=0.1,
            market_cap=5e10,
        ),
        "mid": dict(
            pe=25.0,
            peg=1.5,
            roe=15.0,
            roce=14.0,
            sales_growth=12.0,
            profit_growth=10.0,
            operating_margin=12.0,
            net_profit_margin=8.0,
            debt_to_equity=0.5,
            market_cap=2e10,
        ),
        "weak": dict(
            pe=55.0,
            peg=3.5,
            roe=6.0,
            roce=5.0,
            sales_growth=1.0,
            profit_growth=-8.0,
            operating_margin=4.0,
            net_profit_margin=1.5,
            debt_to_equity=1.8,
            market_cap=5e9,
        ),
    }
    data = dict(presets.get(quality, presets["mid"]))
    data.update(overrides)
    row = StockFundamentals(
        symbol=symbol.upper(),
        updated_at=updated_at or datetime.now(timezone.utc),
        **data,
    )
    db.add(row)
    db.flush()
    return row


def make_momentum(
    db: Session,
    symbol: str,
    *,
    momentum_score: float = 55.0,
    rank_52w: float = 50.0,
    ema_alignment: float = 50.0,
    return_3m: float = 5.0,
    return_6m: float = 10.0,
    **overrides: Any,
) -> StockMomentum:
    data = dict(
        symbol=symbol.upper(),
        momentum_score=momentum_score,
        rank_52w=rank_52w,
        ema_alignment=ema_alignment,
        return_3m=return_3m,
        return_6m=return_6m,
        updated_at=datetime.now(timezone.utc),
    )
    data.update(overrides)
    row = StockMomentum(**data)
    db.add(row)
    db.flush()
    return row


def make_research(
    db: Session,
    symbol: str,
    *,
    score_mgmt_execution: float = 5.0,
    score_order_book: float = 5.0,
    score_capex: float = 5.0,
    score_moat: float = 5.0,
    score_industry_tailwind: float = 5.0,
    export_revenue_pct: Optional[float] = None,
    name: Optional[str] = None,
    sector: Optional[str] = None,
) -> MultibaggerResearch:
    row = MultibaggerResearch(
        symbol=symbol.upper(),
        name=name,
        sector=sector,
        export_revenue_pct=export_revenue_pct,
        score_mgmt_execution=score_mgmt_execution,
        score_order_book=score_order_book,
        score_capex=score_capex,
        score_moat=score_moat,
        score_industry_tailwind=score_industry_tailwind,
    )
    db.add(row)
    db.flush()
    return row


def make_rerating(
    db: Session,
    symbol: str,
    *,
    nms: float = 55.0,
    phase_label: str = "Momentum",
    egr_norm: float = 50.0,
    egr_label: str = "fair",
    frgs: float = 50.0,
    **overrides: Any,
) -> ReratingKpi:
    data = dict(
        symbol=symbol.upper(),
        nms=nms,
        phase_label=phase_label,
        egr_norm=egr_norm,
        egr_label=egr_label,
        frgs=frgs,
        computed_at=datetime.now(timezone.utc),
    )
    data.update(overrides)
    row = ReratingKpi(**data)
    db.add(row)
    db.flush()
    return row


def make_inst(
    db: Session,
    symbol: str,
    *,
    fii_change: float = 0.5,
    dii_change: float = 0.2,
    promoter_holding: float = 45.0,
    **overrides: Any,
) -> InstitutionalMomentum:
    data = dict(
        symbol=symbol.upper(),
        fii_change=fii_change,
        dii_change=dii_change,
        promoter_holding=promoter_holding,
        updated_at=datetime.now(timezone.utc),
    )
    data.update(overrides)
    row = InstitutionalMomentum(**data)
    db.add(row)
    db.flush()
    return row


def ensure_settings(db: Session, target_holdings: int = 15, scope: str = "all") -> PortfolioOptimizerSettings:
    from sqlalchemy import select

    row = db.scalars(
        select(PortfolioOptimizerSettings).where(
            PortfolioOptimizerSettings.account_scope == scope
        )
    ).first()
    if row is None:
        row = PortfolioOptimizerSettings(account_scope=scope, target_holdings=target_holdings)
        db.add(row)
    else:
        row.target_holdings = target_holdings
    db.flush()
    return row


def seed_n_holdings(
    db: Session,
    n: int,
    *,
    target_holdings: int = 15,
    account_name: str = "pie",
    named: Optional[list[str]] = None,
    quality_cycle: Optional[list[str]] = None,
) -> Account:
    """Create account + n holdings with fund/price data.

    quality_cycle rotates strong/mid/weak (default) so rankings are differentiated.
    """
    acc = make_account(db, account_name)
    ensure_settings(db, target_holdings=target_holdings)
    names = list(named) if named else []
    while len(names) < n:
        names.append(f"H{len(names) + 1:02d}")
    names = names[:n]
    cycle = quality_cycle or ["strong", "mid", "weak"]
    sectors = ["Defence", "Chemicals", "Auto", "IT", "Finance", "Power", "Pharma"]

    for i, sym in enumerate(names):
        q = cycle[i % len(cycle)]
        # Vary position sizes so weights differ
        qty = 10.0 + (i % 7) * 3.0
        avg = 80.0 + i * 5.0
        px = avg * (1.05 + (i % 5) * 0.02)
        sector = sectors[i % len(sectors)]
        make_holding(db, acc.id, sym, quantity=qty, avg_price=avg, last_price=px, sector=sector)
        make_fundamentals(db, sym, quality=q)
        if q == "strong":
            make_research(
                db,
                sym,
                score_mgmt_execution=8.5,
                score_order_book=8.0,
                score_capex=7.5,
                score_moat=8.0,
                score_industry_tailwind=8.5,
            )
            make_momentum(db, sym, momentum_score=70, rank_52w=75, return_3m=12, return_6m=20)
        elif q == "weak":
            make_momentum(
                db,
                sym,
                momentum_score=25,
                rank_52w=15,
                ema_alignment=10,
                return_3m=-12,
                return_6m=-18,
            )
        else:
            make_momentum(db, sym)
    db.commit()
    clear_caches()
    return acc


def seed_thesis_state(
    db: Session,
    symbol: str,
    recommendation: str,
    *,
    scope: str = "all",
    thesis_health: float = 60.0,
    conviction_score: float = 60.0,
    capital_allocation_score: float = 55.0,
) -> HoldingThesisState:
    from datetime import date as date_cls

    row = HoldingThesisState(
        account_scope=scope,
        symbol=symbol.upper(),
        thesis_health=thesis_health,
        thesis_label="Stable",
        conviction_score=conviction_score,
        capital_allocation_score=capital_allocation_score,
        recommendation=recommendation,
        slot_efficiency=50.0,
        score_date=date_cls.today(),
        as_of=datetime.now(timezone.utc),
    )
    db.add(row)
    db.flush()
    return row


def attach_sql_counter(engine) -> list[int]:
    """Return a mutable [count] incremented on every cursor execute."""
    counter = [0]

    def _on_execute(conn, cursor, statement, parameters, context, executemany):
        counter[0] += 1

    event.listen(engine, "before_cursor_execute", _on_execute)
    return counter


def stale_timestamp(days: int = 120) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)
