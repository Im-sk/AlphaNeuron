CREATE TABLE accounts (
	id INTEGER NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	broker VARCHAR(50) NOT NULL, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, kite_access_token TEXT, kite_user_id VARCHAR(32), kite_user_name VARCHAR(120), kite_token_set_at TIMESTAMP, kite_api_key TEXT, kite_api_secret TEXT, kite_session_api_key TEXT, kite_last_sync_at TIMESTAMP, kite_session_status VARCHAR(20) DEFAULT 'unknown', 
	PRIMARY KEY (id), 
	UNIQUE (name)
);
CREATE TABLE analytics_snapshots (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	snapshot_date DATE NOT NULL, 
	signal_type VARCHAR(50) NOT NULL, 
	payload_json TEXT NOT NULL, 
	confidence_score FLOAT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_analytics_snapshot UNIQUE (symbol, snapshot_date, signal_type)
);
CREATE TABLE corporate_actions (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	action_date DATE NOT NULL, 
	action_type VARCHAR(40) NOT NULL, 
	ratio FLOAT, 
	source VARCHAR(40) NOT NULL, 
	details_json TEXT, 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE corporate_filings (
	id INTEGER NOT NULL, 
	seq_id VARCHAR(64) NOT NULL, 
	symbol VARCHAR(40) NOT NULL, 
	company VARCHAR(200) NOT NULL, 
	filed_at DATETIME NOT NULL, 
	category VARCHAR(250) NOT NULL, 
	headline TEXT NOT NULL, 
	url VARCHAR(500) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	points_json TEXT, 
	attempts INTEGER NOT NULL, 
	sent_at DATETIME, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, verdict VARCHAR(8), ai_verdict VARCHAR(8), rule_verdict VARCHAR(8), big BOOLEAN, falling BOOLEAN, rising BOOLEAN, short VARCHAR(80), delivery_x FLOAT, day1_pct FLOAT, week_pct FLOAT, reaction_sent_at DATETIME, week_sent_at DATETIME, 
	PRIMARY KEY (id), 
	UNIQUE (seq_id)
);
CREATE TABLE data_audit_log (
	id INTEGER NOT NULL, 
	event_type VARCHAR(60) NOT NULL, 
	symbol VARCHAR(30), 
	source VARCHAR(40), 
	severity VARCHAR(20) NOT NULL, 
	message TEXT NOT NULL, 
	payload_json TEXT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE decision_history (
	id INTEGER NOT NULL, 
	state_transition_id INTEGER, 
	account_scope VARCHAR(32) NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	previous_state VARCHAR(20), 
	new_state VARCHAR(20) NOT NULL, 
	decision_date DATE NOT NULL, 
	"trigger" VARCHAR(64), 
	reason TEXT, 
	score_changes_json TEXT, 
	thesis_changes_json TEXT, 
	confidence VARCHAR(16), 
	gv_before FLOAT, 
	gv_after FLOAT, 
	mps_before FLOAT, 
	mps_after FLOAT, 
	alloc_before FLOAT, 
	alloc_after FLOAT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_decision_history_day_states UNIQUE (account_scope, symbol, decision_date, previous_state, new_state)
);
CREATE TABLE delivery_daily_metrics (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	trade_date DATE NOT NULL, 
	traded_quantity FLOAT, 
	delivered_quantity FLOAT, 
	delivery_pct FLOAT, 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_delivery_daily_symbol_date UNIQUE (symbol, trade_date)
);
CREATE TABLE delivery_metrics (
	symbol VARCHAR(30) NOT NULL, 
	avg_delivery_1w FLOAT, 
	avg_delivery_1m FLOAT, 
	delivery_trend VARCHAR(30), 
	delivery_strength VARCHAR(40), 
	ai_delivery_signal VARCHAR(40), 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, delivery_spike FLOAT, delivery_divergence VARCHAR(40), delivery_signal_detail VARCHAR(120), 
	PRIMARY KEY (symbol)
);
CREATE TABLE feature_store (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	feature_date DATE NOT NULL, 
	frequency VARCHAR(20) NOT NULL, 
	feature_name VARCHAR(80) NOT NULL, 
	value FLOAT, 
	source VARCHAR(40), 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_feature_value UNIQUE (symbol, feature_date, frequency, feature_name)
);
CREATE TABLE financial_statement_quarter (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	period_end VARCHAR(16) NOT NULL, 
	period_label VARCHAR(24) NOT NULL, 
	revenue FLOAT, 
	ebit FLOAT, 
	net_income FLOAT, 
	total_debt FLOAT, 
	long_term_debt FLOAT, 
	eps FLOAT, 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_financial_statement_symbol_quarter UNIQUE (symbol, period_end)
);
CREATE TABLE financial_statement_year (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	fiscal_year INTEGER NOT NULL, 
	net_income FLOAT, 
	total_assets FLOAT, 
	operating_cash_flow FLOAT, 
	long_term_debt FLOAT, 
	current_assets FLOAT, 
	current_liabilities FLOAT, 
	shares_outstanding FLOAT, 
	revenue FLOAT, 
	gross_profit FLOAT, 
	retained_earnings FLOAT, 
	ebit FLOAT, 
	total_liabilities FLOAT, 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, total_debt FLOAT, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_financial_statement_symbol_year UNIQUE (symbol, fiscal_year)
);
CREATE TABLE forward_estimate_cache (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	forward_eps FLOAT, 
	trailing_eps FLOAT, 
	forward_pe FLOAT, 
	consensus_eps_growth_0y FLOAT, 
	consensus_eps_growth_1y FLOAT, 
	consensus_rev_growth_0y FLOAT, 
	consensus_rev_growth_1y FLOAT, 
	payout_ratio FLOAT, 
	source VARCHAR(32) NOT NULL, 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, target_mean_price FLOAT, analyst_count INTEGER, 
	PRIMARY KEY (id)
);
CREATE TABLE fundamentals_source_values (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	metric VARCHAR(50) NOT NULL, 
	value FLOAT, 
	source VARCHAR(40) NOT NULL, 
	confidence_score FLOAT, 
	validation_status VARCHAR(40), 
	payload_json TEXT, 
	as_of DATETIME NOT NULL, 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_fund_source_metric_asof UNIQUE (symbol, metric, source, as_of)
);
CREATE TABLE guidance_items (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	metric VARCHAR(40) NOT NULL, 
	period VARCHAR(10) NOT NULL, 
	target_value FLOAT NOT NULL, 
	target_high FLOAT, 
	weight INTEGER NOT NULL, 
	miss_band FLOAT, 
	source_note VARCHAR(500), 
	source_date DATE, 
	thesis_note VARCHAR(1000), 
	actual_value FLOAT, 
	actual_asof DATE, 
	actual_note VARCHAR(300), 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE holding_thesis_states (
	id INTEGER NOT NULL, 
	account_scope VARCHAR(32) NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	thesis_health FLOAT, 
	thesis_label VARCHAR(16), 
	conviction_score FLOAT, 
	capital_allocation_score FLOAT, 
	recommendation VARCHAR(20), 
	slot_efficiency FLOAT, 
	score_date DATE NOT NULL, 
	as_of DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_thesis_state_symbol UNIQUE (account_scope, symbol)
);
CREATE TABLE holdings (
	id INTEGER NOT NULL, 
	account_id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	quantity FLOAT NOT NULL, 
	avg_price FLOAT NOT NULL, 
	isin VARCHAR(20), 
	exchange VARCHAR(10), 
	uploaded_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, kite_last_price FLOAT, kite_close_price FLOAT, kite_quote_at TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_holding_account_symbol UNIQUE (account_id, symbol), 
	FOREIGN KEY(account_id) REFERENCES accounts (id) ON DELETE CASCADE
);
CREATE TABLE holdings_snapshot_daily (
	id INTEGER NOT NULL, 
	account_id INTEGER NOT NULL, 
	snapshot_date DATE NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	quantity FLOAT NOT NULL, 
	exchange VARCHAR(10), 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, avg_price FLOAT, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_holdings_snap_acct_date_sym UNIQUE (account_id, snapshot_date, symbol), 
	FOREIGN KEY(account_id) REFERENCES accounts (id) ON DELETE CASCADE
);
CREATE TABLE index_cache (
	symbol VARCHAR(30) NOT NULL, 
	display_name VARCHAR(60) NOT NULL, 
	last_price FLOAT, 
	previous_close FLOAT, 
	day_change FLOAT, 
	day_change_pct FLOAT, 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (symbol)
);
CREATE TABLE index_history_cache (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	range_key VARCHAR(10) NOT NULL, 
	data_json TEXT NOT NULL, 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_index_history_symbol_range UNIQUE (symbol, range_key)
);
CREATE TABLE institutional_momentum (
	symbol VARCHAR(30) NOT NULL, 
	quarter VARCHAR(10), 
	previous_quarter VARCHAR(10), 
	promoter_holding FLOAT, 
	fii_holding FLOAT, 
	dii_holding FLOAT, 
	mutual_fund_holding FLOAT, 
	retail_holding FLOAT, 
	insurance_holding FLOAT, 
	promoter_change FLOAT, 
	fii_change FLOAT, 
	dii_change FLOAT, 
	mutual_fund_change FLOAT, 
	retail_change FLOAT, 
	fii_score FLOAT, 
	dii_score FLOAT, 
	promoter_score FLOAT, 
	retail_score FLOAT, 
	institutional_score FLOAT, 
	smoothed_score FLOAT, 
	accumulation_signal VARCHAR(60), 
	signals_json TEXT, 
	confidence_score FLOAT, 
	source VARCHAR(40), 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, pledged_pct FLOAT, pledged_change FLOAT, 
	PRIMARY KEY (symbol)
);
CREATE TABLE ipo_listings (
	symbol VARCHAR(30) NOT NULL, 
	company_name VARCHAR(200), 
	listing_date DATE, 
	issue_price FLOAT, 
	exchange VARCHAR(10) NOT NULL, 
	source VARCHAR(40) NOT NULL, 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (symbol)
);
CREATE TABLE kpi_basket_cache_points (
	id INTEGER NOT NULL, 
	snapshot_id INTEGER NOT NULL, 
	series_id VARCHAR(32) NOT NULL, 
	trade_date DATE NOT NULL, 
	index_value FLOAT, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_kpi_basket_point UNIQUE (snapshot_id, series_id, trade_date), 
	FOREIGN KEY(snapshot_id) REFERENCES kpi_basket_cache_snapshots (id) ON DELETE CASCADE
);
CREATE TABLE kpi_basket_cache_snapshots (
	id INTEGER NOT NULL, 
	range_key VARCHAR(8) NOT NULL, 
	top_n INTEGER NOT NULL, 
	cached_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	warnings_json TEXT, 
	series_meta_json TEXT NOT NULL, cadence VARCHAR(4) DEFAULT 'W', 
	PRIMARY KEY (id)
);
CREATE TABLE kpi_basket_holdings (
	id INTEGER NOT NULL, 
	snapshot_id INTEGER NOT NULL, 
	series_id VARCHAR(32) NOT NULL, 
	rebalance_date DATE NOT NULL, 
	symbols_json TEXT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_kpi_basket_holding UNIQUE (snapshot_id, series_id, rebalance_date), 
	FOREIGN KEY(snapshot_id) REFERENCES kpi_basket_cache_snapshots (id) ON DELETE CASCADE
);
CREATE TABLE kpi_basket_index_daily (
	id INTEGER NOT NULL, 
	trade_date DATE NOT NULL, 
	series_id VARCHAR(32) NOT NULL, 
	top_n INTEGER NOT NULL, 
	cadence VARCHAR(4) NOT NULL, 
	range_key VARCHAR(8) NOT NULL, 
	index_value FLOAT, 
	recorded_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_kpi_basket_index_daily UNIQUE (trade_date, series_id, top_n, cadence, range_key)
);
CREATE TABLE kpi_basket_membership_log (
	id INTEGER NOT NULL, 
	log_date DATE NOT NULL, 
	series_id VARCHAR(32) NOT NULL, 
	top_n INTEGER NOT NULL, 
	symbols_json TEXT NOT NULL, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_kpi_basket_membership_log UNIQUE (log_date, series_id, top_n)
);
CREATE TABLE mmi_cache (
	id INTEGER NOT NULL, 
	value FLOAT, 
	zone VARCHAR(30), 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE momentum_score_history (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	raw_score FLOAT, 
	smoothed_score FLOAT, 
	penalty_total FLOAT, 
	classification VARCHAR(30), 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE multibagger_quarterly_scores (
	id INTEGER NOT NULL, 
	research_id INTEGER NOT NULL, 
	quarter_label VARCHAR(20) NOT NULL, 
	snapshot_date DATE NOT NULL, 
	score_revenue_scalability FLOAT NOT NULL, 
	score_earnings_visibility FLOAT NOT NULL, 
	score_margin_expansion FLOAT NOT NULL, 
	score_institutional_conviction FLOAT NOT NULL, 
	score_valuation_comfort FLOAT NOT NULL, 
	score_mgmt_execution FLOAT NOT NULL, 
	score_order_book FLOAT NOT NULL, 
	score_capex FLOAT NOT NULL, 
	score_moat FLOAT NOT NULL, 
	score_industry_tailwind FLOAT NOT NULL, 
	multibagger_score FLOAT NOT NULL, 
	tier VARCHAR(20) NOT NULL, 
	auto_data_json TEXT, 
	notes TEXT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_multibagger_q_research_label UNIQUE (research_id, quarter_label), 
	FOREIGN KEY(research_id) REFERENCES multibagger_research (id) ON DELETE CASCADE
);
CREATE TABLE multibagger_research (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	name VARCHAR(160), 
	sector VARCHAR(80), 
	theme VARCHAR(120), 
	notes_moat TEXT, 
	notes_mgmt TEXT, 
	notes_order_book TEXT, 
	notes_capex TEXT, 
	notes_risks TEXT, 
	notes_industry_runway TEXT, 
	notes_customer_concentration TEXT, 
	export_revenue_pct FLOAT, 
	score_mgmt_execution FLOAT NOT NULL, 
	score_order_book FLOAT NOT NULL, 
	score_capex FLOAT NOT NULL, 
	score_moat FLOAT NOT NULL, 
	score_industry_tailwind FLOAT NOT NULL, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE ohlcv_daily (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	trade_date DATE NOT NULL, 
	open FLOAT, 
	high FLOAT, 
	low FLOAT, 
	close FLOAT, 
	adjusted_close FLOAT, 
	volume FLOAT, 
	source VARCHAR(40) NOT NULL, 
	corporate_action_adjusted BOOLEAN NOT NULL, 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_ohlcv_symbol_date_source UNIQUE (symbol, trade_date, source)
);
CREATE TABLE portfolio_nav_daily (
	id INTEGER NOT NULL, 
	account_scope VARCHAR(80) NOT NULL, 
	nav_date DATE NOT NULL, 
	portfolio_nav FLOAT NOT NULL, 
	nifty_nav FLOAT NOT NULL, 
	daily_return_pct FLOAT NOT NULL, 
	nifty_daily_return_pct FLOAT NOT NULL, 
	holdings_mtm FLOAT NOT NULL, 
	return_method VARCHAR(20) NOT NULL, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, invested FLOAT, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_nav_scope_date UNIQUE (account_scope, nav_date)
);
CREATE TABLE portfolio_optimizer_settings (
	id INTEGER NOT NULL, 
	account_scope VARCHAR(32) NOT NULL, 
	target_holdings INTEGER NOT NULL, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, max_position_pct FLOAT, 
	PRIMARY KEY (id)
);
CREATE TABLE portfolio_score_snapshots (
	id INTEGER NOT NULL, 
	account_scope VARCHAR(32) NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	score_date DATE NOT NULL, 
	growth_visibility FLOAT, 
	mps FLOAT, 
	nms_mb_score FLOAT, 
	capital_allocation_score FLOAT, 
	sub_scores_json TEXT, 
	confidence VARCHAR(16), 
	as_of DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_portfolio_score_day UNIQUE (account_scope, symbol, score_date)
);
CREATE TABLE price_cache (
	symbol VARCHAR(30) NOT NULL, 
	price FLOAT, 
	previous_close FLOAT, 
	pe FLOAT, 
	peg FLOAT, 
	beta FLOAT, 
	sector VARCHAR(50), 
	industry VARCHAR(80), 
	market_cap FLOAT, 
	long_name VARCHAR(120), 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, roe FLOAT, roce FLOAT, 
	PRIMARY KEY (symbol)
);
CREATE TABLE recommendation_log (
	id INTEGER NOT NULL, 
	log_date DATE NOT NULL, 
	account_scope VARCHAR(32) NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	score_version VARCHAR(24) NOT NULL, 
	growth_visibility FLOAT, 
	mps FLOAT, 
	gv_coverage FLOAT, 
	mps_coverage FLOAT, 
	observed_channels TEXT, 
	conviction FLOAT, 
	thesis_health FLOAT, 
	allocation_score FLOAT, 
	gap_pct FLOAT, 
	weight_pct FLOAT, 
	target_low FLOAT, 
	target_high FLOAT, 
	rec_raw VARCHAR(20), 
	rec_after_vetoes VARCHAR(20), 
	rec_final VARCHAR(20), 
	veto_reasons TEXT, 
	momentum_classification VARCHAR(24), 
	market_validation VARCHAR(16), 
	exit_state VARCHAR(24), 
	drawdown_52w_pct FLOAT, 
	close_price FLOAT, 
	benchmark_close FLOAT, 
	sector VARCHAR(80), 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_reco_log_day_scope_symbol UNIQUE (log_date, account_scope, symbol)
);
CREATE TABLE rerating_kpi (
	symbol VARCHAR(30) NOT NULL, 
	nms FLOAT, 
	nms_band VARCHAR(20), 
	price_regime FLOAT, 
	earnings_acceleration FLOAT, 
	narrative_crowding FLOAT, 
	mcs FLOAT, 
	historical_similarity FLOAT, 
	frgs FLOAT, 
	frgs_confidence VARCHAR(10), 
	egr_ratio FLOAT, 
	egr_norm FLOAT, 
	egr_label VARCHAR(20), 
	expected_growth_index FLOAT, 
	price_rerating_index FLOAT, 
	phase_label VARCHAR(20), 
	phase_confidence VARCHAR(10), 
	risk_label VARCHAR(10), 
	lifecycle_x FLOAT, 
	lifecycle_y FLOAT, 
	confidence VARCHAR(10), 
	computed_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (symbol)
);
CREATE TABLE screener_cache (
	symbol VARCHAR(30) NOT NULL, 
	pe FLOAT, 
	roe FLOAT, 
	roce FLOAT, 
	eps FLOAT, 
	book_value FLOAT, 
	market_cap FLOAT, 
	dividend_yield FLOAT, 
	debt_to_equity FLOAT, 
	operating_margin FLOAT, 
	net_profit_margin FLOAT, 
	sales_growth FLOAT, 
	profit_growth FLOAT, 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	fetch_status VARCHAR(20) NOT NULL, 
	PRIMARY KEY (symbol)
);
CREATE TABLE shareholding_history (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	quarter VARCHAR(10) NOT NULL, 
	quarter_label VARCHAR(20), 
	quarter_end DATE, 
	promoter_holding FLOAT, 
	fii_holding FLOAT, 
	dii_holding FLOAT, 
	mutual_fund_holding FLOAT, 
	insurance_holding FLOAT, 
	government_holding FLOAT, 
	retail_holding FLOAT, 
	others_holding FLOAT, 
	promoter_change FLOAT, 
	fii_change FLOAT, 
	dii_change FLOAT, 
	mutual_fund_change FLOAT, 
	retail_change FLOAT, 
	insurance_change FLOAT, 
	source VARCHAR(40) NOT NULL, 
	confidence_score FLOAT, 
	payload_json TEXT, 
	fetched_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, pledged_pct FLOAT, pledged_change FLOAT, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_shareholding_symbol_q_src UNIQUE (symbol, quarter, source)
);
CREATE TABLE signal_alerts (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	alert_type VARCHAR(40) NOT NULL, 
	severity VARCHAR(10) NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	detail_json TEXT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	read_at DATETIME, 
	dedupe_key VARCHAR(120) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_signal_alerts_dedupe UNIQUE (dedupe_key), 
	UNIQUE (dedupe_key)
);
CREATE TABLE signal_episode (
	id INTEGER NOT NULL, 
	source VARCHAR(12) NOT NULL, 
	signal_type VARCHAR(32) NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	signal_date DATE NOT NULL, 
	last_seen DATE NOT NULL, 
	entry_trigger FLOAT, 
	stop FLOAT, 
	score_version VARCHAR(24), 
	meta_json TEXT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_signal_episode UNIQUE (source, signal_type, symbol, signal_date)
);
CREATE TABLE signal_history (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	signal_name VARCHAR(80) NOT NULL, 
	signal_value VARCHAR(80), 
	explanation TEXT, 
	confidence_score FLOAT, 
	feature_version VARCHAR(40), 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE state_transitions (
	id INTEGER NOT NULL, 
	account_scope VARCHAR(32) NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	transition_date DATE NOT NULL, 
	from_state VARCHAR(20), 
	to_state VARCHAR(20) NOT NULL, 
	reasons_json TEXT, 
	gv_before FLOAT, 
	gv_after FLOAT, 
	mps_before FLOAT, 
	mps_after FLOAT, 
	alloc_before FLOAT, 
	alloc_after FLOAT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE stock_fundamentals (
	symbol VARCHAR(30) NOT NULL, 
	pe FLOAT, 
	peg FLOAT, 
	roe FLOAT, 
	roce FLOAT, 
	beta FLOAT, 
	eps FLOAT, 
	book_value FLOAT, 
	debt_to_equity FLOAT, 
	market_cap FLOAT, 
	dividend_yield FLOAT, 
	sales_growth FLOAT, 
	profit_growth FLOAT, 
	operating_margin FLOAT, 
	net_profit_margin FLOAT, 
	source VARCHAR(40), 
	confidence_score FLOAT, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, validation_status VARCHAR(40), reconciliation_json TEXT, 
	PRIMARY KEY (symbol)
);
CREATE TABLE stock_metric_changes (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	change_date DATE NOT NULL, 
	quarter_label VARCHAR(10), 
	changes_json TEXT NOT NULL, 
	headline VARCHAR(200), 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE stock_momentum (
	symbol VARCHAR(30) NOT NULL, 
	momentum_score FLOAT, 
	return_1m FLOAT, 
	return_3m FLOAT, 
	return_6m FLOAT, 
	relative_volume FLOAT, 
	distance_from_52w_high FLOAT, 
	ema_alignment FLOAT, 
	breakout_strength FLOAT, 
	classification VARCHAR(30), 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, raw_momentum_score FLOAT, previous_score FLOAT, return_1y FLOAT, rank_1m FLOAT, rank_3m FLOAT, rank_6m FLOAT, rank_1y FLOAT, rank_rvol FLOAT, rank_52w FLOAT, rank_ema FLOAT, volatility_3m FLOAT, drawdown_from_52w_high FLOAT, avg_volume_1m FLOAT, penalty_total FLOAT, penalties_json TEXT, confidence_score FLOAT, rank_benchmark FLOAT, rank_sector FLOAT, benchmark_relative_3m FLOAT, sector VARCHAR(80), delivery_participation FLOAT, ema_220_price FLOAT, high_vol_days_30d INTEGER, ema_50_price FLOAT, high_vol_days_20d INTEGER, high_vol_days_10d INTEGER, prior_52w_low_completed FLOAT, prior_26w_low_completed FLOAT, return_from_26w_low_pct FLOAT, 
	PRIMARY KEY (symbol)
);
CREATE TABLE stock_results_calendar (
	symbol VARCHAR(30) NOT NULL, 
	latest_quarter VARCHAR(10), 
	results_date DATE, 
	results_type VARCHAR(10), 
	needs_refresh BOOLEAN NOT NULL, 
	last_checked_at DATETIME, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (symbol)
);
CREATE TABLE stock_unified_snapshot (
	symbol VARCHAR(30) NOT NULL, 
	last_price FLOAT, 
	previous_close FLOAT, 
	day_change_pct FLOAT, 
	price_source VARCHAR(20), 
	pe FLOAT, 
	peg FLOAT, 
	roe FLOAT, 
	roce FLOAT, 
	beta FLOAT, 
	eps FLOAT, 
	book_value FLOAT, 
	market_cap FLOAT, 
	debt_to_equity FLOAT, 
	operating_margin FLOAT, 
	net_profit_margin FLOAT, 
	sales_growth FLOAT, 
	profit_growth FLOAT, 
	sector VARCHAR(80), 
	fundamentals_source VARCHAR(30), 
	momentum_score FLOAT, 
	trend_score FLOAT, 
	fundamental_score FLOAT, 
	return_1m FLOAT, 
	return_3m FLOAT, 
	return_6m FLOAT, 
	return_1y FLOAT, 
	relative_volume FLOAT, 
	rank_52w FLOAT, 
	ema_alignment FLOAT, 
	nms FLOAT, 
	nms_band VARCHAR(20), 
	egr_ratio FLOAT, 
	egr_label VARCHAR(20), 
	frgs FLOAT, 
	phase_label VARCHAR(20), 
	risk_label VARCHAR(10), 
	promoter_holding FLOAT, 
	fii_holding FLOAT, 
	dii_holding FLOAT, 
	fii_change FLOAT, 
	dii_change FLOAT, 
	institutional_score FLOAT, 
	growth_visibility FLOAT, 
	mps FLOAT, 
	nms_mb_score FLOAT, 
	conviction_score FLOAT, 
	price_updated_at DATETIME, 
	fundamentals_updated_at DATETIME, 
	scores_updated_at DATETIME, 
	snapshot_built_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (symbol)
);
CREATE TABLE symbol_aliases (
	id INTEGER NOT NULL, 
	old_symbol VARCHAR(30) NOT NULL, 
	new_symbol VARCHAR(30) NOT NULL, 
	effective_date DATE, 
	reason VARCHAR(120), 
	source VARCHAR(40), 
	PRIMARY KEY (id)
);
CREATE TABLE thesis_notes (
	symbol VARCHAR(30) NOT NULL, 
	note TEXT, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (symbol)
);
CREATE TABLE trade_plans (
	id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	entry_price FLOAT NOT NULL, 
	stop_price FLOAT NOT NULL, 
	target_price FLOAT, 
	planned_qty FLOAT, 
	risk_pct FLOAT, 
	capital_base FLOAT, 
	notes TEXT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE trades (
	id INTEGER NOT NULL, 
	account_id INTEGER NOT NULL, 
	symbol VARCHAR(30) NOT NULL, 
	trade_date DATE NOT NULL, 
	side VARCHAR(4) NOT NULL, 
	quantity FLOAT NOT NULL, 
	price FLOAT NOT NULL, 
	order_id VARCHAR(50), 
	trade_id VARCHAR(50), 
	uploaded_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_trade_account_tradeid_symbol UNIQUE (account_id, trade_id, symbol), 
	FOREIGN KEY(account_id) REFERENCES accounts (id) ON DELETE CASCADE
);
CREATE TABLE "watchlist_items" (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                list_id INTEGER NOT NULL REFERENCES watchlist_lists(id) ON DELETE CASCADE,
                symbol VARCHAR(30) NOT NULL,
                company_name VARCHAR(160),
                note TEXT,
                position INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (list_id, symbol)
            );
CREATE TABLE watchlist_lists (
	id INTEGER NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	position INTEGER NOT NULL, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_analytics_snapshots_signal_type ON analytics_snapshots (signal_type);
CREATE INDEX ix_analytics_snapshots_snapshot_date ON analytics_snapshots (snapshot_date);
CREATE INDEX ix_analytics_snapshots_symbol ON analytics_snapshots (symbol);
CREATE INDEX ix_analytics_snapshots_symbol_date ON analytics_snapshots(symbol, snapshot_date, signal_type);
CREATE INDEX ix_audit_symbol_created ON data_audit_log(symbol, created_at);
CREATE INDEX ix_corporate_actions_action_date ON corporate_actions (action_date);
CREATE INDEX ix_corporate_actions_symbol ON corporate_actions (symbol);
CREATE INDEX ix_corporate_actions_symbol_date ON corporate_actions(symbol, action_date);
CREATE INDEX ix_corporate_filings_filed_at ON corporate_filings (filed_at);
CREATE INDEX ix_corporate_filings_symbol ON corporate_filings (symbol);
CREATE INDEX ix_data_audit_log_created_at ON data_audit_log (created_at);
CREATE INDEX ix_data_audit_log_event_type ON data_audit_log (event_type);
CREATE INDEX ix_data_audit_log_severity ON data_audit_log (severity);
CREATE INDEX ix_data_audit_log_source ON data_audit_log (source);
CREATE INDEX ix_data_audit_log_symbol ON data_audit_log (symbol);
CREATE INDEX ix_decision_history_account_scope ON decision_history (account_scope);
CREATE INDEX ix_decision_history_decision_date ON decision_history (decision_date);
CREATE INDEX ix_decision_history_state_transition_id ON decision_history (state_transition_id);
CREATE INDEX ix_decision_history_symbol ON decision_history (symbol);
CREATE INDEX ix_delivery_daily_metrics_symbol ON delivery_daily_metrics (symbol);
CREATE INDEX ix_delivery_daily_metrics_trade_date ON delivery_daily_metrics (trade_date);
CREATE INDEX ix_delivery_daily_symbol_date ON delivery_daily_metrics(symbol, trade_date);
CREATE INDEX ix_delivery_metrics_updated ON delivery_metrics(updated_at);
CREATE INDEX ix_delivery_metrics_updated_at ON delivery_metrics (updated_at);
CREATE INDEX ix_feature_store_feature_date ON feature_store (feature_date);
CREATE INDEX ix_feature_store_feature_name ON feature_store (feature_name);
CREATE INDEX ix_feature_store_frequency ON feature_store (frequency);
CREATE INDEX ix_feature_store_symbol ON feature_store (symbol);
CREATE INDEX ix_financial_statement_quarter_period_end ON financial_statement_quarter (period_end);
CREATE INDEX ix_financial_statement_quarter_symbol ON financial_statement_quarter (symbol);
CREATE INDEX ix_financial_statement_year_fiscal_year ON financial_statement_year (fiscal_year);
CREATE INDEX ix_financial_statement_year_symbol ON financial_statement_year (symbol);
CREATE UNIQUE INDEX ix_forward_estimate_cache_symbol ON forward_estimate_cache (symbol);
CREATE INDEX ix_fund_source_symbol_metric ON fundamentals_source_values(symbol, metric, source, as_of);
CREATE INDEX ix_fundamentals_source_values_as_of ON fundamentals_source_values (as_of);
CREATE INDEX ix_fundamentals_source_values_metric ON fundamentals_source_values (metric);
CREATE INDEX ix_fundamentals_source_values_source ON fundamentals_source_values (source);
CREATE INDEX ix_fundamentals_source_values_symbol ON fundamentals_source_values (symbol);
CREATE INDEX ix_guidance_items_symbol ON guidance_items (symbol);
CREATE INDEX ix_holding_thesis_states_account_scope ON holding_thesis_states (account_scope);
CREATE INDEX ix_holding_thesis_states_score_date ON holding_thesis_states (score_date);
CREATE INDEX ix_holding_thesis_states_symbol ON holding_thesis_states (symbol);
CREATE INDEX ix_holdings_account_id ON holdings (account_id);
CREATE INDEX ix_holdings_snap_acct_date ON holdings_snapshot_daily(account_id, snapshot_date);
CREATE INDEX ix_holdings_snapshot_daily_account_id ON holdings_snapshot_daily (account_id);
CREATE INDEX ix_holdings_snapshot_daily_snapshot_date ON holdings_snapshot_daily (snapshot_date);
CREATE INDEX ix_holdings_symbol ON holdings (symbol);
CREATE INDEX ix_index_history_cache_symbol ON index_history_cache (symbol);
CREATE INDEX ix_institutional_momentum_updated ON institutional_momentum(updated_at);
CREATE INDEX ix_institutional_momentum_updated_at ON institutional_momentum (updated_at);
CREATE INDEX ix_ipo_listings_listing_date ON ipo_listings (listing_date);
CREATE INDEX ix_kpi_basket_cache_points_series_id ON kpi_basket_cache_points (series_id);
CREATE INDEX ix_kpi_basket_cache_points_snapshot_id ON kpi_basket_cache_points (snapshot_id);
CREATE INDEX ix_kpi_basket_cache_points_trade_date ON kpi_basket_cache_points (trade_date);
CREATE INDEX ix_kpi_basket_cache_snapshots_cached_at ON kpi_basket_cache_snapshots (cached_at);
CREATE INDEX ix_kpi_basket_cache_snapshots_range_key ON kpi_basket_cache_snapshots (range_key);
CREATE INDEX ix_kpi_basket_cache_snapshots_top_n ON kpi_basket_cache_snapshots (top_n);
CREATE INDEX ix_kpi_basket_holding_snap_series_date ON kpi_basket_holdings(snapshot_id, series_id, rebalance_date);
CREATE INDEX ix_kpi_basket_holdings_rebalance_date ON kpi_basket_holdings (rebalance_date);
CREATE INDEX ix_kpi_basket_holdings_series_id ON kpi_basket_holdings (series_id);
CREATE INDEX ix_kpi_basket_holdings_snapshot_id ON kpi_basket_holdings (snapshot_id);
CREATE INDEX ix_kpi_basket_index_daily_cadence ON kpi_basket_index_daily (cadence);
CREATE INDEX ix_kpi_basket_index_daily_range_key ON kpi_basket_index_daily (range_key);
CREATE INDEX ix_kpi_basket_index_daily_series_id ON kpi_basket_index_daily (series_id);
CREATE INDEX ix_kpi_basket_index_daily_series_range_date ON kpi_basket_index_daily(series_id, range_key, top_n, cadence, trade_date);
CREATE INDEX ix_kpi_basket_index_daily_top_n ON kpi_basket_index_daily (top_n);
CREATE INDEX ix_kpi_basket_index_daily_trade_date ON kpi_basket_index_daily (trade_date);
CREATE INDEX ix_kpi_basket_membership_log_date_series ON kpi_basket_membership_log(series_id, top_n, log_date);
CREATE INDEX ix_kpi_basket_membership_log_log_date ON kpi_basket_membership_log (log_date);
CREATE INDEX ix_kpi_basket_membership_log_series_id ON kpi_basket_membership_log (series_id);
CREATE INDEX ix_kpi_basket_membership_log_top_n ON kpi_basket_membership_log (top_n);
CREATE INDEX ix_kpi_basket_point_snap_series_date ON kpi_basket_cache_points(snapshot_id, series_id, trade_date);
CREATE INDEX ix_kpi_basket_snapshot_range_top_cached ON kpi_basket_cache_snapshots(range_key, top_n, cached_at);
CREATE INDEX ix_kpi_basket_snapshot_range_top_cad_cached ON kpi_basket_cache_snapshots(range_key, top_n, cadence, cached_at);
CREATE INDEX ix_momentum_history_symbol_created ON momentum_score_history(symbol, created_at);
CREATE INDEX ix_momentum_score_history_created_at ON momentum_score_history (created_at);
CREATE INDEX ix_momentum_score_history_symbol ON momentum_score_history (symbol);
CREATE INDEX ix_multibagger_quarterly_scores_multibagger_score ON multibagger_quarterly_scores (multibagger_score);
CREATE INDEX ix_multibagger_quarterly_scores_research_id ON multibagger_quarterly_scores (research_id);
CREATE INDEX ix_multibagger_quarterly_scores_snapshot_date ON multibagger_quarterly_scores (snapshot_date);
CREATE UNIQUE INDEX ix_multibagger_research_symbol ON multibagger_research (symbol);
CREATE INDEX ix_ohlcv_daily_symbol ON ohlcv_daily (symbol);
CREATE INDEX ix_ohlcv_daily_symbol_date ON ohlcv_daily(symbol, trade_date);
CREATE INDEX ix_ohlcv_daily_trade_date ON ohlcv_daily (trade_date);
CREATE INDEX ix_portfolio_nav_daily_account_scope ON portfolio_nav_daily (account_scope);
CREATE INDEX ix_portfolio_nav_daily_nav_date ON portfolio_nav_daily (nav_date);
CREATE INDEX ix_portfolio_nav_scope_date ON portfolio_nav_daily(account_scope, nav_date);
CREATE UNIQUE INDEX ix_portfolio_optimizer_settings_account_scope ON portfolio_optimizer_settings (account_scope);
CREATE INDEX ix_portfolio_score_snapshots_account_scope ON portfolio_score_snapshots (account_scope);
CREATE INDEX ix_portfolio_score_snapshots_score_date ON portfolio_score_snapshots (score_date);
CREATE INDEX ix_portfolio_score_snapshots_symbol ON portfolio_score_snapshots (symbol);
CREATE INDEX ix_recommendation_log_account_scope ON recommendation_log (account_scope);
CREATE INDEX ix_recommendation_log_log_date ON recommendation_log (log_date);
CREATE INDEX ix_recommendation_log_symbol ON recommendation_log (symbol);
CREATE INDEX ix_rerating_kpi_computed_at ON rerating_kpi (computed_at);
CREATE INDEX ix_screener_cache_fetched_at ON screener_cache (fetched_at);
CREATE INDEX ix_shareholding_history_quarter ON shareholding_history (quarter);
CREATE INDEX ix_shareholding_history_symbol ON shareholding_history (symbol);
CREATE INDEX ix_shareholding_history_symbol_quarter ON shareholding_history(symbol, quarter);
CREATE INDEX ix_signal_alerts_alert_type ON signal_alerts (alert_type);
CREATE INDEX ix_signal_alerts_created_at ON signal_alerts (created_at);
CREATE INDEX ix_signal_alerts_symbol ON signal_alerts (symbol);
CREATE INDEX ix_signal_episode_signal_date ON signal_episode (signal_date);
CREATE INDEX ix_signal_episode_signal_type ON signal_episode (signal_type);
CREATE INDEX ix_signal_episode_source ON signal_episode (source);
CREATE INDEX ix_signal_episode_symbol ON signal_episode (symbol);
CREATE INDEX ix_signal_history_created_at ON signal_history (created_at);
CREATE INDEX ix_signal_history_signal_name ON signal_history (signal_name);
CREATE INDEX ix_signal_history_symbol ON signal_history (symbol);
CREATE INDEX ix_state_transitions_account_scope ON state_transitions (account_scope);
CREATE INDEX ix_state_transitions_symbol ON state_transitions (symbol);
CREATE INDEX ix_state_transitions_transition_date ON state_transitions (transition_date);
CREATE INDEX ix_stock_fundamentals_confidence ON stock_fundamentals(confidence_score);
CREATE INDEX ix_stock_fundamentals_updated ON stock_fundamentals(updated_at);
CREATE INDEX ix_stock_fundamentals_updated_at ON stock_fundamentals (updated_at);
CREATE INDEX ix_stock_metric_changes_change_date ON stock_metric_changes (change_date);
CREATE INDEX ix_stock_metric_changes_created_at ON stock_metric_changes (created_at);
CREATE INDEX ix_stock_metric_changes_symbol ON stock_metric_changes (symbol);
CREATE INDEX ix_stock_momentum_score ON stock_momentum(momentum_score);
CREATE INDEX ix_stock_momentum_updated ON stock_momentum(updated_at);
CREATE INDEX ix_stock_momentum_updated_at ON stock_momentum (updated_at);
CREATE INDEX ix_stock_results_calendar_needs_refresh ON stock_results_calendar (needs_refresh);
CREATE INDEX ix_stock_results_calendar_results_date ON stock_results_calendar (results_date);
CREATE INDEX ix_stock_unified_snapshot_snapshot_built_at ON stock_unified_snapshot (snapshot_built_at);
CREATE INDEX ix_symbol_aliases_new_symbol ON symbol_aliases (new_symbol);
CREATE INDEX ix_symbol_aliases_old_symbol ON symbol_aliases (old_symbol);
CREATE INDEX ix_trade_plans_status ON trade_plans (status);
CREATE INDEX ix_trade_plans_symbol ON trade_plans (symbol);
CREATE INDEX ix_trades_account_id ON trades (account_id);
CREATE INDEX ix_trades_symbol ON trades (symbol);
CREATE INDEX ix_trades_trade_date ON trades (trade_date);
CREATE INDEX ix_watchlist_items_list_position ON watchlist_items(list_id, position);
CREATE INDEX ix_watchlist_items_list_symbol ON watchlist_items(list_id, symbol);
CREATE INDEX ix_watchlist_items_position ON watchlist_items(position);
CREATE INDEX ix_watchlist_lists_position ON watchlist_lists (position);
