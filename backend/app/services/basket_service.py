"""KPI basket equal-weight performance vs benchmark indices.

Curves use **only** the append-only KPI membership log (actual watchlist top-N per
refresh) plus OHLCV to chain returns — no synthetic pre-history. Results are cached
in `kpi_basket_cache_*` tables; see `basket_cache_job`.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, Optional

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from ..models import (
    KpiBasketCachePoint,
    KpiBasketCacheSnapshot,
    KpiBasketHolding,
    KpiBasketIndexDaily,
    KpiBasketMembershipLog,
    WatchlistItem,
)
from ..schemas.common import (
    BasketHolding,
    BasketPerformanceRequest,
    BasketPerformanceSeries,
    BasketPoint,
    BasketScoreInput,
    BasketSeries,
)
from .basket_reshuffle import (
    CADENCE_TRADING_DAYS,
    build_matrices,
    chain_curve_from_membership,
    subsample_membership_timeline,
)
from .basket_trend import trend_score_from_metric
from .market_data import clean_symbols, get_daily_ohlcv
from .momentum import get_watchlist_metrics
from .yfinance_client import get_historical_closes

logger = logging.getLogger(__name__)

BASKET_RANGE_DAYS: dict[str, int] = {
    "1M": 30,
    "3M": 90,
    "6M": 180,
    "1Y": 365,
}

NIFTY50_YF = "^NSEI"
SMALLCAP_YF_CHAIN: list[tuple[str, str]] = [
    ("^CNXSC", "NIFTY Smallcap 100"),
    ("MOSMALL250.NS", "Nifty Smallcap 250 ETF (proxy)"),
]
MIDCAP_YF_CHAIN: list[tuple[str, str]] = [
    ("^NSEMDCP150", "NIFTY Midcap 150"),
    ("^CNXMID", "NIFTY Midcap (CNXMID)"),
    ("^NSEMDCP50", "NIFTY Midcap 50"),
    ("^NSEMDCP100", "NIFTY Midcap 100"),
]


def _merge_scores(rows: Iterable[BasketScoreInput]) -> list[BasketScoreInput]:
    """Dedupe symbols; keep max score per field when duplicates appear."""
    acc: dict[str, dict[str, Optional[float]]] = {}
    for r in rows:
        s = (r.symbol or "").strip().upper()
        if not s:
            continue
        if s not in acc:
            acc[s] = {"m": r.momentum_score, "t": r.trend_score, "f": r.fundamental_score}
            continue
        for key, val in (
            ("m", r.momentum_score),
            ("t", r.trend_score),
            ("f", r.fundamental_score),
        ):
            if val is None:
                continue
            cur = acc[s][key]
            if cur is None or val > cur:
                acc[s][key] = val
    out: list[BasketScoreInput] = []
    for sym in sorted(acc.keys()):
        d = acc[sym]
        out.append(
            BasketScoreInput(
                symbol=sym,
                momentum_score=d["m"],
                trend_score=d["t"],
                fundamental_score=d["f"],
            )
        )
    return out


def build_basket_score_inputs_from_watchlists(db: Session) -> list[BasketScoreInput]:
    """All distinct watchlist symbols with momentum, trend (9-factor), and fundamental scores."""
    raw = db.scalars(select(WatchlistItem.symbol)).all()
    symbols = sorted({(s or "").strip().upper() for s in raw if (s or "").strip()})
    if not symbols:
        return []
    metrics = get_watchlist_metrics(db, symbols)
    out: list[BasketScoreInput] = []
    for m in metrics:
        out.append(
            BasketScoreInput(
                symbol=m.symbol,
                momentum_score=m.momentum_score,
                trend_score=trend_score_from_metric(m),
                fundamental_score=m.fundamental_score,
            )
        )
    return sorted(out, key=lambda x: x.symbol)


def _top_symbols_by_score(
    rows: list[BasketScoreInput],
    *,
    attr: str,
    top_n: int,
) -> list[str]:
    """Descending score, symbol ascending tie-break. Skip rows with null score."""
    scored: list[tuple[float, str]] = []
    for r in rows:
        v = getattr(r, attr)
        if v is None or not isinstance(v, (int, float)) or pd.isna(v):
            continue
        scored.append((float(v), r.symbol))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [sym for _, sym in scored[:top_n]]


def _closes_matrix(
    ohlcv_by_sym: dict[str, pd.DataFrame],
    symbols: list[str],
) -> pd.DataFrame:
    cols: dict[str, pd.Series] = {}
    for sym in symbols:
        df = ohlcv_by_sym.get(sym)
        if df is None or df.empty:
            continue
        if "Close" not in df.columns:
            continue
        s = df["Close"].dropna()
        if s.empty:
            continue
        cols[sym] = s
    if not cols:
        return pd.DataFrame()
    return pd.DataFrame(cols).sort_index()


def _equal_weight_index_100(closes: pd.DataFrame) -> pd.Series:
    """Equal-weight basket rebalanced implicitly daily; 100 = first aligned row."""
    if closes.empty or closes.shape[1] == 0:
        return pd.Series(dtype=float)
    filled = closes.sort_index().ffill()
    first_i: Optional[int] = None
    for i in range(len(filled)):
        row = filled.iloc[i]
        if row.notna().all() and (row > 0).all():
            first_i = i
            break
    if first_i is None:
        return pd.Series(dtype=float)
    sub = filled.iloc[first_i:]
    base = sub.iloc[0]
    rel = sub / base
    return rel.mean(axis=1) * 100.0


def _normalize_series_to_100(series: pd.Series) -> pd.Series:
    s = series.dropna()
    if s.empty:
        return pd.Series(dtype=float)
    first = float(s.iloc[0])
    if first == 0:
        return pd.Series(dtype=float)
    return (s / first) * 100.0


def _series_to_points_series(s: pd.Series) -> list[BasketPoint]:
    out: list[BasketPoint] = []
    for ts, val in s.items():
        d = ts.date() if hasattr(ts, "date") else ts
        if d.weekday() >= 5:  # strip Sat/Sun phantom forward-fill points
            continue
        if pd.isna(val):
            out.append(BasketPoint(date=d, index_value=None))
        else:
            out.append(BasketPoint(date=d, index_value=float(val)))
    return out


def _yahoo_closes_series(symbol: str, start: date, end: date) -> pd.Series:
    """Daily closes from Yahoo for one symbol in [start, end]."""
    start_dt = datetime.combine(start, time.min)
    df = get_historical_closes([symbol], start_dt, None)
    if df.empty:
        return pd.Series(dtype=float)
    if symbol in df.columns:
        s = df[symbol].dropna()
    elif len(df.columns) == 1:
        s = df.iloc[:, 0].dropna()
    else:
        return pd.Series(dtype=float)
    s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
    s = s[s.index >= pd.Timestamp(start)]
    s = s[s.index <= pd.Timestamp(end)]
    return s


def _resolve_midcap_series(start: date, end: date, warnings: list[str]) -> tuple[pd.Series, str]:
    for ysym, label in MIDCAP_YF_CHAIN:
        s = _yahoo_closes_series(ysym, start, end)
        if len(s) >= 10:
            if ysym != MIDCAP_YF_CHAIN[0][0]:
                warnings.append(
                    f"Midcap benchmark: using {label} ({ysym}) — primary Yahoo ticker unavailable."
                )
            return s, label
    warnings.append("No Midcap benchmark data from Yahoo after trying fallbacks.")
    return pd.Series(dtype=float), "NIFTY Midcap"


def _resolve_smallcap_series(start: date, end: date, warnings: list[str]) -> tuple[pd.Series, str]:
    for ysym, label in SMALLCAP_YF_CHAIN:
        s = _yahoo_closes_series(ysym, start, end)
        if len(s) >= 10:
            if ysym != SMALLCAP_YF_CHAIN[0][0]:
                warnings.append(
                    f"Smallcap benchmark: using {label} ({ysym}) — ^CNXSC history insufficient on Yahoo."
                )
            return s, label
    warnings.append("No Smallcap benchmark data from Yahoo after trying fallbacks.")
    return pd.Series(dtype=float), "NIFTY Smallcap"


def _compute_basket_performance_series(
    db: Session,
    merged: list[BasketScoreInput],
    top_n: int,
    range_key: str,
) -> BasketPerformanceSeries:
    warnings: list[str] = []
    rk = (range_key or "3M").upper()
    if rk not in BASKET_RANGE_DAYS:
        rk = "3M"
        warnings.append("Unknown range; defaulted to 3M.")

    top_n = max(1, min(int(top_n), 50))

    momentum_syms = _top_symbols_by_score(merged, attr="momentum_score", top_n=top_n)
    trend_syms = _top_symbols_by_score(merged, attr="trend_score", top_n=top_n)
    fund_syms = _top_symbols_by_score(merged, attr="fundamental_score", top_n=top_n)

    if not momentum_syms:
        warnings.append("Momentum basket empty — no symbols with momentum_score.")
    if not trend_syms:
        warnings.append("Trend basket empty — no symbols with trend_score.")
    if not fund_syms:
        warnings.append("Fundamental basket empty — no symbols with fundamental_score.")

    all_stock_syms = clean_symbols(set(momentum_syms) | set(trend_syms) | set(fund_syms))
    days_back = BASKET_RANGE_DAYS[rk]
    end = date.today()
    start = end - timedelta(days=days_back)
    lookback = days_back + 140

    ohlcv_by: dict[str, pd.DataFrame] = {}
    if all_stock_syms:
        ohlcv_by = get_daily_ohlcv(
            db,
            all_stock_syms,
            lookback_days=lookback,
            source="yahoo",
            force_refresh=False,
            serve_stale=True,
        )

    series_out: list[BasketSeries] = []

    def add_kpi_basket(bid: str, label: str, syms: list[str]) -> None:
        if not syms:
            series_out.append(
                BasketSeries(
                    id=bid,
                    label=label,
                    basket_type="kpi",
                    symbols=[],
                    points=[],
                )
            )
            return
        mat = _closes_matrix(ohlcv_by, syms)
        mat = mat.loc[mat.index >= pd.Timestamp(start)] if not mat.empty else mat
        mat = mat.loc[mat.index <= pd.Timestamp(end)] if not mat.empty else mat
        curve = _equal_weight_index_100(mat)
        if curve.empty:
            missing = [s for s in syms if s not in ohlcv_by or ohlcv_by[s].empty]
            if missing:
                warnings.append(f"{label}: insufficient OHLCV for {', '.join(missing[:8])}.")
            series_out.append(
                BasketSeries(id=bid, label=label, basket_type="kpi", symbols=syms, points=[])
            )
            return
        pts = _series_to_points_series(curve)
        series_out.append(
            BasketSeries(id=bid, label=label, basket_type="kpi", symbols=syms, points=pts)
        )

    add_kpi_basket("momentum", f"Momentum top-{top_n}", momentum_syms)
    add_kpi_basket("trend", f"Trend top-{top_n}", trend_syms)
    add_kpi_basket("fundamental", f"Fundamental top-{top_n}", fund_syms)

    series_out.extend(_benchmark_series_list(start, end, warnings))

    as_of = datetime.now(timezone.utc)
    return BasketPerformanceSeries(
        range=rk,
        top_n=top_n,
        cadence="W",
        series=series_out,
        warnings=warnings,
        as_of=as_of,
        cache_hit=False,
        cached_at=None,
        next_refresh_hint=None,
    )


def _benchmark_series_list(start: date, end: date, warnings: list[str]) -> list[BasketSeries]:
    """NIFTY 50 / Midcap / Smallcap series normalized to base 100 over [start, end]."""
    out: list[BasketSeries] = []

    s50 = _yahoo_closes_series(NIFTY50_YF, start, end)
    norm50 = _normalize_series_to_100(s50)
    pts50 = _series_to_points_series(norm50) if not norm50.empty else []
    if not pts50:
        warnings.append(f"No benchmark data for NIFTY 50 ({NIFTY50_YF}).")
    out.append(
        BasketSeries(
            id="nifty50",
            label="NIFTY 50",
            basket_type="benchmark",
            symbols=None,
            points=pts50,
            method="benchmark",
        )
    )

    mid_s, mid_label = _resolve_midcap_series(start, end, warnings)
    norm_mid = _normalize_series_to_100(mid_s)
    pts_mid = _series_to_points_series(norm_mid) if not norm_mid.empty else []
    if not pts_mid:
        warnings.append("No Midcap benchmark points in range.")
    out.append(
        BasketSeries(
            id="nifty_midcap150",
            label=mid_label,
            basket_type="benchmark",
            symbols=None,
            points=pts_mid,
            method="benchmark",
        )
    )

    sc_s, sc_label = _resolve_smallcap_series(start, end, warnings)
    norm_sc = _normalize_series_to_100(sc_s)
    pts_sc = _series_to_points_series(norm_sc) if not norm_sc.empty else []
    if not pts_sc:
        warnings.append("No Smallcap benchmark points in range.")
    out.append(
        BasketSeries(
            id="nifty_smallcap100",
            label=sc_label,
            basket_type="benchmark",
            symbols=None,
            points=pts_sc,
            method="benchmark",
        )
    )
    return out


def compute_basket_performance(db: Session, body: BasketPerformanceRequest) -> BasketPerformanceSeries:
    """On-demand compute from client-supplied scores (legacy / debug)."""
    merged = _merge_scores(body.scores)
    return _compute_basket_performance_series(db, merged, body.top_n, body.range)


def normalize_cadence(cadence: Optional[str]) -> str:
    """Map user/legacy cadence strings to canonical 'W' | '2W' | 'M'."""
    c = (cadence or "W").upper().replace(" ", "").replace("-", "")
    aliases = {
        "W": "W", "1W": "W", "WEEKLY": "W", "WEEK": "W",
        "2W": "2W", "BIWEEKLY": "2W", "FORTNIGHTLY": "2W", "10D": "2W",
        "M": "M", "MONTHLY": "M", "MONTH": "M", "1M": "M",
    }
    mapped = aliases.get(c, c)
    return mapped if mapped in CADENCE_TRADING_DAYS else "W"


def _watchlist_universe_symbols(db: Session) -> list[str]:
    raw = db.scalars(select(WatchlistItem.symbol)).all()
    return clean_symbols(sorted({(s or "").strip().upper() for s in raw if (s or "").strip()}))


def current_top_n_by_kpi(db: Session, top_n: int) -> dict[str, list[str]]:
    """Today's top-N per KPI from live watchlist scores (for the forward log)."""
    tn = max(1, min(int(top_n), 50))
    scored = build_basket_score_inputs_from_watchlists(db)
    return {
        "momentum": _top_symbols_by_score(scored, attr="momentum_score", top_n=tn),
        "trend": _top_symbols_by_score(scored, attr="trend_score", top_n=tn),
        "fundamental": _top_symbols_by_score(scored, attr="fundamental_score", top_n=tn),
    }


def load_membership_log(db: Session, series_id: str, top_n: int) -> list[tuple[date, list[str]]]:
    """Forward record of a KPI's top-N over time (oldest first)."""
    rows = db.scalars(
        select(KpiBasketMembershipLog)
        .where(
            KpiBasketMembershipLog.series_id == series_id,
            KpiBasketMembershipLog.top_n == top_n,
        )
        .order_by(KpiBasketMembershipLog.log_date)
    ).all()
    out: list[tuple[date, list[str]]] = []
    for r in rows:
        try:
            syms = list(json.loads(r.symbols_json))
        except (TypeError, ValueError):
            syms = []
        out.append((r.log_date, syms))
    return out


def record_membership_log(
    db: Session,
    *,
    momentum: list[str],
    trend: list[str],
    fundamental: list[str],
    top_n: int,
    log_date: Optional[date] = None,
) -> None:
    """Append today's top-N per KPI (idempotent per day/series/top_n)."""
    d = log_date or date.today()
    for sid, syms in (
        ("momentum", momentum),
        ("trend", trend),
        ("fundamental", fundamental),
    ):
        payload = json.dumps(list(syms or []))
        existing = db.scalar(
            select(KpiBasketMembershipLog).where(
                KpiBasketMembershipLog.log_date == d,
                KpiBasketMembershipLog.series_id == sid,
                KpiBasketMembershipLog.top_n == top_n,
            )
        )
        if existing is None:
            db.add(
                KpiBasketMembershipLog(
                    log_date=d, series_id=sid, top_n=top_n, symbols_json=payload
                )
            )
        else:
            existing.symbols_json = payload


def _active_basket_symbols(subsampled: list[tuple[date, list[str]]], cad: str) -> list[str]:
    """Return the symbols for the basket that is *currently active* for ``cad``.

    The subsampled timeline always appends the most recent log entry as its last
    point (for chart continuity).  When that last entry is within the current
    cadence period (i.e., < cad_step trading days since the previous rebalance),
    the basket hasn't actually turned over yet — the second-to-last entry is the
    one being held.  For the selected cadence use that entry instead.
    """
    if not subsampled:
        return []
    if len(subsampled) == 1:
        return subsampled[-1][1]
    step = CADENCE_TRADING_DAYS.get(cad, 5)
    last_d, last_syms = subsampled[-1]
    prev_d, prev_syms = subsampled[-2]
    # Count trading days between prev and last
    td = sum(1 for i in range(1, (last_d - prev_d).days + 1)
             if (prev_d + timedelta(days=i)).weekday() < 5)
    if td < step:
        # Last entry is a force-appended "within-period" weekly snapshot;
        # the basket for this cadence is still prev_syms.
        return prev_syms
    return last_syms


def _kpi_series_from_membership_log(
    db: Session,
    closes: pd.DataFrame,
    *,
    series_id: str,
    label: str,
    top_n: int,
    start: date,
    end: date,
    cad: str,
    warnings: list[str],
) -> BasketSeries:
    """Chained curve only from saved actual KPI top-N snapshots — no synthetic past."""
    timeline = load_membership_log(db, series_id, top_n)
    if not timeline:
        warnings.append(
            f"{label}: no saved KPI ranking history yet. After the server records at least two "
            f"snapshots of your actual top-{top_n} from watchlist metrics, this line appears."
        )
        return BasketSeries(
            id=series_id,
            label=label,
            basket_type="kpi",
            symbols=[],
            points=[],
            holdings=[],
            method="log_pending",
        )

    subsampled = subsample_membership_timeline(timeline, closes, cad)
    if len(subsampled) < 2:
        warnings.append(
            f"{label}: need at least two KPI ranking snapshots for a reshuffled curve "
            f"(have {len(timeline)} in the log). This line is omitted to avoid misleading comparisons."
        )
        latest = timeline[-1][1] if timeline else []
        return BasketSeries(
            id=series_id,
            label=label,
            basket_type="kpi",
            symbols=latest,
            points=[],
            holdings=[BasketHolding(rebalance_date=d, symbols=s) for d, s in timeline],
            method="log_pending",
        )

    pairs = chain_curve_from_membership(closes, subsampled)
    pairs = [(d, v) for d, v in pairs if start <= d <= end]
    if not pairs:
        warnings.append(
            f"{label}: membership history does not overlap the selected date range yet "
            "(no curve in this range)."
        )
        return BasketSeries(
            id=series_id,
            label=label,
            basket_type="kpi",
            symbols=subsampled[-1][1],
            points=[],
            holdings=[BasketHolding(rebalance_date=d, symbols=s) for d, s in subsampled],
            method="log_pending",
        )

    base = float(pairs[0][1]) or 100.0
    pts = [BasketPoint(date=d, index_value=(float(v) / base) * 100.0) for d, v in pairs]
    holds = [BasketHolding(rebalance_date=d, symbols=s) for d, s in subsampled]
    return BasketSeries(
        id=series_id,
        label=label,
        basket_type="kpi",
        symbols=_active_basket_symbols(subsampled, cad),
        points=pts,
        holdings=holds,
        method="reshuffle",
    )


def compute_reshuffled_basket_performance(
    db: Session,
    top_n: int,
    range_key: str,
    cadence: str,
    *,
    benchmark_series: Optional[list[BasketSeries]] = None,
) -> BasketPerformanceSeries:
    """Chained baskets from **actual** KPI membership log only (no synthetic past).

    Pass ``benchmark_series`` to reuse a pre-fetched set of benchmark curves
    across multiple (top_n, cadence) calls for the same range, avoiding
    duplicate Yahoo requests that can return inconsistent/partial data.
    """
    warnings: list[str] = []
    rk = (range_key or "3M").upper()
    if rk not in BASKET_RANGE_DAYS:
        rk = "3M"
        warnings.append("Unknown range; defaulted to 3M.")
    cad = normalize_cadence(cadence)
    tn = max(1, min(int(top_n), 50))

    days_back = BASKET_RANGE_DAYS[rk]
    end = date.today()
    start = end - timedelta(days=days_back)

    timelines = [
        load_membership_log(db, sid, tn) for sid in ("momentum", "trend", "fundamental")
    ]
    all_log_dates = [d for tl in timelines for d, _ in tl]
    universe = _watchlist_universe_symbols(db)
    log_syms: set[str] = set()
    for tl in timelines:
        for _, syms in tl:
            log_syms.update(syms)
    all_syms = clean_symbols(list(log_syms | set(universe)))

    if all_log_dates:
        log_start = min(all_log_dates)
        lookback_days = max((end - log_start).days + 60, days_back + 30)
    else:
        lookback_days = days_back + 30

    ohlcv_by: dict[str, pd.DataFrame] = {}
    if all_syms:
        ohlcv_by = get_daily_ohlcv(
            db,
            all_syms,
            lookback_days=lookback_days,
            source="yahoo",
            force_refresh=False,
            serve_stale=True,
        )
    closes, _vols = build_matrices(ohlcv_by, all_syms)

    if not all_log_dates:
        warnings.append(
            "KPI basket lines are hidden until membership history exists: each refresh records your "
            f"actual watchlist top-{tn} by Momentum, Trend, and Fundamental. Benchmarks and portfolio "
            "still show for context."
        )

    series_out: list[BasketSeries] = []
    for sid, label in (
        ("momentum", f"Momentum top-{tn}"),
        ("trend", f"Trend top-{tn}"),
        ("fundamental", f"Fundamental top-{tn}"),
    ):
        series_out.append(
            _kpi_series_from_membership_log(
                db,
                closes,
                series_id=sid,
                label=label,
                top_n=tn,
                start=start,
                end=end,
                cad=cad,
                warnings=warnings,
            )
        )

    if benchmark_series is not None:
        series_out.extend(benchmark_series)
    else:
        series_out.extend(_benchmark_series_list(start, end, warnings))

    as_of = datetime.now(timezone.utc)
    return BasketPerformanceSeries(
        range=rk,
        top_n=tn,
        cadence=cad,
        series=series_out,
        warnings=warnings,
        as_of=as_of,
        cache_hit=False,
        cached_at=None,
        next_refresh_hint=None,
    )


def load_basket_cache(
    db: Session, range_key: str, top_n: int, cadence: str = "W"
) -> Optional[BasketPerformanceSeries]:
    rk = range_key.upper()
    tn = max(1, min(int(top_n), 50))
    cad = normalize_cadence(cadence)
    snap = db.scalars(
        select(KpiBasketCacheSnapshot)
        .where(
            KpiBasketCacheSnapshot.range_key == rk,
            KpiBasketCacheSnapshot.top_n == tn,
            KpiBasketCacheSnapshot.cadence == cad,
        )
        .order_by(KpiBasketCacheSnapshot.cached_at.desc())
        .limit(1)
    ).first()
    if snap is None:
        return None
    try:
        meta = json.loads(snap.series_meta_json)
    except (TypeError, ValueError):
        meta = []
    warn: list[str] = []
    if snap.warnings_json:
        try:
            warn = list(json.loads(snap.warnings_json))
        except (TypeError, ValueError):
            warn = []

    rows = db.scalars(
        select(KpiBasketCachePoint)
        .where(KpiBasketCachePoint.snapshot_id == snap.id)
        .order_by(KpiBasketCachePoint.series_id, KpiBasketCachePoint.trade_date)
    ).all()
    by_series: dict[str, list[BasketPoint]] = {}
    for row in rows:
        by_series.setdefault(row.series_id, []).append(
            BasketPoint(date=row.trade_date, index_value=row.index_value)
        )

    hold_rows = db.scalars(
        select(KpiBasketHolding)
        .where(KpiBasketHolding.snapshot_id == snap.id)
        .order_by(KpiBasketHolding.series_id, KpiBasketHolding.rebalance_date)
    ).all()
    holds_by_series: dict[str, list[BasketHolding]] = {}
    for hr in hold_rows:
        try:
            syms = list(json.loads(hr.symbols_json))
        except (TypeError, ValueError):
            syms = []
        holds_by_series.setdefault(hr.series_id, []).append(
            BasketHolding(rebalance_date=hr.rebalance_date, symbols=syms)
        )

    series: list[BasketSeries] = []
    for m in meta:
        sid = m.get("id") or ""
        series.append(
            BasketSeries(
                id=sid,
                label=m.get("label") or sid,
                basket_type=m.get("basket_type") or "kpi",
                symbols=m.get("symbols"),
                points=by_series.get(sid, []),
                holdings=holds_by_series.get(sid, []),
                method=m.get("method"),
            )
        )

    return BasketPerformanceSeries(
        range=rk,
        top_n=tn,
        cadence=cad,
        series=series,
        warnings=warn,
        as_of=snap.cached_at,
        cache_hit=True,
        cached_at=snap.cached_at,
        next_refresh_hint=None,
    )


def store_basket_cache(db: Session, result: BasketPerformanceSeries) -> None:
    """Persist one snapshot + points + holdings; drop older rows for same key."""
    rk = result.range.upper()
    tn = result.top_n
    cad = normalize_cadence(result.cadence)
    meta = [
        {
            "id": s.id,
            "label": s.label,
            "basket_type": s.basket_type,
            "symbols": s.symbols,
            "method": s.method,
        }
        for s in result.series
    ]
    snap = KpiBasketCacheSnapshot(
        range_key=rk,
        top_n=tn,
        cadence=cad,
        cached_at=result.as_of,
        warnings_json=json.dumps(result.warnings),
        series_meta_json=json.dumps(meta),
    )
    db.add(snap)
    db.flush()

    point_rows: list[KpiBasketCachePoint] = []
    hold_rows: list[KpiBasketHolding] = []
    for s in result.series:
        for p in s.points:
            point_rows.append(
                KpiBasketCachePoint(
                    snapshot_id=snap.id,
                    series_id=s.id,
                    trade_date=p.date,
                    index_value=p.index_value,
                )
            )
        for h in s.holdings:
            hold_rows.append(
                KpiBasketHolding(
                    snapshot_id=snap.id,
                    series_id=s.id,
                    rebalance_date=h.rebalance_date,
                    symbols_json=json.dumps(list(h.symbols or [])),
                )
            )
    chunk = 2500
    for i in range(0, len(point_rows), chunk):
        db.add_all(point_rows[i : i + chunk])
    for i in range(0, len(hold_rows), chunk):
        db.add_all(hold_rows[i : i + chunk])
    db.flush()

    # Explicitly remove superseded snapshots and their dependents. SQLite does not
    # enforce ON DELETE CASCADE unless PRAGMA foreign_keys=ON, so clean up by hand.
    old_ids = db.scalars(
        select(KpiBasketCacheSnapshot.id).where(
            KpiBasketCacheSnapshot.range_key == rk,
            KpiBasketCacheSnapshot.top_n == tn,
            KpiBasketCacheSnapshot.cadence == cad,
            KpiBasketCacheSnapshot.id != snap.id,
        )
    ).all()
    if old_ids:
        db.execute(
            delete(KpiBasketCachePoint).where(KpiBasketCachePoint.snapshot_id.in_(old_ids))
        )
        db.execute(
            delete(KpiBasketHolding).where(KpiBasketHolding.snapshot_id.in_(old_ids))
        )
        db.execute(
            delete(KpiBasketCacheSnapshot).where(KpiBasketCacheSnapshot.id.in_(old_ids))
        )

    _upsert_kpi_basket_index_daily(db, result)


def _upsert_kpi_basket_index_daily(db: Session, result: BasketPerformanceSeries) -> None:
    """Persist KPI basket (momentum/trend/fundamental) daily points for long-run analytics."""
    bind = db.get_bind()
    if bind is None or bind.dialect.name != "sqlite":
        return

    rk = result.range.upper()
    tn = result.top_n
    cad = normalize_cadence(result.cadence or "W")
    recorded = result.as_of or datetime.now(timezone.utc)
    kpi_ids = frozenset({"momentum", "trend", "fundamental"})

    for s in result.series:
        if s.id not in kpi_ids:
            continue
        for p in s.points:
            if p.date is None:
                continue
            insert_stmt = sqlite_insert(KpiBasketIndexDaily).values(
                trade_date=p.date,
                series_id=s.id,
                top_n=tn,
                cadence=cad,
                range_key=rk,
                index_value=p.index_value,
                recorded_at=recorded,
            )
            upsert = insert_stmt.on_conflict_do_update(
                index_elements=[
                    "trade_date",
                    "series_id",
                    "top_n",
                    "cadence",
                    "range_key",
                ],
                set_={
                    "index_value": insert_stmt.excluded.index_value,
                    "recorded_at": insert_stmt.excluded.recorded_at,
                },
            )
            db.execute(upsert)


def any_kpi_basket_cache_exists(db: Session) -> bool:
    return db.scalar(select(KpiBasketCacheSnapshot.id).limit(1)) is not None


def membership_log_entry_count(db: Session) -> int:
    """Total rows in the membership log across all series/top_n."""
    from sqlalchemy import func as sqlfunc
    return db.scalar(sqlfunc.count(KpiBasketMembershipLog.id)) or 0  # type: ignore[return-value]


def backfill_basket_membership_log(db: Session, top_n: int) -> dict[str, int]:
    """One-time historical backfill using price-only scoring (Option B).

    Momentum and Trend baskets are reconstructed by recomputing factor scores at
    each historical weekly rebalance date using the cached OHLCV data.

    Fundamental basket is backfilled using today's fundamental scores at each
    historical rebalance date (best-effort approximation — no historical
    fundamental data is available).

    All inserts are idempotent: existing log entries for a given
    (log_date, series_id, top_n) are left untouched so forward live data is
    never overwritten.
    """
    from .basket_reshuffle import MAX_FACTOR_LOOKBACK_DAYS, reconstruct_kpi_baskets

    tn = max(1, min(int(top_n), 50))
    range_days = BASKET_RANGE_DAYS["1Y"]  # backfill up to 1Y of history
    lookback_days = range_days + MAX_FACTOR_LOOKBACK_DAYS + 60

    universe = _watchlist_universe_symbols(db)
    if not universe:
        logger.info("Basket backfill: no watchlist symbols found, skipping.")
        return {"momentum": 0, "trend": 0, "fundamental": 0}

    ohlcv_by = get_daily_ohlcv(
        db,
        universe,
        lookback_days=lookback_days,
        source="yahoo",
        force_refresh=False,
        serve_stale=True,
    )
    closes, vols = build_matrices(ohlcv_by, universe)
    if closes.empty or closes.shape[0] < 10:
        logger.warning("Basket backfill: insufficient OHLCV for price-based scoring.")
        return {"momentum": 0, "trend": 0, "fundamental": 0}

    # Reconstruct weekly momentum + trend timelines from OHLCV
    recon = reconstruct_kpi_baskets(
        closes, vols, None, top_n=tn, range_days=range_days, cadence="W"
    )

    # Today's fundamental scores used as a static proxy for all historical dates
    scored = build_basket_score_inputs_from_watchlists(db)
    fund_top = _top_symbols_by_score(scored, attr="fundamental_score", top_n=tn)

    inserted: dict[str, int] = {"momentum": 0, "trend": 0, "fundamental": 0}

    # Insert momentum and trend historical entries
    for series_id in ("momentum", "trend"):
        for log_date, syms in recon[series_id]["holdings"]:
            existing = db.scalar(
                select(KpiBasketMembershipLog).where(
                    KpiBasketMembershipLog.log_date == log_date,
                    KpiBasketMembershipLog.series_id == series_id,
                    KpiBasketMembershipLog.top_n == tn,
                )
            )
            if existing is None:
                db.add(
                    KpiBasketMembershipLog(
                        log_date=log_date,
                        series_id=series_id,
                        top_n=tn,
                        symbols_json=json.dumps(syms),
                    )
                )
                inserted[series_id] += 1

    # Insert fundamental entries at same rebalance dates using today's static scores
    for log_date, _ in recon["momentum"]["holdings"]:
        existing = db.scalar(
            select(KpiBasketMembershipLog).where(
                KpiBasketMembershipLog.log_date == log_date,
                KpiBasketMembershipLog.series_id == "fundamental",
                KpiBasketMembershipLog.top_n == tn,
            )
        )
        if existing is None:
            db.add(
                KpiBasketMembershipLog(
                    log_date=log_date,
                    series_id="fundamental",
                    top_n=tn,
                    symbols_json=json.dumps(fund_top),
                )
            )
            inserted["fundamental"] += 1

    db.commit()
    logger.info(
        "Basket backfill top-%s complete: momentum=%s trend=%s fundamental=%s (proxy) new entries.",
        tn,
        inserted["momentum"],
        inserted["trend"],
        inserted["fundamental"],
    )
    return inserted


def basket_cache_refresh_hint() -> str:
    """Human-readable hint for when the server-side basket cache refreshes."""
    from ..config import settings

    if settings.kpi_basket_cache_refresh_minutes <= 0:
        return "Server-side KPI basket cache refresh is disabled (set KPI_BASKET_CACHE_REFRESH_MINUTES > 0)."
    hint = (
        f"Basket curves are precomputed about every {settings.kpi_basket_cache_refresh_minutes} minutes "
        f"Mon–Fri {settings.kpi_basket_cache_start_hour_ist:02d}:{settings.kpi_basket_cache_start_minute_ist:02d}–"
        f"{settings.kpi_basket_cache_end_hour_ist:02d}:{settings.kpi_basket_cache_end_minute_ist:02d} IST."
    )
    if settings.kpi_basket_cache_eod_force_enabled:
        hint += (
            f" Post-close rebuild Mon–Fri ~{settings.kpi_basket_cache_eod_force_hour_ist:02d}:"
            f"{settings.kpi_basket_cache_eod_force_minute_ist:02d} IST."
        )
    return hint


def _repair_empty_benchmarks(result: BasketPerformanceSeries, db: Session) -> BasketPerformanceSeries:
    """If cached benchmarks have no points (stale Yahoo failure), refetch once."""
    _ = db  # reserved for future DB-backed index cache
    if not any(s.basket_type == "benchmark" and not s.points for s in result.series):
        return result
    rk = result.range.upper()
    days_back = BASKET_RANGE_DAYS.get(rk, 90)
    end = date.today()
    start = end - timedelta(days=days_back)
    bench_warnings: list[str] = []
    fresh = _benchmark_series_list(start, end, bench_warnings)
    fresh_by_id = {s.id: s for s in fresh}
    updated: list[BasketSeries] = []
    repaired = False
    for s in result.series:
        if s.basket_type == "benchmark" and not s.points:
            repl = fresh_by_id.get(s.id)
            if repl and repl.points:
                updated.append(repl)
                repaired = True
                continue
        updated.append(s)
    if not repaired:
        return result
    new_warnings = list(result.warnings)
    for w in bench_warnings:
        if w not in new_warnings:
            new_warnings.append(w)
    return result.model_copy(update={"series": updated, "warnings": new_warnings})


def get_basket_performance_cached(
    db: Session,
    range_key: str,
    top_n: int,
    cadence: str = "W",
    *,
    next_refresh_hint: Optional[str] = None,
) -> BasketPerformanceSeries:
    """Read DB cache; on miss compute the reshuffling baskets, store, return."""
    rk = (range_key or "3M").upper()
    tn = max(1, min(int(top_n), 50))
    cad = normalize_cadence(cadence)
    hint = next_refresh_hint or basket_cache_refresh_hint()
    cached = load_basket_cache(db, rk, tn, cad)
    if cached is not None:
        result = cached.model_copy(update={"next_refresh_hint": hint})
    else:
        out = compute_reshuffled_basket_performance(db, tn, rk, cad)
        store_basket_cache(db, out)
        db.commit()
        reloaded = load_basket_cache(db, rk, tn, cad)
        result = (reloaded or out).model_copy(
            update={"cache_hit": cached is not None, "next_refresh_hint": hint}
        )

    # Attach live_symbols: today's top-N from fresh scores, so the frontend can
    # always show the yellow "if reshuffle today" signal regardless of whether
    # the cadence-aligned reshuffle just happened.
    try:
        live = current_top_n_by_kpi(db, tn)
        updated_series = []
        for s in result.series:
            if s.basket_type == "kpi" and s.id in live:
                updated_series.append(s.model_copy(update={"live_symbols": live[s.id]}))
            else:
                updated_series.append(s)
        result = result.model_copy(update={"series": updated_series})
    except Exception:
        pass  # never block the response for a live-score annotation failure

    result = _repair_empty_benchmarks(result, db)

    return result
