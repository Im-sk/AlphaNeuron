export type StockFiling = {
  id: number;
  filed_at: string;
  category: string;
  headline: string;
  short: string | null;
  url: string;
  points: string[];
  verdict: "good" | "bad" | null;
  big: boolean;
  falling: boolean;
  rising: boolean;
  delivery_x: number | null;
  day1_pct: number | null;
  week_pct: number | null;
  week: StockWeek | null;
};

/** Price and delivery from a week before a filing to up to a week after it. */
export type StockWeek = {
  from: string;
  to: string;
  price_pct: number;
  big_day: string;
  big_pct: number;
  delivery_x: number | null;
  peak_day: string | null;
  peak_x: number | null;
};

export type StockFilings = {
  symbol: string;
  followed: boolean;
  days: number;
  items: StockFiling[];
};
