"""Does last week's price or delivery improve the app's Breakout / Recovery picks?

    backend/.venv/bin/python -I training_data/scripts/test_week_in_score.py

Replays the two scanners' own rules every 5th session on the app database's prices and volume, with the
saved delivery history. Reads only. Tested 26 Dec 2026: no consistent improvement, score unchanged.
"""
import csv, gzip, sqlite3, sys, statistics as st
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
ROOT = str(Path(__file__).resolve().parents[2])
sys.path.insert(0, ROOT + "/backend")
import pandas as pd
from app.services import momentum as mo, scanner_rank as sr

con = sqlite3.connect(f"file:{ROOT}/backend/data/portfolio.db?mode=ro", uri=True)
px = defaultdict(dict)
for s, d, c, v in con.execute("select symbol, trade_date, close, volume from ohlcv_daily where close>0 and symbol not like '^%' "
                              "and trade_date>='2024-01-01' order by trade_date, fetched_at"):
    px[s.removesuffix(".NS")][d] = (c, v or 0)
dl = defaultdict(dict)
with gzip.open(ROOT + "/training_data/data/delivery.csv.gz", "rt") as f:
    for r in csv.DictReader(f):
        dl[r["symbol"]][r["date"]] = float(r["delivered"])
count = defaultdict(int)
for s in px:
    for d in px[s]:
        count[d] += 1
days = sorted(d for d, n in count.items() if n >= 100)

rows = []
samples = range(230, len(days) - 5, 5)
series = {}
for s, m in px.items():
    ds = sorted(m)
    series[s] = (ds, [m[d][0] for d in ds], [m[d][1] for d in ds], {d: i for i, d in enumerate(ds)})

def fwd(s, t, n):
    if t + n >= len(days):
        return None
    a, b = px[s].get(days[t]), px[s].get(days[t + n])
    r = (b[0] / a[0] - 1) * 100 if a and b else None
    return r if r is not None and -45 < r < 100 else None

for t in samples:
    day = days[t]
    med = {n: st.median(r for s in px if (r := fwd(s, t, n)) is not None) if t + n < len(days) else None for n in (5, 20)}
    for s, (ds, closes, vols, at) in series.items():
        i = at.get(day)
        if i is None or i < 220:
            continue
        close, vol, last = closes[: i + 1], vols[: i + 1], closes[i]
        ref = pd.Series(close[:-1])
        e50, e220 = mo._last_ema(close, 50), mo._last_ema(close, 220)
        if not (e50 and e220):
            continue
        pv, age, depth, above = mo._pivot_features(ref, last)
        avg3 = sum(vol[-63:]) / 63
        avg20 = sum(vol[-21:-1]) / 20
        high52 = max(close[-252:]); low52 = min(close[-252:])
        m = SimpleNamespace(
            symbol=s, last_price=last, ema_50_price=e50, ema_220_price=e220, ema_20_price=mo._last_ema(close, 20),
            pct_vs_pivot=pv, pivot_age_sessions=age, pivot_base_depth_pct=depth, sessions_above_pivot=above,
            return_1m_pct=(last / close[-22] - 1) * 100, return_3m_pct=(last / close[-64] - 1) * 100,
            high_vol_days_30d=sum(v > 1.5 * avg3 for v in vol[-30:]) if avg3 else 0,
            day_change_pct=(last / close[-2] - 1) * 100, relative_volume=vol[-1] / avg20 if avg20 else None,
            distance_from_52w_high=last / high52, pct_above_52w_low=(last / low52 - 1) * 100,
            return_from_52w_low_pct=(last / low52 - 1) * 100, low_52w=low52, high_52w=high52)
        kinds = []
        if sr.is_breakout_candidate(m):
            kinds.append(("breakout", sr.breakout_score(m)))
        if sr.is_recovery_candidate(m):
            kinds.append(("recovery", sr.recovery_score(m)))
        if not kinds:
            continue
        week = [dl[s][d] for d in days[t - 4: t + 1] if d in dl[s]]
        usual = [dl[s][d] for d in days[t - 24: t - 4] if d in dl[s]]
        x = (sum(week) / len(week)) / (sum(usual) / len(usual)) if len(week) >= 3 and len(usual) >= 10 and sum(usual) else None
        ex = {n: (fwd(s, t, n) - med[n]) if med[n] is not None and fwd(s, t, n) is not None else None for n in (5, 20)}
        for kind, score in kinds:
            rows.append(dict(kind=kind, day=day, s=s, score=score, r5=(last / close[-6] - 1) * 100, x=x,
                             e5=ex[5], e20=ex[20]))

def cell(g, k):
    v = [r[k] for r in g if r[k] is not None]
    return f"{100 * sum(a > 0 for a in v) / len(v):3.0f}% {st.mean(v):+5.2f}" if len(v) >= 30 else "     -    "

def line(label, g):
    a, b = [r for r in g if r["day"] < "2026-01-01"], [r for r in g if r["day"] >= "2026-01-01"]
    print(f"  {label:34} n={len(g):5} | 1 week ahead: 2025 {cell(a,'e5')}  2026 {cell(b,'e5')} | 4 weeks: 2025 {cell(a,'e20')}  2026 {cell(b,'e20')}")

print("sample weeks", len(samples), days[samples[0]], "to", days[samples[-1]], "| each cell: share beating typical stock, average % ahead")
for kind in ("breakout", "recovery"):
    g = [r for r in rows if r["kind"] == kind]
    if not g:
        print(kind, "no picks"); continue
    print(f"\n{kind.upper()} picks")
    line("all", g)
    for label, a, b in (("week price down", -1e9, 0), ("week price 0 to 5%", 0, 5), ("week price 5 to 10%", 5, 10), ("week price over 10%", 10, 1e9)):
        line(label, [r for r in g if a <= r["r5"] < b])
    for label, a, b in (("week delivery low (<0.8x)", 0, 0.8), ("week delivery normal", 0.8, 1.5), ("week delivery rising (1.5x+)", 1.5, 1e9)):
        line(label, [r for r in g if r["x"] is not None and a <= r["x"] < b])
    line("price up AND delivery rising", [r for r in g if r["r5"] > 0 and r["x"] and r["x"] >= 1.5])
    # does a re-ranked top 10 do better?
    by_day = defaultdict(list)
    for r in g:
        by_day[r["day"]].append(r)
    print("  TOP 10 each week by score, with a change:")
    for name, key in (("current score", lambda r: r["score"]),
                      ("+10 if delivery rising", lambda r: r["score"] + (10 if r["x"] and r["x"] >= 1.5 else 0)),
                      ("+10 if delivery rising, price up", lambda r: r["score"] + (10 if r["x"] and r["x"] >= 1.5 and r["r5"] > 0 else 0)),
                      ("-10 if week price over 10%", lambda r: r["score"] - (10 if r["r5"] > 10 else 0)),
                      ("+10 if week price up", lambda r: r["score"] + (10 if r["r5"] > 0 else 0))):
        line(name, [r for d, v in by_day.items() for r in sorted(v, key=key, reverse=True)[:10]])
