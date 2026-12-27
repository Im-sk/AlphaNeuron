"""0–100 Fundamental Score — price-free business health composite.

Pillars (each sector-relative percentile rank 0–100):
  Quality     35%  ROE, ROCE, operating_margin, debt_to_equity (inverted)
  Governance  22%  promoter 4Q trend + pledge level (inverted) + pledge change penalty
  Growth      18%  sales_growth, profit_growth
  Valuation   15%  P/E, PEG, P/B (all inverted)
  Delivery    10%  1Y actual return sector-relative rank (value-trap filter)

Sector-relative ranks with universe fallback when sector peer count < 5.
See wiki §12.12.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping, Optional

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import StockFundamentals, StockMomentum, PriceCache
from .fundamentals import get_fundamentals
from .yfinance_client import to_yf_symbol

# ---------------------------------------------------------------------------
# Pillar weights (renormalised over channels that have data)
# ---------------------------------------------------------------------------
W_QUALITY    = 0.35
W_GOVERNANCE = 0.22
W_GROWTH     = 0.18
W_VALUATION  = 0.15
W_DELIVERY   = 0.10

# Composite is suppressed only when delivery is the sole pillar with data.
# Any real fundamental pillar (quality, governance, growth, valuation) is
# sufficient to publish a score — missing pillars are excluded from the
# weighted average so they neither inflate nor penalise the result.
# data_coverage (0–1) is exposed so the UI can flag partial scores.
SECTOR_PEER_MIN = 5


def _norm_sector(s: Optional[str]) -> str:
    if s is None or (isinstance(s, str) and not s.strip()):
        return "_UNKNOWN_"
    return str(s).strip().upper()


def _pct_rank_in_group(values: pd.Series, target_val: float) -> Optional[float]:
    """Percentile rank 0–100 of target_val within values (higher value = higher rank)."""
    v = pd.to_numeric(values, errors="coerce").dropna()
    if len(v) < 1 or target_val is None or not math.isfinite(target_val):
        return None
    if len(v) == 1:
        return 50.0 if math.isclose(float(v.iloc[0]), float(target_val), rel_tol=1e-6, abs_tol=1e-6) else None
    below = (v < target_val).sum()
    equal = (v == target_val).sum()
    return float((below + 0.5 * equal) / len(v) * 100.0)


def _rank_metric_for_symbol(
    df: pd.DataFrame,
    symbol: str,
    col: str,
    *,
    higher_better: bool,
) -> Optional[float]:
    if symbol not in df.index or col not in df.columns:
        return None
    raw = df.at[symbol, col]
    if raw is None or (isinstance(raw, float) and (math.isnan(raw) or not math.isfinite(raw))):
        return None
    val = float(raw)
    if not higher_better:
        val = -val
    sk = df.at[symbol, "_sector_key"]
    peers = df[df["_sector_key"] == sk]
    if len(peers) < SECTOR_PEER_MIN:
        peers = df
    series = peers[col].astype(float)
    if not higher_better:
        series = -series
    return _pct_rank_in_group(series, val)


@dataclass
class FundamentalScoreResult:
    fundamental_score: Optional[float]
    quality_score: Optional[float]
    valuation_score: Optional[float]
    growth_score: Optional[float]
    governance_score: Optional[float]
    delivery_score: Optional[float]
    data_coverage: float = 0.0   # fraction of total weight covered by non-null pillars (0–1)


def _load_pool_frame(db: Session, required_symbols: list[str] | None = None) -> pd.DataFrame:
    # If caller provides required symbols, ensure they exist in StockFundamentals.
    # Symbols with no row at all get a live fetch right now so the scoring pool
    # is as complete as possible before we rank peers.
    if required_symbols:
        existing_syms = set(
            db.scalars(
                select(StockFundamentals.symbol).where(
                    StockFundamentals.symbol.in_(required_symbols)
                )
            ).all()
        )
        missing = [s for s in required_symbols if s not in existing_syms]
        if missing:
            # Trigger a live multi-source fetch; results are written to the DB.
            get_fundamentals(db, missing, force_refresh=True)

    rows = db.execute(
        select(
            StockFundamentals.symbol,
            StockFundamentals.roe,
            StockFundamentals.roce,
            StockFundamentals.debt_to_equity,
            StockFundamentals.operating_margin,
            StockFundamentals.pe,
            StockFundamentals.peg,
            StockFundamentals.book_value,
            StockFundamentals.sales_growth,
            StockFundamentals.profit_growth,
            StockMomentum.sector,
        )
        .select_from(StockFundamentals)
        .outerjoin(StockMomentum, StockFundamentals.symbol == StockMomentum.symbol)
    ).all()

    if not rows:
        return pd.DataFrame()

    records = []
    symbols_plain = []
    for r in rows:
        sym = r[0]
        symbols_plain.append(sym)
        records.append(
            {
                "symbol": sym,
                "roe": r[1],
                "roce": r[2],
                "debt_to_equity": r[3],
                "operating_margin": r[4],
                "pe": r[5],
                "peg": r[6],
                "book_value": r[7],
                "sales_growth": r[8],
                "profit_growth": r[9],
                "sector": r[10],
            }
        )

    df = pd.DataFrame.from_records(records)
    df["_sector_key"] = df["sector"].map(_norm_sector)

    # Last prices from price_cache (Yahoo symbol keys) — needed for P/B ratio.
    yf_syms = list({to_yf_symbol(s) for s in symbols_plain})
    price_rows = db.scalars(select(PriceCache.symbol, PriceCache.price).where(PriceCache.symbol.in_(yf_syms))).all()
    yf_to_price = {row[0]: row[1] for row in price_rows}
    df["last_price"] = [yf_to_price.get(to_yf_symbol(s)) for s in df["symbol"]]

    df["pb_ratio"] = None
    mask = (
        (df["last_price"].notna())
        & (df["book_value"].notna())
        & (df["book_value"] > 0)
        & (df["last_price"] > 0)
    )
    df.loc[mask, "pb_ratio"] = df.loc[mask, "last_price"] / df.loc[mask, "book_value"]

    df = df.set_index("symbol", drop=False)
    return df


def _governance_score(
    cum_4q: Optional[float],
    pledged_pct: Optional[float],
    pledged_change: Optional[float],
) -> Optional[float]:
    """Governance 0–100 combining promoter trend (50%), pledge level (30%), pledge change (20%).

    - Promoter 4Q trend: cumulative Δ clamped to [-10, +10] → mapped [0, 100]
    - Pledge level: 0 % pledge → 100 pts; ≥75 % pledge → 0 pts (inverted linear)
    - Pledge change: −4 pts per +1 pp QoQ rise, floor 0; stable/falling → 100 pts
    """
    parts: list[tuple[float, float]] = []  # (score, weight)

    if cum_4q is not None and math.isfinite(float(cum_4q)):
        v = max(-10.0, min(10.0, float(cum_4q)))
        parts.append(((v + 10.0) / 20.0 * 100.0, 0.50))

    if pledged_pct is not None and math.isfinite(float(pledged_pct)):
        p = max(0.0, min(100.0, float(pledged_pct)))
        parts.append((max(0.0, 100.0 - (p / 75.0) * 100.0), 0.30))

    if pledged_change is not None and math.isfinite(float(pledged_change)):
        chg = float(pledged_change)
        change_score = max(0.0, 100.0 - chg * 4.0) if chg > 0 else 100.0
        parts.append((change_score, 0.20))

    if not parts:
        return None
    total_w = sum(w for _, w in parts)
    return sum(s * w for s, w in parts) / total_w


def compute_fundamental_scores(
    db: Session,
    symbols: list[str],
    *,
    promoter_cumulative_4q_by_symbol: Mapping[str, Optional[float]],
    pledged_pct_by_symbol: Mapping[str, Optional[float]],
    pledged_change_by_symbol: Mapping[str, Optional[float]],
    return_1y_by_symbol: Mapping[str, Optional[float]],
    last_price_override: Mapping[str, Optional[float]],
) -> dict[str, FundamentalScoreResult]:
    """Compute pillar + composite Fundamental Scores for ``symbols``.

    Quality 35% · Governance 22% · Growth 18% · Valuation 15% · Delivery 10%.
    Weights are renormalised over pillars that have at least partial data.
    """
    cleaned = [s.strip().upper() for s in symbols if s and s.strip()]
    if not cleaned:
        return {}

    pool = _load_pool_frame(db, required_symbols=cleaned)
    if pool.empty:
        return {s: FundamentalScoreResult(None, None, None, None, None, None) for s in cleaned}

    for sym, lp in last_price_override.items():
        sym = sym.strip().upper()
        if sym in pool.index and lp is not None and math.isfinite(lp) and lp > 0:
            pool.at[sym, "last_price"] = float(lp)
            bv = pool.at[sym, "book_value"]
            if bv is not None and float(bv) > 0:
                pool.at[sym, "pb_ratio"] = float(lp) / float(bv)

    # Inject 1Y returns so _rank_metric_for_symbol can use sector context.
    pool["return_1y"] = [
        return_1y_by_symbol.get(s.strip().upper()) for s in pool["symbol"]
    ]

    out: dict[str, FundamentalScoreResult] = {}

    for sym in cleaned:
        if sym not in pool.index:
            out[sym] = FundamentalScoreResult(None, None, None, None, None, None)
            continue

        # Quality — ROE, ROCE, OPM, D/E (inverted)
        q_parts: list[float] = []
        for col, hib in (
            ("roe", True),
            ("roce", True),
            ("operating_margin", True),
            ("debt_to_equity", False),
        ):
            r = _rank_metric_for_symbol(pool, sym, col, higher_better=hib)
            if r is not None:
                q_parts.append(r)
        quality = sum(q_parts) / len(q_parts) if q_parts else None

        # Valuation — P/E, PEG, P/B (all inverted)
        v_parts: list[float] = []
        if pool.at[sym, "pe"] is not None and float(pool.at[sym, "pe"]) > 0:
            r = _rank_metric_for_symbol(pool, sym, "pe", higher_better=False)
            if r is not None:
                v_parts.append(r)
        if pool.at[sym, "peg"] is not None and float(pool.at[sym, "peg"]) > 0:
            r = _rank_metric_for_symbol(pool, sym, "peg", higher_better=False)
            if r is not None:
                v_parts.append(r)
        if pool.at[sym, "pb_ratio"] is not None and float(pool.at[sym, "pb_ratio"]) > 0:
            r = _rank_metric_for_symbol(pool, sym, "pb_ratio", higher_better=False)
            if r is not None:
                v_parts.append(r)
        valuation = sum(v_parts) / len(v_parts) if v_parts else None

        # Growth — sales + profit growth
        g_parts: list[float] = []
        for col in ("sales_growth", "profit_growth"):
            r = _rank_metric_for_symbol(pool, sym, col, higher_better=True)
            if r is not None:
                g_parts.append(r)
        growth = sum(g_parts) / len(g_parts) if g_parts else None

        # Governance — promoter trend + pledge level + pledge change
        gov_raw = promoter_cumulative_4q_by_symbol.get(sym)
        governance = _governance_score(
            float(gov_raw) if gov_raw is not None else None,
            pledged_pct_by_symbol.get(sym),
            pledged_change_by_symbol.get(sym),
        )

        # Business Delivery — 1Y actual return sector-relative rank (value-trap filter)
        delivery = _rank_metric_for_symbol(pool, sym, "return_1y", higher_better=True)

        weighted = 0.0
        wsum = 0.0
        if quality is not None:
            weighted += W_QUALITY * quality
            wsum += W_QUALITY
        if valuation is not None:
            weighted += W_VALUATION * valuation
            wsum += W_VALUATION
        if growth is not None:
            weighted += W_GROWTH * growth
            wsum += W_GROWTH
        if governance is not None:
            weighted += W_GOVERNANCE * governance
            wsum += W_GOVERNANCE
        if delivery is not None:
            weighted += W_DELIVERY * delivery
            wsum += W_DELIVERY

        # Suppress composite when delivery is the ONLY source of data — it is
        # a price-based metric and must not masquerade as business fundamentals.
        fundamental_weight = wsum - (W_DELIVERY if delivery is not None else 0.0)
        has_fundamental_pillar = fundamental_weight > 1e-6

        total = (weighted / wsum) if (wsum > 0 and has_fundamental_pillar) else None
        if total is not None:
            total = max(0.0, min(100.0, float(total)))

        out[sym] = FundamentalScoreResult(
            fundamental_score=total,
            quality_score=quality,
            valuation_score=valuation,
            growth_score=growth,
            governance_score=governance,
            delivery_score=delivery,
            data_coverage=round(wsum, 4),
        )

    return out
