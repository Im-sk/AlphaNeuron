/** Live market regime detector types (advisory only). */

export type MarketRegime = "Risk-On" | "Neutral" | "Risk-Off";
export type MarketRegimeAlias = "Bull" | "Sideways" | "Correction";

export interface RegimeSignalVote {
  value?: number | null;
  vote?: number | null;
  threshold?: string;
  [key: string]: unknown;
}

export interface BasketWeightTilt {
  aggressive_basket_tilt_pct: number;
  defensive_basket_tilt_pct: number;
  equity_multiplier: number;
  note: string;
}

export interface RegimeCurrentResponse {
  regime: MarketRegime;
  regime_alias: MarketRegimeAlias;
  confidence: number;
  vote_sum: number;
  votes_cast: number;
  signals: Record<string, RegimeSignalVote | Record<string, unknown>>;
  rules: Record<string, unknown>;
  basket_weight_tilt: BasketWeightTilt;
  data_gaps: string[];
  blockers: string[];
  meta: {
    nifty_symbol: string;
    nifty_bars: number;
    nifty_as_of: string | null;
    computed_at: string;
    advisory_only: boolean;
  };
}
