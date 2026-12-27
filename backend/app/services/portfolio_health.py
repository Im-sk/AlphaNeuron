"""Portfolio performance data-quality checks (NAV, index continuity, WTD sanity)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import PortfolioNavDaily
from ..schemas.common import PortfolioDataHealth, PortfolioDataHealthIssue
from .nav_daily import MAX_SANE_DAILY_RETURN_PCT, _eod_through_date, nav_data_sane, nav_scope_key
from .performance import RANGE_TO_DAYS, compute_performance, invalidate_performance_cache
from .portfolio import _resolve_account_ids, compute_summary

# Weekly move above this is almost always a data bug (index vs ₹ mix-up).
MAX_SANE_WTD_PCT = 50.0
# Live MTM vs prior EOD MTM — matches performance.py capital-event guard.
MAX_SANE_MTM_DRIFT_PCT = 15.0


def _wtd_from_index_points(
    points: list,
    day_pnl_pct: Optional[float],
) -> Optional[float]:
    """Mirror frontend portfolioWtdFromPerfPoints (index-only)."""
    today = date.today()
    if today.weekday() >= 5:
        return 0.0

    indexed = [
        (p.date, float(p.portfolio_index))
        for p in points
        if p.portfolio_index is not None
    ]
    if not indexed:
        return None
    indexed.sort(key=lambda x: x[0])

    monday = today
    while monday.weekday() != 0:
        monday -= timedelta(days=1)

    anchor = None
    for d, v in reversed(indexed):
        if d < monday:
            anchor = (d, v)
            break
    if anchor is None or anchor[1] <= 0:
        return None

    last_d, last_v = indexed[-1]
    latest_v = last_v
    if last_d < today and day_pnl_pct is not None:
        latest_v = last_v * (1.0 + float(day_pnl_pct) / 100.0)

    return (latest_v / anchor[1] - 1.0) * 100.0


def check_portfolio_data_health(
    db: Session,
    accounts_param: str = "all",
    *,
    force_refresh: bool = False,
) -> PortfolioDataHealth:
    """Run defined sanity rules; safe to call from API and scheduled jobs."""
    if force_refresh:
        invalidate_performance_cache(accounts_param)

    issues: list[PortfolioDataHealthIssue] = []
    account_ids = _resolve_account_ids(db, accounts_param)
    through = _eod_through_date()
    scope = nav_scope_key(db, account_ids)

    latest_nav = db.scalar(
        select(PortfolioNavDaily)
        .where(PortfolioNavDaily.account_scope == scope)
        .order_by(PortfolioNavDaily.nav_date.desc())
        .limit(1)
    )
    last_nav_date: Optional[date] = latest_nav.nav_date if latest_nav else None

    if last_nav_date is None:
        issues.append(
            PortfolioDataHealthIssue(
                code="nav_empty",
                severity="error",
                message="No EOD NAV history stored yet.",
            )
        )
    elif last_nav_date < through:
        issues.append(
            PortfolioDataHealthIssue(
                code="nav_stale",
                severity="warning",
                message=f"EOD NAV last updated {last_nav_date.isoformat()}; expected through {through.isoformat()}.",
                detail={"last_nav_date": last_nav_date.isoformat(), "expected_through": through.isoformat()},
            )
        )

    start = through - timedelta(days=RANGE_TO_DAYS.get("1M", 30) or 30)
    if account_ids and not nav_data_sane(db, account_ids, start, through):
        issues.append(
            PortfolioDataHealthIssue(
                code="nav_sanity_failed",
                severity="error",
                message="Stored NAV failed sanity checks (gap, >12% day, or chain drift).",
                detail={"max_daily_return_pct": MAX_SANE_DAILY_RETURN_PCT},
            )
        )

    summary = compute_summary(db, accounts_param)
    perf = compute_performance(db, accounts_param, "1M")
    today = date.today()
    today_pt = next((p for p in perf.points if p.date == today), None)
    last_indexed = next(
        (p for p in reversed(perf.points) if p.portfolio_index is not None),
        None,
    )

    if today.weekday() < 5 and today_pt is not None and today_pt.portfolio_index is None:
        issues.append(
            PortfolioDataHealthIssue(
                code="index_missing_today",
                severity="warning",
                message="Today's return index is missing (chart may end yesterday).",
                detail={
                    "return_method": perf.return_method,
                    "last_indexed_date": last_indexed.date.isoformat() if last_indexed else None,
                },
            )
        )

    if latest_nav and summary.current_value > 0 and float(latest_nav.holdings_mtm or 0) > 0:
        drift_pct = abs(summary.current_value / float(latest_nav.holdings_mtm) - 1.0) * 100.0
        if drift_pct > MAX_SANE_MTM_DRIFT_PCT:
            issues.append(
                PortfolioDataHealthIssue(
                    code="capital_event_today",
                    severity="info",
                    message=(
                        f"Live portfolio value differs from last EOD by {drift_pct:.1f}% "
                        "(likely new capital or large buy). Return index uses session % instead of MTM ratio."
                    ),
                    detail={"mtm_drift_pct": round(drift_pct, 2)},
                )
            )

    wtd = _wtd_from_index_points(perf.points, summary.day_pnl_pct)
    if wtd is not None and abs(wtd) > MAX_SANE_WTD_PCT:
        issues.append(
            PortfolioDataHealthIssue(
                code="wtd_implausible",
                severity="error",
                message=f"Computed week-to-date return ({wtd:.1f}%) exceeds sanity limit.",
                detail={"wtd_pct": round(wtd, 4)},
            )
        )

    ok = not any(i.severity == "error" for i in issues)
    return PortfolioDataHealth(
        ok=ok,
        issues=issues,
        last_nav_date=last_nav_date,
        expected_nav_through=through,
        return_method=perf.return_method,
        wtd_pct=round(wtd, 4) if wtd is not None else None,
    )
