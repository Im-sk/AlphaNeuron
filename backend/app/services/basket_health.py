"""KPI basket cache data-quality checks (series completeness, cadence sanity, cache age)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import KpiBasketCacheSnapshot
from ..schemas.common import (
    BasketDataHealth,
    BasketPerformanceSeries,
    PortfolioDataHealthIssue,
)
from .basket_service import load_basket_cache, membership_log_entry_count

IST = ZoneInfo("Asia/Kolkata")

RANGES = ("1M", "3M", "6M", "1Y")
TOP_NS = (5, 7)
CADENCES = ("W", "2W", "M")

KPI_SERIES_IDS = ("momentum", "trend", "fundamental")
BENCHMARK_SERIES_IDS = ("nifty50", "nifty_midcap150", "nifty_smallcap100")
MIN_MEMBERSHIP_LOG_ENTRIES = 2
# Two trading days of slack beyond the configured refresh interval.
CACHE_STALE_FACTOR = 2.5


def _series_points(result: BasketPerformanceSeries, series_id: str) -> list[tuple[date, Optional[float]]]:
    s = next((x for x in result.series if x.id == series_id), None)
    if s is None:
        return []
    return [(p.date, p.index_value) for p in s.points]


def _non_null_point_count(result: BasketPerformanceSeries, series_id: str) -> int:
    return sum(1 for _, v in _series_points(result, series_id) if v is not None)


def _curve_signature(result: BasketPerformanceSeries, series_id: str) -> tuple[tuple[str, float], ...]:
    """Rounded (date, value) tuples for cadence-distinctness checks."""
    sig: list[tuple[str, float]] = []
    for d, v in _series_points(result, series_id):
        if v is not None:
            sig.append((d.isoformat(), round(float(v), 4)))
    return tuple(sig)


def validate_basket_snapshot(result: BasketPerformanceSeries) -> list[PortfolioDataHealthIssue]:
    """Sanity-check one cached/on-demand basket snapshot."""
    issues: list[PortfolioDataHealthIssue] = []
    key = f"{result.range}/top{result.top_n}/{result.cadence}"

    for sid in KPI_SERIES_IDS:
        count = _non_null_point_count(result, sid)
        if count == 0:
            issues.append(
                PortfolioDataHealthIssue(
                    code="kpi_series_empty",
                    severity="error",
                    message=f"{sid.title()} basket has no plotted points ({key}).",
                    detail={"series_id": sid, "cache_key": key},
                )
            )
        elif count == 1:
            issues.append(
                PortfolioDataHealthIssue(
                    code="kpi_series_sparse",
                    severity="warning",
                    message=f"{sid.title()} basket has only one point — curve may be flat ({key}).",
                    detail={"series_id": sid, "cache_key": key, "point_count": count},
                )
            )

    for sid in BENCHMARK_SERIES_IDS:
        if _non_null_point_count(result, sid) == 0:
            issues.append(
                PortfolioDataHealthIssue(
                    code="benchmark_empty",
                    severity="error",
                    message=f"Benchmark {sid} has no points ({key}).",
                    detail={"series_id": sid, "cache_key": key},
                )
            )

    for w in result.warnings:
        issues.append(
            PortfolioDataHealthIssue(
                code="benchmark_warning",
                severity="warning",
                message=w,
                detail={"cache_key": key},
            )
        )

    return issues


def snapshot_has_errors(issues: list[PortfolioDataHealthIssue]) -> bool:
    return any(i.severity == "error" for i in issues)


def _cadence_curves_distinct(
    db: Session,
    range_key: str,
    top_n: int,
) -> tuple[Optional[bool], list[PortfolioDataHealthIssue]]:
    """True when W / 2W / M momentum curves differ for the same range + top_n."""
    sigs: dict[str, tuple[tuple[str, float], ...]] = {}
    issues: list[PortfolioDataHealthIssue] = []
    probe = f"{range_key}/top{top_n}"

    for cad in CADENCES:
        cached = load_basket_cache(db, range_key, top_n, cad)
        if cached is None:
            issues.append(
                PortfolioDataHealthIssue(
                    code="cadence_cache_missing",
                    severity="warning",
                    message=f"No cached basket for cadence {cad} ({probe}).",
                    detail={"cadence": cad, "probe": probe},
                )
            )
            continue
        sigs[cad] = _curve_signature(cached, "momentum")
        if not sigs[cad]:
            issues.append(
                PortfolioDataHealthIssue(
                    code="cadence_curve_empty",
                    severity="error",
                    message=f"Momentum curve empty for cadence {cad} ({probe}).",
                    detail={"cadence": cad, "probe": probe},
                )
            )

    if len(sigs) < 2:
        return None, issues

    values = list(sigs.values())
    distinct = not all(v == values[0] for v in values[1:])
    if not distinct:
        issues.append(
            PortfolioDataHealthIssue(
                code="cadence_curves_identical",
                severity="error",
                message=(
                    f"Weekly, bi-weekly, and monthly momentum curves are identical ({probe}) "
                    "— cadence reshuffle may be broken."
                ),
                detail={"probe": probe, "cadences_checked": list(sigs.keys())},
            )
        )
    return distinct, issues


def _cache_age_issue(newest: Optional[datetime], now_ist: datetime) -> Optional[PortfolioDataHealthIssue]:
    if newest is None:
        return None
    refresh_min = settings.kpi_basket_cache_refresh_minutes
    if refresh_min <= 0:
        return None
    if now_ist.weekday() >= 5:
        return None

    cached_at = newest
    if cached_at.tzinfo is None:
        cached_at = cached_at.replace(tzinfo=IST)
    age = now_ist - cached_at.astimezone(IST)
    stale_after = timedelta(minutes=int(refresh_min * CACHE_STALE_FACTOR))
    if age <= stale_after:
        return None

    return PortfolioDataHealthIssue(
        code="cache_stale",
        severity="warning",
        message=(
            f"Basket cache last built {cached_at.astimezone(IST).strftime('%Y-%m-%d %H:%M IST')} "
            f"({int(age.total_seconds() // 60)} min ago)."
        ),
        detail={
            "cached_at": cached_at.isoformat(),
            "age_minutes": int(age.total_seconds() // 60),
            "stale_after_minutes": int(stale_after.total_seconds() // 60),
        },
    )


def check_basket_data_health(
    db: Session,
    *,
    probe_range: str = "3M",
    probe_top_n: int = 7,
) -> BasketDataHealth:
    """Run basket cache sanity rules; safe to call from API and scheduled jobs."""
    issues: list[PortfolioDataHealthIssue] = []
    now_ist = datetime.now(IST)

    log_count = membership_log_entry_count(db)
    if log_count < MIN_MEMBERSHIP_LOG_ENTRIES:
        issues.append(
            PortfolioDataHealthIssue(
                code="membership_log_sparse",
                severity="warning",
                message=(
                    f"Membership log has {log_count} entries; need ≥{MIN_MEMBERSHIP_LOG_ENTRIES} "
                    "for reshuffling curves."
                ),
                detail={"membership_log_entries": log_count},
            )
        )

    combos_ok = 0
    combos_total = len(RANGES) * len(TOP_NS) * len(CADENCES)
    newest_cache: Optional[datetime] = None

    for rk in RANGES:
        for tn in TOP_NS:
            for cad in CADENCES:
                cached = load_basket_cache(db, rk, tn, cad)
                if cached is None:
                    issues.append(
                        PortfolioDataHealthIssue(
                            code="cache_missing",
                            severity="warning",
                            message=f"No basket cache for {rk}/top{tn}/{cad}.",
                            detail={"cache_key": f"{rk}/top{tn}/{cad}"},
                        )
                    )
                    continue

                snap_issues = validate_basket_snapshot(cached)
                if not snapshot_has_errors(snap_issues):
                    combos_ok += 1
                issues.extend(snap_issues)

                if cached.cached_at is not None:
                    if newest_cache is None or cached.cached_at > newest_cache:
                        newest_cache = cached.cached_at

    stale_issue = _cache_age_issue(newest_cache, now_ist)
    if stale_issue is not None:
        issues.append(stale_issue)

    distinct, cadence_issues = _cadence_curves_distinct(db, probe_range, probe_top_n)
    issues.extend(cadence_issues)

    # Suppress known-good proxy/fallback benchmark warnings — these are intentional
    # fallbacks (e.g. ETF proxies when the primary Yahoo ticker lacks history) and
    # surfacing them as issues creates noise without any actionable signal.
    issues = [
        i for i in issues
        if not (
            i.code == "benchmark_warning"
            and any(word in i.message for word in ("proxy", "unavailable"))
        )
    ]

    # Deduplicate by message — the same warning fires once per basket combo
    # (range × top_n × cadence), so keep only the first occurrence of each.
    seen_messages: set[str] = set()
    deduped: list[PortfolioDataHealthIssue] = []
    for issue in issues:
        if issue.message not in seen_messages:
            seen_messages.add(issue.message)
            deduped.append(issue)
    issues = deduped

    ok = not any(i.severity == "error" for i in issues)
    return BasketDataHealth(
        ok=ok,
        issues=issues,
        cache_combinations_ok=combos_ok,
        cache_combinations_total=combos_total,
        membership_log_entries=log_count,
        newest_cache_at=newest_cache,
        probe_range=probe_range.upper(),
        probe_top_n=probe_top_n,
        cadence_curves_distinct=distinct,
    )


def newest_cache_timestamp(db: Session) -> Optional[datetime]:
    return db.scalar(select(func.max(KpiBasketCacheSnapshot.cached_at)))
