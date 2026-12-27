/** STCG / LTCG tax report types (Estimate, not tax advice). */

export interface TaxRulePublic {
  effective_from: string;
  stcg_rate: number;
  ltcg_rate: number;
  ltcg_exemption: number;
  cess_rate: number;
  label: string;
}

export interface TaxCarryForwardRow {
  origin_fy: string;
  stcg_loss: number;
  ltcg_loss: number;
  expires_after_fy: string;
  note: string;
}

export interface TaxTradeLine {
  symbol: string;
  isin?: string | null;
  buy_date: string;
  sell_date: string;
  qty: number;
  cost: number;
  sale_value: number;
  gain: number;
  holding_days: number;
  term: "STCG" | "LTCG" | "INTRADAY" | string;
  stcg_rate: number;
  ltcg_rate: number;
  applicable_rate: number | null;
  fy: string;
  account_id?: number | null;
  sell_trade_id?: string | null;
}

export interface TaxUnmatchedSell {
  symbol: string;
  isin?: string | null;
  sell_date: string;
  qty: number;
  sale_value: number;
  reason: string;
  fy: string;
  account_id?: number | null;
}

export interface TaxRateBucket {
  term: "STCG" | "LTCG" | "INTRADAY" | string;
  rate: number;
  gross_gain: number;
  reduction: number;
  taxable: number;
  tax: number;
}

export interface TaxFySummary {
  fy: string;
  stcg_total: number;
  ltcg_total: number;
  /** Same-day buy+sell — speculative business income (slab rate), not in capital gains. */
  intraday_total?: number;
  intraday_note?: string;
  ltcg_exemption_limit: number;
  ltcg_exemption_applied: number;
  taxable_stcg: number;
  taxable_ltcg: number;
  stcg_rate: number;
  ltcg_rate: number;
  cess_rate: number;
  tax_before_cess: number;
  cess: number;
  estimated_tax: number;
  stcg_loss_set_off_against_ltcg: number;
  brought_forward_stcg_used: number;
  brought_forward_ltcg_used: number;
  carry_forward: TaxCarryForwardRow[];
  setoff_notes: string[];
  rule_label?: string | null;
  rate_buckets?: TaxRateBucket[];
  mixed_rate_fy?: boolean;
  assumptions?: string[];
  needs_professional_review?: boolean;
  trade_count: number;
  unmatched_sell_count?: number;
  unmatched_sell_qty?: number;
  unmatched_sell_value?: number;
  warning?: string | null;
  disclaimer: string;
  trades?: TaxTradeLine[];
  unmatched_sells?: TaxUnmatchedSell[];
}

export interface TaxReportResponse {
  disclaimer: string;
  caveats: string[];
  assumptions?: string[];
  needs_professional_review?: boolean;
  incomplete_ledger_warning?: string | null;
  tax_rules: TaxRulePublic[];
  accounts: string;
  account_ids: number[];
  trade_count: number;
  closed_lot_count: number;
  matched_realized_pnl: number;
  tradebook_realized_pnl: number;
  realized_pnl_match: boolean;
  overrides: {
    stcg_rate: number | null;
    ltcg_rate: number | null;
    exemption: number | null;
  };
  unmatched_sells_total: number;
  fy: string | null;
  summary: TaxFySummary | null;
  by_fy: TaxFySummary[] | null;
}

export interface TaxReportQuery {
  accounts?: string;
  fy?: string;
  stcg_rate?: number;
  ltcg_rate?: number;
  exemption?: number;
}
