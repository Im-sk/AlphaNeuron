"""Portfolio risk vs NIFTY 50: beta, Jensen's alpha, Sharpe, Sortino, Treynor,
Calmar, max drawdown and up/down capture.

Uses stored EOD daily returns from ``portfolio_nav_daily`` — these reflect your
actual portfolio weights each session (every holding's contribution), not a
simple average of per-stock Yahoo betas.

Data source: local DB only (no Screener / external API dependency).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import PortfolioNavDaily
from .nav_daily import _eod_through_date, clip_start_to_trusted_nav, nav_scope_key
from .performance import RANGE_TO_DAYS

MIN_DAYS_SHOW = 5
MIN_DAYS_RELIABLE = 20
TRADING_DAYS_PER_YEAR = 252


@dataclass
class PortfolioRiskMetrics:
    range_key: str
    trading_days: int
    reliable: bool
    portfolio_beta: Optional[float] = None
    jensen_alpha_pct: Optional[float] = None
    portfolio_return_pct: Optional[float] = None
    nifty_return_pct: Optional[float] = None
    sharpe_ratio: Optional[float] = None
    max_drawdown_pct: Optional[float] = None
    sortino_ratio: Optional[float] = None
    treynor_ratio_pct: Optional[float] = None
    calmar_ratio: Optional[float] = None
    upside_capture_pct: Optional[float] = None
    downside_capture_pct: Optional[float] = None
    risk_free_rate_annual_pct: float = 6.5

    def as_dict(self) -> dict:
        return {
            "risk_metrics_range": self.range_key,
            "risk_metrics_days": self.trading_days,
            "risk_metrics_reliable": self.reliable,
            "portfolio_beta": self.portfolio_beta,
            "jensen_alpha_pct": self.jensen_alpha_pct,
            "portfolio_return_pct": self.portfolio_return_pct,
            "nifty_return_pct": self.nifty_return_pct,
            "sharpe_ratio": self.sharpe_ratio,
            "max_drawdown_pct": self.max_drawdown_pct,
            "sortino_ratio": self.sortino_ratio,
            "treynor_ratio_pct": self.treynor_ratio_pct,
            "calmar_ratio": self.calmar_ratio,
            "upside_capture_pct": self.upside_capture_pct,
            "downside_capture_pct": self.downside_capture_pct,
            "risk_free_rate_annual_pct": self.risk_free_rate_annual_pct,
        }


def _window_start(range_key: str, end: date) -> date:
    rk = (range_key or "1Y").upper()
    days_back = RANGE_TO_DAYS.get(rk)
    if days_back is None:
        return clip_start_to_trusted_nav(end - timedelta(days=365))
    return clip_start_to_trusted_nav(end - timedelta(days=days_back))


def _compound_return(daily_decimals: list[float]) -> float:
    total = 1.0
    for r in daily_decimals:
        total *= 1.0 + r
    return total - 1.0


def _std_sample(values: list[float]) -> Optional[float]:
    n = len(values)
    if n < 2:
        return None
    mean = sum(values) / n
    var = sum((x - mean) ** 2 for x in values) / (n - 1)
    if var <= 1e-20:
        return None
    return math.sqrt(var)


def _annualized_sharpe(daily_returns: list[float], rf_annual_pct: float) -> Optional[float]:
    """Annualized Sharpe from daily decimal returns vs constant risk-free rate."""
    n = len(daily_returns)
    if n < 2:
        return None
    rf_daily = (1.0 + rf_annual_pct / 100.0) ** (1.0 / TRADING_DAYS_PER_YEAR) - 1.0
    excess = [r - rf_daily for r in daily_returns]
    std = _std_sample(excess)
    if std is None:
        return None
    mean_excess = sum(excess) / n
    return (mean_excess / std) * math.sqrt(TRADING_DAYS_PER_YEAR)


def _max_drawdown_pct(daily_returns: list[float]) -> Optional[float]:
    """Worst peak-to-trough loss (%) along compounded daily return path."""
    if not daily_returns:
        return None
    nav = 1.0
    peak = 1.0
    worst = 0.0
    for r in daily_returns:
        nav *= 1.0 + r
        if nav > peak:
            peak = nav
        if peak > 0:
            dd = (nav / peak - 1.0) * 100.0
            if dd < worst:
                worst = dd
    return round(worst, 4)


def _annualized_sortino(daily_returns: list[float], rf_annual_pct: float) -> Optional[float]:
    """Like Sharpe but only downside deviation penalises the score."""
    n = len(daily_returns)
    if n < 2:
        return None
    rf_daily = (1.0 + rf_annual_pct / 100.0) ** (1.0 / TRADING_DAYS_PER_YEAR) - 1.0
    excess = [r - rf_daily for r in daily_returns]
    downside_sq = sum(min(e, 0.0) ** 2 for e in excess) / n
    if downside_sq <= 1e-20:
        return None
    mean_excess = sum(excess) / n
    return (mean_excess / math.sqrt(downside_sq)) * math.sqrt(TRADING_DAYS_PER_YEAR)


def _annualize_return(period_return: float, n_days: int) -> float:
    if n_days <= 0:
        return 0.0
    return (1.0 + period_return) ** (TRADING_DAYS_PER_YEAR / n_days) - 1.0


def _capture_ratios(
    port: list[float], market: list[float]
) -> tuple[Optional[float], Optional[float]]:
    """Upside/downside capture: geometric mean daily return on NIFTY up/down days,
    portfolio vs market, ×100. >100 upside = amplifies rallies; <100 downside =
    cushions falls."""

    def _geo_mean(vals: list[float]) -> Optional[float]:
        if not vals:
            return None
        total = 1.0
        for v in vals:
            total *= 1.0 + v
        if total <= 0:
            return None
        return total ** (1.0 / len(vals)) - 1.0

    up_p = [port[i] for i in range(len(market)) if market[i] > 0]
    up_m = [market[i] for i in range(len(market)) if market[i] > 0]
    dn_p = [port[i] for i in range(len(market)) if market[i] < 0]
    dn_m = [market[i] for i in range(len(market)) if market[i] < 0]

    upside: Optional[float] = None
    downside: Optional[float] = None
    gp, gm = _geo_mean(up_p), _geo_mean(up_m)
    if gp is not None and gm is not None and abs(gm) > 1e-9:
        upside = round(gp / gm * 100.0, 2)
    gp, gm = _geo_mean(dn_p), _geo_mean(dn_m)
    if gp is not None and gm is not None and abs(gm) > 1e-9:
        downside = round(gp / gm * 100.0, 2)
    return upside, downside


def _regression_beta(port: list[float], market: list[float]) -> Optional[float]:
    n = len(port)
    if n < 2:
        return None
    mean_p = sum(port) / n
    mean_m = sum(market) / n
    cov = sum((port[i] - mean_p) * (market[i] - mean_m) for i in range(n)) / (n - 1)
    var_m = sum((market[i] - mean_m) ** 2 for i in range(n)) / (n - 1)
    if var_m <= 1e-14:
        return None
    return cov / var_m


def compute_portfolio_risk_metrics(
    db: Session,
    account_ids: list[int],
    range_key: str = "1Y",
) -> PortfolioRiskMetrics:
    """Beta + Jensen alpha from aligned portfolio vs NIFTY daily EOD returns."""
    rf_annual_pct = float(settings.risk_free_rate_annual_pct)
    rk = (range_key or "1Y").upper()
    end = _eod_through_date()
    start = _window_start(rk, end)
    scope = nav_scope_key(db, account_ids)

    rows = db.scalars(
        select(PortfolioNavDaily)
        .where(
            PortfolioNavDaily.account_scope == scope,
            PortfolioNavDaily.nav_date >= start,
            PortfolioNavDaily.nav_date <= end,
        )
        .order_by(PortfolioNavDaily.nav_date.asc())
    ).all()

    empty = PortfolioRiskMetrics(
        range_key=rk,
        trading_days=len(rows),
        reliable=False,
        risk_free_rate_annual_pct=rf_annual_pct,
    )
    if len(rows) < MIN_DAYS_SHOW:
        return empty

    rp = [float(r.daily_return_pct) / 100.0 for r in rows]
    rm = [float(r.nifty_daily_return_pct) / 100.0 for r in rows]
    n = len(rp)

    beta = _regression_beta(rp, rm)
    Rp = _compound_return(rp)
    Rm = _compound_return(rm)
    rf_annual = rf_annual_pct / 100.0
    rf_period = (1.0 + rf_annual) ** (n / TRADING_DAYS_PER_YEAR) - 1.0

    alpha_pct: Optional[float] = None
    if beta is not None:
        alpha = Rp - (rf_period + beta * (Rm - rf_period))
        alpha_pct = round(alpha * 100.0, 4)

    sharpe = _annualized_sharpe(rp, rf_annual_pct)
    max_dd = _max_drawdown_pct(rp)
    sortino = _annualized_sortino(rp, rf_annual_pct)

    rp_ann = _annualize_return(Rp, n)

    # Treynor needs a meaningful beta — near-zero beta makes the ratio explode.
    treynor: Optional[float] = None
    if beta is not None and abs(beta) >= 0.05:
        treynor = round((rp_ann - rf_annual) / beta * 100.0, 4)

    calmar: Optional[float] = None
    if max_dd is not None and abs(max_dd) >= 0.05:
        calmar = round(rp_ann * 100.0 / abs(max_dd), 4)

    upside_cap, downside_cap = _capture_ratios(rp, rm)

    return PortfolioRiskMetrics(
        range_key=rk,
        trading_days=n,
        reliable=n >= MIN_DAYS_RELIABLE,
        portfolio_beta=round(beta, 4) if beta is not None else None,
        jensen_alpha_pct=alpha_pct,
        portfolio_return_pct=round(Rp * 100.0, 4),
        nifty_return_pct=round(Rm * 100.0, 4),
        sharpe_ratio=round(sharpe, 4) if sharpe is not None else None,
        max_drawdown_pct=max_dd,
        sortino_ratio=round(sortino, 4) if sortino is not None else None,
        treynor_ratio_pct=treynor,
        calmar_ratio=calmar,
        upside_capture_pct=upside_cap,
        downside_capture_pct=downside_cap,
        risk_free_rate_annual_pct=rf_annual_pct,
    )
