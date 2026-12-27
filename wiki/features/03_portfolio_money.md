# 03 — Portfolio money: tradebook, realized P&L, tax, corporate actions, fundamentals, alerts

Written 2026-10-01 from the actual code (line refs are to that state of the tree). Format per `README.md`.
Numbers quoted as "real ledger" were recomputed read-only (`mode=ro`) against `backend/data/portfolio.db` on 2026-10-01.

**Real-ledger snapshot (1 account, account_id 1):** 1471 trades, 2026-04-24 → 2026-09-30 (span 160 days); 949 closed lots
(all short-term), 35 unmatched sells / 391 sh / Rs 301,424.10; realized Rs 33,671.65; unrealized on open lots Rs 9,958.03;
`period_return_pct` 6.68; `xirr_pct` 318.67 (reliable=true, but `xirr_short_period=true`); `symbols_missing_price=['ENRIN']`;
tax report has one FY only (2026-27): STCG 33,671.65, est. tax 7,003.70. `corporate_actions`: 808 rows / 57 symbols
(39 `split`, 769 `dividend`, all `source='yahoo'`).

---

### Tradebook import + FIFO + XIRR / period return  (status: live)
- **Purpose:** Import a Kite/Zerodha tradebook CSV into `trades`, then compute lifetime realized P&L (FIFO), unrealized on open
  lots, XIRR and a cumulative period return for Home's "Realized P&L" / "Lifetime return" tiles.
- **Files:** `backend/app/services/tradebook.py` (all logic), `backend/app/routers/portfolio.py:39-65` (endpoints),
  `backend/app/models.py:93-117` (`Trade`), `backend/app/services/kite_sync.py` (also writes `trades`), tests
  `backend/tests/test_tradebook.py`; frontend `frontend/src/components/TradebookUpload.tsx`, `frontend/src/pages/Home.tsx:138-143,722-745`.
- **Endpoints / tables / jobs:** `POST /api/portfolio/tradebook/upload?account_id=` (multipart `file`, 404 if account missing,
  413 if > 10 MB `portfolio.py:51`, 400 if `parsed == 0`); `GET /api/portfolio/tradebook/summary?accounts=`. Table `trades`
  (`account_id, symbol, trade_date, side, quantity, price, order_id, trade_id`), DB unique constraint
  `uq_trade_account_tradeid_symbol (account_id, trade_id, symbol)` (`models.py:113-117`). No scheduler job.
- **How it works:**
  - *CSV parse* (`parse_tradebook_csv`, `tradebook.py:65`): headers lowercased, spaces → `_`. Column aliases (`_COLS`, `:36-44`):
    symbol ← `symbol|tradingsymbol|scrip`; date ← `trade_date|date|order_execution_time`; side ← `trade_type|side|buy/sell|transaction_type`;
    qty ← `quantity|qty`; price ← `price|trade_price|average_price`; trade_id ← `trade_id|tradeid`; order_id ← `order_id|orderid`.
    Side: starts with `B` → BUY, `S` → SELL. Dates: `%Y-%m-%d`, `%Y-%m-%dT%H:%M:%S`, `%Y-%m-%d %H:%M:%S`, `%d-%m-%Y`, `%d/%m/%Y`.
    Symbol upper-cased, `.NS`/`.BO` stripped. Rows with qty <= 0 or price < 0 or bad date/side rejected (first 20 errors returned).
    Missing `trade_id` → synthetic `csv-` + sha1(`sym|date|side|qty|price|order_id|row_index`)[:16] (`:92-93`).
  - *Dedupe* (`import_tradebook`, `:104-127`): key `(trade_id, symbol)` within the `account_id` (set loaded from DB, then extended in-loop).
    Returns `{parsed, inserted, duplicates_skipped, errors, error_count}`.
  - *FIFO* (`_fifo_core`, `:184-245`): sorted by `(trade_date, id)`; lot queues keyed **`(account_id, symbol)`** (`:205`) — a sell never
    consumes another account's buys. **Fixed 2026-10-01 from per-symbol matching.** Stats are aggregated by symbol afterwards.
    Sell remainder with no lot → `oversold_qty`, `unmatched_sell_count`, `unmatched_sell_value = remaining * sell_price` (`:222-228`);
    only the matched quantity contributes to `realized_pnl` (`proceeds = matched * price`, `:229`). Unmatched sells are therefore
    **excluded and reported**, never given a cost basis of 0.
  - *Corporate-action adjustment* (`_apply_ca_to_lot`, `:170-181`): only action types in `_CA_ADJUST_TYPES = {split, bonus, stock_split, stock-split}`
    with `ratio > 0` (`load_corporate_actions_for_symbols`, `:136-157`). For a BUY lot dated before effective date D and D <= the
    sell date (or today for open lots): `qty *= ratio; price /= ratio` (total cost unchanged); `adj_through` prevents re-applying an
    event. **Dividends are ignored** by design. Symbols with unmatched sells and no usable CA rows are listed in
    `symbols_without_corporate_action_data` (`:413-417`).
  - *XIRR* (`xirr`, `:313-336`): flows = buys negative (`-qty*price`), sells positive, plus **one positive flow today = open-lot value**
    (`:368-382`; open lots valued at `Holding.kite_last_price`, else `PriceCache` for `SYM`/`SYM.NS`/`SYM.BO`; **if no price, cost is used**
    and the symbol goes to `symbols_missing_price`). Bisection on `[-0.99, 10.0]`, up to 200 iterations, tolerance `|npv| < 1e-6`,
    day-count `(d - t0).days / 365`. Returns None if fewer than 2 flows, no sign change, or `npv(lo)*npv(hi) > 0` (i.e. root outside
    -99%..+1000%).
  - *Period return* (`average_capital` `:278`, `xirr_presentation` `:288-309`): `period_return_pct = 100 * (realized + unrealized) / average_capital`,
    where `average_capital = Σ(cost × days held) / span_days` over matched sold lots (`matched_cost_days`) and still-open lots.
    Cumulative over the span, **not annualised**. `xirr_reliable = x is not None and span_days >= 90` (`_XIRR_MIN_SPAN_DAYS = 90`, `:275`);
    when false `xirr_pct = None` and `xirr_note = "n/a (history < 90 days)"` / `"n/a (not computable)"`. `xirr_short_period = span_days < 365`.
  - *Incomplete ledger* (`incomplete_ledger_warning`, `:266`): `"{n} sells (value {v:,.0f}) have no matching buy in the ledger; realized P&L and tax are incomplete"`.
  - *Kite sync also fills `trades`* (`kite_sync.py` ~`:185-235`): only **today's** Kite trades (`fetch_todays_trades`) when `include_trades`; dedupe
    via the same `(trade_id, symbol)` key; date from `fill_timestamp`/`exchange_timestamp` else `date.today()`.
- **Data sources & units:** `trades`, `corporate_actions`, `holdings.kite_last_price`, `price_cache`. Rupees; `period_return_pct` and `xirr_pct` are percent numbers.
- **Decisions & why:** Per-(account, symbol) FIFO because one account's buys must not offset another account's sells (2026-10-01 fix).
  Unmatched sells excluded rather than cost-0 so the P&L is not inflated — instead surfaced as a warning. Period return is the primary
  headline and XIRR is suppressed under 90 days because annualising short spans gives absurd numbers. Cost fallback for missing price keeps XIRR from being distorted by a zero terminal value.
- **Caveats / known limits:**
  - Ledger is incomplete by construction (starts 2026-04-24): real ledger has 35 unmatched sells (391 sh, ~Rs 301k) → realized P&L is understated/uncertain.
  - XIRR 318.67% is "reliable" per the 90-day rule but the span is only 160 days (`xirr_short_period=true`) — UI shows it labelled "annualised"; treat as indicative only.
  - Brokerage, STT, other charges not deducted. No intraday-vs-delivery distinction.
  - CA data comes from Yahoo only and Yahoo reports bonuses as "Stock Splits"; no row in the DB has `action_type='bonus'`. Symbols with no CA rows are not adjusted
    (real ledger: 11 symbols flagged `symbols_without_corporate_action_data`: DATAPATTNS, ENRIN, GRSE, KIRLOSENG, MTARTECH, PREMIERENE, RAILTEL, SGFIN, TRIVENI, VINCOFE, WAAREEENER).
  - `kite_sync.py:226` does `str(t.get("order_id") or None) or None` → a missing order id is stored as the string `"None"` (harmless to dedupe, which uses trade_id).
  - Synthetic `csv-…` trade ids include the CSV row number, so re-uploading a *different* export of the same trades without trade ids will **not** dedupe.
- **Tests:** `backend/tests/test_tradebook.py`. Run per README convention.
- **To change it safely:** `realized_pnl_report.py` and `tax_report.py` each re-implement the same FIFO loop (they import `_Lot`, `_apply_ca_to_lot`, `average_capital`, etc.) and cross-check against
  `fifo_realized` (parity flags). Any FIFO/CA change must be made in all three or the parity checks will go false. Home tiles read `tradebook_summary` fields `realized_pnl`, `period_return_pct`, `xirr_pct`, `xirr_reliable`, `span_days`, `incomplete_ledger_warning`.

---

### Realized P&L report  (status: live)
- **Purpose:** Closed-lot ledger with win rate / profit factor / ST-LT split, cumulative + monthly series, open lots, unmatched sells, and a parity check against the tradebook engine.
- **Files:** `backend/app/services/realized_pnl_report.py`, `backend/app/routers/realized_pnl.py`, tests `backend/tests/test_realized_pnl_report.py`;
  frontend `frontend/src/components/RealizedPnlReport.tsx` (mounted via `PortfolioReportPanels.tsx:99`), `frontend/src/api/realizedPnlApi.ts`, `frontend/src/types/realizedPnl.ts`. Registered `backend/app/main.py:284`.
- **Endpoints / tables / jobs:** `GET /api/realized-pnl/ledger` (`accounts, symbol, limit 1-500 default 50, offset, sort, order`), `/series`, `/summary`. Reads `trades`, `corporate_actions`, `holdings`, `price_cache`. No persistence; every call recomputes the whole report (`ledger_page`/`series_payload`/`summary_payload` all call `compute_report`).
- **How it works:**
  - `fifo_closed_lots` (`:103`) mirrors the tradebook FIFO (per `(account_id, symbol)`, CA-adjusted) but emits one `ClosedLot` per consumed buy lot: `pnl = take*(sell_price - lot.price)`, `return_pct = pnl/cost*100`, `holding_days = (sell - buy).days`.
  - **ST/LT flag:** `term = "long" if holding_days >= _LONG_TERM_DAYS (365) else "short"` (`:37,:145`).
  - `_stats` (`:247`): win = pnl > 0 per **closed lot**; `profit_factor = gross_profit / |gross_loss|` (None if no losses; rounded 3 dp); `avg_holding_days` over lots.
  - Series: `_build_series` cumulative by sell date; `_monthly` by `sell_date.strftime("%Y-%m")`; `by_symbol`, `top_winners`/`top_losers` = top 10.
  - Lifetime block reuses `xirr`, `average_capital`, `xirr_presentation`, and the same cost-fallback valuation as the tradebook (`_open_lot_rows`, `:284`).
  - **Parity** (`:349-356`): `abs(tradebook_fifo_total - closed_lots_total) < 0.02` → `parity.ok`; also echoes `tradebook_summary_realized_pnl`. Real ledger: ok=True, delta 0.
- **Data sources & units:** Same as tradebook. Rupees; percentages as numbers.
- **Decisions & why:** Unmatched sells are excluded from closed-trade stats and listed in `unmatched_sells` with `unmatched_totals` and the same incomplete-ledger warning. Charges not deducted ("pre-charges v1", `notes`).
- **Caveats / known limits:**
  - **Known inconsistency (by design, not yet reconciled):** this report flags lots held **>= 365 days** as long-term; the tax engine uses the calendar rule (sale must be strictly after the date one year past purchase). A lot sold exactly 365 days after purchase is "long" here and "STCG" in the tax report; around a leap day the two can also differ by a day. The report's own note (`:461`) says "365 calendar days (India STCG/LTCG threshold)", which is slightly misleading. Real ledger has 0 long lots so it is latent.
  - **Win-rate definitions differ across endpoints:** tradebook `win_rate_pct` is per **sell** (real: 35.9%), realized report is per **closed lot** (real: 38.9%). Not a bug but can look like a mismatch.
  - Module docstring says unmatched sells' contribution is "already zero"; true only for fully unmatched sells — a partially-matched sell contributes its matched part to realized P&L.
  - Router docstring (`routers/realized_pnl.py:3-7`) still says "do NOT apply… main.py owned elsewhere" although it is now registered (`main.py:284`). Stale comment.
  - Performance: each of ledger/series/summary re-runs full FIFO + `tradebook_summary` (second full pass); fine at ~1.5k trades.
- **Tests:** `backend/tests/test_realized_pnl_report.py`.
- **To change it safely:** Keep FIFO rules in sync with `tradebook._fifo_core` and `tax_report.fifo_closed_lots`; if you change the ST/LT rule decide whether to switch to `tax_report.is_long_term` to remove the inconsistency; update `frontend/src/types/realizedPnl.ts`.

---

### Tax report (STCG / LTCG estimate)  (status: live)
- **Purpose:** FY-wise STCG/LTCG totals, loss set-off, LTCG exemption and estimated tax (incl. cess) for listed-equity delivery trades, plus Schedule-112A-style per-trade lines / CSV.
- **Files:** `backend/app/services/tax_report.py`, `backend/app/routers/tax_report.py`, tests `backend/tests/test_tax_report.py`; frontend `frontend/src/components/TaxReportPanel.tsx` (via `PortfolioReportPanels.tsx:102`), `frontend/src/api/taxReportApi.ts`, `frontend/src/types/taxReport.ts`. Registered `main.py:285`.
- **Endpoints / tables / jobs:** `GET /api/tax-report?accounts=&fy=&stcg_rate=&ltcg_rate=&exemption=` (summary, `include_trades=False`); `GET /api/tax-report/trades?…&format=json|csv` (csv = attachment `tax-report-{fy|all-fys}.csv`, header `X-Disclaimer`). Rate params accept fraction or percent: `v > 1.0 → v/100` (`routers/tax_report.py:24-30`; note exactly `1` is read as 100%). Reads `trades`, `corporate_actions`, `holdings` (for ISIN). No persistence.
- **How it works:**
  - **`TAX_RULES`** (`tax_report.py:46-62`, dated, latest `effective_from <= date` wins): from **2018-04-01** STCG 15%, LTCG 10%, exemption Rs 1,00,000, cess 4%; from **2024-07-23** STCG 20%, LTCG 12.5%, exemption Rs 1,25,000, cess 4%. Each lot is taxed at the rate in force on its **sell date** (`fy_label`: Apr–Mar).
  - **Long-term rule** (`is_long_term`, `:147`): `sell > buy + 1 calendar year` (29-Feb → 28-Feb). Exact anniversary is STCG.
  - **Exemption limit & display rates** come from `rule_for_date(FY end)` (`:284-287`), i.e. FY 2024-25 uses Rs 1.25L for the whole FY (per-lot rates still differ by sell date).
  - **Set-off order** (`_apply_setoff_and_tax`, `:269`): (1) brought-forward STCL vs current STCG; (2) current STCL vs current LTCG; (3) remaining B/F STCL vs LTCG; (4) B/F LTCL vs LTCG only (LTCL never against STCG). Leftover current-year losses become new carry-forward rows.
  - **Carry-forward:** `_CARRY_FORWARD_YEARS = 8`; expiry `y0 + 7` FY start year (`:378`); buckets consumed oldest origin FY first. Informational only.
  - **Exemption:** `exemption_applied = min(limit, net LTCG)`; `taxable_ltcg = LTCG − exemption`.
  - **Mixed-rate FY (2024-25):** `_bucket_tax` (`:395-415`) groups positive lots by rate, and **all reductions (intra-term loss, set-off, B/F, exemption) are allocated to the highest-rate bucket first** — a documented taxpayer-favourable **assumption**, not statute. Such FYs set `mixed_rate_fy=true` and add an assumption asking for professional review. `needs_professional_review: true` is always set.
  - Tax = Σ bucket tax; `cess = 4%` of it; `estimated_tax = tax_before_cess + cess`.
  - Sanity: `realized_pnl_match = |matched_pnl − tradebook realized| < 0.02` (real: True).
  - Disclaimer string: "Estimate, not tax advice…" (`:39-43`) in every payload and CSV header.
- **Data sources & units:** `trades`, `corporate_actions`; rupees; rates as fractions.
- **Decisions & why:** Dated rule table instead of hard-coded rates so the 23-Jul-2024 change is handled and future budgets are a one-line add. Calendar long-term rule matches the statute ("more than 12 months").
- **Caveats / known limits (code's own `caveats`, `:619-629`) — NOT modelled:** surcharge; basic-exemption-limit adjustment and Sec 87A rebate against special-rate gains; grandfathering of cost at 31-Jan-2018 FMV; transaction costs (brokerage, STT, stamp duty, GST); non-STT trades (off-market, some IPO/OFS/bonds); intraday/speculative and F&O business income; dividends. Unmatched sells have no cost basis and are excluded → tax understated when the ledger is incomplete (real: 35 sells). CA adjustment limited to Yahoo splits/bonus-as-split.
  Router docstring (`routers/tax_report.py:3-7`) is stale ("do NOT apply"); router is registered.
- **Tests:** `backend/tests/test_tax_report.py`.
- **To change it safely:** Add new rates as a new `TAX_RULES` entry (keep sorted by date); the UI reads `tax_rules`, `rate_buckets`, `assumptions`, `caveats` from the payload. If you change FIFO see "Tradebook" above. If you change `is_long_term`, also revisit `realized_pnl_report._LONG_TERM_DAYS`.

---

### Corporate actions service  (status: live — manual trigger only)
- **Purpose:** Populate `corporate_actions` with splits (and dividends) so FIFO lots can be split-adjusted.
- **Files:** `backend/app/services/corporate_actions.py`, `backend/app/models.py:553-565` (`CorporateAction`), index `ix_corporate_actions_symbol_date` (`db.py:192`). Consumers: `tradebook.load_corporate_actions_for_symbols`, `tax_report.build_tax_report`, `realized_pnl_report.compute_report`.
- **Endpoints / tables / jobs:** Function `refresh_corporate_actions(db, symbols) -> {attempted, written}` (`:30`). Table `corporate_actions(symbol, action_date, action_type, ratio, source, details_json, fetched_at)`. **No router and no scheduler job call it** (only the definition matches in `backend/`); it was run manually on 2026-10-01.
- **How it works:** For each symbol: `yf.Ticker(to_yf_symbol(symbol)).actions`; per row, `Stock Splits != 0` → `action_type='split', ratio=split`; else `Dividends != 0` → `'dividend', ratio=dividend amount`. Idempotent on `(symbol, action_date, action_type, source='yahoo')`. Errors per symbol are logged and skipped. `resolve_symbol_alias` follows `symbol_aliases` chains (not used by FIFO today).
- **Data sources & units:** Yahoo only. For `split`, `ratio` = new shares per old share (2.0 for a 2:1 split/bonus-equivalent); for `dividend`, `ratio` holds **Rs per share**, not a ratio — never feed it to lot adjustment (the adjuster filters by type).
- **Decisions & why:** Yahoo chosen as a lightweight source (docstring: table designed for future NSE/BSE feeds). Dividends stored but ignored so P&L is price-return based.
- **Caveats / known limits:** Real DB: 808 rows across 57 symbols (39 split, 769 dividend). Brief says 57/64 symbols got rows and 7 had none — the **57** is confirmed; the 64 attempted is not recorded in the DB, verify. `action_type='bonus'` never occurs (Yahoo folds bonuses into splits). Yahoo may miss/mis-date NSE actions; symbol renames rely on `to_yf_symbol`.
- **Tests:** none dedicated (exercised through `test_tradebook.py` via injected `_CAEvent`s).
- **To change it safely:** Re-run after new buys in new symbols; if you add a `bonus` source ensure `ratio` semantics (new/old shares) match `_apply_ca_to_lot`; run tradebook/tax/realized parity afterwards.

---

### Portfolio fundamentals  (status: live)
- **Purpose:** Value-weighted fundamentals of current holdings (PE, ROE, ROCE, margins, D/E, growth) with coverage, sector breakdown and top/bottom contributors.
- **Files:** `backend/app/services/portfolio_fundamentals.py`, `backend/app/routers/portfolio_fundamentals.py`, tests `backend/tests/test_portfolio_fundamentals.py`; frontend `frontend/src/components/PortfolioFundamentalsPanel.tsx` (mounted `WatchlistPage.tsx:330`), `frontend/src/api/portfolioFundamentalsApi.ts`. Registered `main.py:277`.
- **Endpoints / tables / jobs:** `GET /api/portfolio-fundamentals?accounts=`. Reads `holdings`, `price_cache`, `stock_unified_snapshot`, `stock_fundamentals`. Compute-on-request.
- **How it works:**
  - Weight = `qty × price`, price = freshest `kite_last_price` per symbol (aggregated across accounts) else `price_cache.price`; `weight_pct = value/total*100`. No price → `missing_price`, value 0, excluded.
  - Metrics source: `stock_unified_snapshot` if any metric field non-null, else `stock_fundamentals` normalised through `units.normalize_pct` (`_NORM_FIELDS`); neither → `missing_fundamentals`.
  - **PE = harmonic** `Σw / Σ(w/PE)` (`_harmonic_pe`, `:65`); PE `<= 0` skipped (`:70`), **PE > `PE_OUTLIER_THRESHOLD = 100.0`** (`:29`) reported in `flags.pe_outliers` and `excluded_outliers`, but excluded from the weighted PE. Contribution proxy = earnings yield × weight share.
  - **ROE, ROCE, operating/net margin, D/E, sales & profit growth = arithmetic** value-weighted (`_arith_weighted`, `:52`); nulls skipped; `coverage_pct` = covered weight / total weight.
  - `negative_earnings` flag only when `pe is None` and `eps <= 0`. Sector breakdown recomputes the same weighted metrics per sector (sector from unified snapshot, else `price_cache.sector`, else "Unknown"). `contributors[field] = {top, bottom}` (`TOP_N = 5`). Freshness: `stale_symbols` when fundamentals older than 14 days (`:503`).
- **Data sources & units:** PERCENT for ROE/ROCE/margins/growth, plain ratio for D/E, PE multiple (`services/units.py`).
- **Decisions & why:** Harmonic mean for PE because the weighted *earnings yield* is the economically meaningful aggregate; arithmetic PE is dominated by high-PE outliers. Outliers reported rather than silently dropped.
- **Caveats / known limits:**
  - **Home vs here differ by design:** Home's "weighted PE" (`services/portfolio.py:233,301`) is `_weighted()` = arithmetic mean over `StockFundamentals.pe` with no outlier exclusion and no unit normalisation; this panel is harmonic with outlier exclusion. Expect different numbers for the same portfolio.
  - Negative PE present in data (PE `<= 0`, not None) is silently skipped and not flagged as `negative_earnings`.
  - The "pe" branch of contributor ranking (`:437-441`) has two identical `sorted` calls — harmless redundancy.
  - Router docstring still says "do NOT apply" (stale; registered).
- **Tests:** `backend/tests/test_portfolio_fundamentals.py`.
- **To change it safely:** Field list `METRIC_FIELDS` drives payload, coverage and UI; keep units canonical; if PE threshold changes, update the `methodology` string (built from the constant) and the frontend note.

---

### Portfolio alerts  (status: live — compute-on-request, nothing persisted)
- **Purpose:** Position-sizing, concentration, drawdown, momentum and trade-plan-level alerts for the Home alerts panel / bell.
- **Files:** `backend/app/services/portfolio_alerts.py`, `backend/app/routers/portfolio_alerts.py`, tests `backend/tests/test_portfolio_alerts.py`; frontend `frontend/src/components/PortfolioAlertsPanel.tsx` (Home `:772`), `frontend/src/api/portfolioAlertsApi.ts`. Registered `main.py:287`.
- **Endpoints / tables / jobs:** `GET /api/portfolio-alerts?accounts=&min_severity=info|warn|high` plus optional overrides `range_tolerance_pct, top_n_concentration (1-20), top_n_weight_pct, sector_concentration_pct, day_move_holding_pct, portfolio_day_pnl_pct, trailing_stop_below_52w_pct, trade_plan_near_pct`. Reads `holdings`, `price_cache`, `stock_unified_snapshot`, `ohlcv_daily`, `trade_plans` (status `active`). **No table written.** Router wraps everything; on failure returns `data_gaps:["endpoint_failed"]` instead of raising.
- **How it works — thresholds (`portfolio_alerts.py:26-37`):** `DRAWDOWN_LEVELS_PCT = (-10,-20,-30)`, `DAY_MOVE_HOLDING_PCT = 5.0`, `PORTFOLIO_DAY_PNL_PCT = 2.0`, `TRAILING_STOP_BELOW_52W_PCT = 15.0`, `RANGE_TOLERANCE_PCT = 0.5`, **`ALLOC_BELOW_TOLERANCE_PP = 3.0`**, `TOP_N_CONCENTRATION = 3`, `TOP_N_WEIGHT_PCT = 40.0`, `SECTOR_CONCENTRATION_PCT = 30.0`, `TRADE_PLAN_NEAR_PCT = 2.0`, `OHLCV_LOOKBACK_DAYS = 400`. `min/max_position_pct` come from `pie_config` (defaults 3.0 / 10.0, `pie_config.py:39-40`).
  Alert families (`ALERT_TYPES`, 12 types) and severity:
  - `allocation_over_max` (high): weight > max_position_pct. `allocation_under_min` (info): weight < min_position_pct.
  - `allocation_above_target` (warn): weight > target_high + 0.5 pp (target range from `position_ranges.recommend_position_range`).
  - `allocation_below_target` (info): only when weight < target_low − **3.0 pp** (`:358`; `elif` of the above-target branch).
  - `top_n_concentration`: top-3 sum > 40% (warn; high at ≥ 50%). `sector_concentration`: sector > 30% (warn; high at ≥ 40%).
  - `drawdown_from_cost`: P&L vs avg cost ≤ most severe crossed level; severity info (−10) / warn (≤ −20) / high (≤ −30).
  - `day_move_holding`: |day change| ≥ 5% warn, ≥ 10% high. `portfolio_day_pnl`: |day P&L| ≥ 2% warn, ≥ 4% high.
  - `trailing_stop_52w`: price ≥ 15% below the 52-week high (max `ohlcv_daily.high` over 400 days) warn; ≥ 25% high.
  - `trade_plan_stop`: price ≤ stop → high "touched"; within 2% above stop → warn "near". `trade_plan_target`: price ≥ target → info; within 2% below → info "near" (long-only assumption).
  Output sorted by severity desc, type, symbol; includes `counts_by_type`, `counts_by_severity`, `rules` (echo), `data_gaps`, `holdings_count`, `as_of`.
- **Data sources & units:** Weights by market value (kite last → price_cache → unified snapshot); percent values are plain percent numbers.
- **Decisions & why:** `allocation_below_target` was made tolerant (3 pp) to avoid noise from every under-sized position; it is the only family with a wide tolerance. Compute-on-request avoids stale stored alerts.
- **Caveats / known limits:**
  - `alloc_below_tolerance_pp` and `drawdown_levels_pct` can be overridden via the service `rules_override` but are **not exposed** as router query params.
  - `_52w_high` runs one query per holding (N+1); ok at ~22 holdings.
  - Trade-plan alerts use all `active` plans irrespective of account (`TradePlan` is not account-scoped in this query) and only for symbols currently held (price map built from holdings). Real DB has 2 plan rows.
  - Day-move uses `kite_close_price` as previous close, else cache/unified previous close.
  - Router docstring stale ("do NOT apply").
- **Tests:** `backend/tests/test_portfolio_alerts.py`.
- **To change it safely:** `rules` dict is echoed to the frontend; adding an alert type means updating `ALERT_TYPES`, `portfolio_alerts` UI grouping/labels and `frontend/src/api/portfolioAlertsApi.ts` types. Telegram/signal alerts are separate (`05`/`04`); this module never persists or notifies.

---

### Pointers only: portfolio summary & risk KPIs  (status: live; not documented in depth here)
- `backend/app/services/portfolio.py` `compute_summary` (`:67`; `GET /api/portfolio/summary`): invested, current value, day/total P&L, weighted PE/PEG/beta/ROE/ROCE via `_weighted()` (`:46`, **arithmetic**, nulls skipped), sector breakdown, and merges risk metrics (`**risk.as_dict()`, `:303`). Weighted PE here is arithmetic on Home **by design**; Portfolio Fundamentals (above) is harmonic.
- `backend/app/services/portfolio_risk_metrics.py`: Sharpe, Sortino, Treynor, Calmar, Jensen alpha, beta, max drawdown, upside/downside capture from `portfolio_nav_daily` vs NIFTY; `TRADING_DAYS_PER_YEAR = 252`, `MIN_DAYS_SHOW = 5`, `MIN_DAYS_RELIABLE = 20`, `risk_free_rate_annual_pct = 6.5` (`:26-28,:49`). Range via `risk_range` (1M|3M|6M|1Y). See `wiki/KPI_CALCULATIONS.md` for definitions.

### Home KPI tiles "Realized P&L" / "Lifetime return"  (status: live — present in `Home.tsx`)
- Verified present when checked (2026-10-01): `frontend/src/pages/Home.tsx:724-745` renders two `LifetimeTile`s (defined `:977`) only when `tb?.has_trades`, fed by `api.tradebookSummary(selection)` (`:138-143`). "Realized P&L" = `tb.realized_pnl` (INR, green/red tone); "Lifetime return" = `tb.period_return_pct` with sub-label `XIRR (annualised): x%` only when `tb.xirr_reliable`; tooltip shows span days and the incomplete-ledger warning. (Another agent was editing Home at the time — re-verify if the file changes; tiles appear to be "built by W-6".) `TradebookUpload` is mounted at `Home.tsx:776`.

---

## Discrepancies between the brief and the code
1. **Real-ledger ST/LT:** brief implies mixed terms; real ledger has 949 closed lots, all short-term. The 365-day vs calendar-rule inconsistency is therefore latent.
2. **Win-rate differs by endpoint:** tradebook 35.9% (per sell) vs realized report 38.9% (per closed lot).
3. **Corporate actions:** no caller of `refresh_corporate_actions` exists in app code (manual only); 57 symbols confirmed in DB, "64 attempted / 7 none" not verifiable from DB. Yahoo never yields `bonus` type.
4. **XIRR marked reliable at 160 days:** `xirr_reliable=true` (rule is >= 90 days) while `xirr_short_period=true`; displayed XIRR is 318.67%.
5. **Alerts:** `alloc_below_tolerance_pp` is not a router parameter; the brief doesn't mention that `allocation_below_target` is the `elif` of `allocation_above_target`.
6. **Stale comments:** four router modules (`realized_pnl`, `tax_report`, `portfolio_fundamentals`, `portfolio_alerts`) still say "do NOT apply / main.py owned elsewhere" though all are registered in `main.py`.
7. **Kite sync:** `order_id` stored as the string `"None"` when missing (`kite_sync.py:226`).
8. **Fundamentals:** PE <= 0 (non-null) is silently dropped without a `negative_earnings` flag; realized-report docstring says unmatched sells contribute zero P&L (only true for fully unmatched sells).
9. **Brief said "harmonic PE excluding <=0 and >100 outliers reported"** — confirmed (`:70`, `:29`).
