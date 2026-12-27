import { create } from "zustand";
import { persist } from "zustand/middleware";

export type WatchlistItem = {
  symbol: string;
  companyName?: string | null;
  note?: string;
};

export type WatchlistSortKey =
  | "symbol"
  | "last_price"
  | "day_change_pct"
  | "return_1w_pct"
  | "return_1m_pct"
  | "return_3m_pct"
  | "return_1y_pct"
  | "volume"
  | "volume_1w_avg"
  | "volume_1m_avg"
  | "volume_3m_avg"
  | "delivery_pct"
  | "avg_delivery_1w"
  | "avg_delivery_1m"
  | "rsi"
  | "momentum_score"
  | "trend_score"
  | "fundamental_score"
  | "upside_potential"
  | "fii_change"
  | "dii_change"
  | "nms"
  | "egr_norm"
  | "frgs";

/** Momentum scoring mode for the watchlist table.
 *  - `balanced` (default) — institutional + 3M/6M price (the canonical engine)
 *  - `short`              — frontend-only re-weighting biased toward 1W/1M for
 *                          breakout-catching. Does NOT mutate persisted scores. */
export type MomentumMode = "balanced" | "short";

type WatchlistState = {
  items: WatchlistItem[];
  /** Selected server watchlist list id; null until lists load from API. */
  activeListId: number | null;
  sortKey: WatchlistSortKey;
  sortDir: "asc" | "desc";
  filter: string;
  momentumMode: MomentumMode;
  hydratedFromBackend: boolean;
  setActiveListId: (id: number | null) => void;
  setItems: (items: WatchlistItem[], source?: "backend" | "local") => void;
  addItem: (item: WatchlistItem) => void;
  removeItem: (symbol: string) => void;
  updateNote: (symbol: string, note: string | null) => void;
  moveItem: (symbol: string, dir: -1 | 1) => void;
  setSort: (key: WatchlistSortKey) => void;
  setFilter: (filter: string) => void;
  setMomentumMode: (mode: MomentumMode) => void;
};

function normalize(symbol: string): string {
  return symbol.trim().toUpperCase();
}

export const useWatchlistStore = create<WatchlistState>()(
  persist(
    (set) => ({
      items: [],
      activeListId: null,
      sortKey: "momentum_score",
      sortDir: "desc",
      filter: "",
      momentumMode: "balanced",
      hydratedFromBackend: false,
      setActiveListId: (id) => set({ activeListId: id }),
      setItems: (items, source = "local") =>
        set({
          items: items
            .map((item) => ({
              symbol: normalize(item.symbol),
              companyName: item.companyName ?? null,
              note: item.note?.trim() || undefined,
            }))
            .filter((item) => item.symbol.length > 0),
          hydratedFromBackend: source === "backend",
        }),
      addItem: (item) =>
        set((state) => {
          const symbol = normalize(item.symbol);
          if (!symbol || state.items.some((x) => x.symbol === symbol)) {
            return state;
          }
          return {
            items: [
              ...state.items,
              {
                symbol,
                companyName: item.companyName ?? null,
                note: item.note?.trim() || undefined,
              },
            ],
          };
        }),
      removeItem: (symbol) =>
        set((state) => ({
          items: state.items.filter((x) => x.symbol !== normalize(symbol)),
        })),
      updateNote: (symbol, note) =>
        set((state) => ({
          items: state.items.map((item) =>
            item.symbol === normalize(symbol)
              ? { ...item, note: note?.trim() || undefined }
              : item
          ),
        })),
      moveItem: (symbol, dir) =>
        set((state) => {
          const idx = state.items.findIndex((x) => x.symbol === normalize(symbol));
          if (idx < 0) return state;
          const nextIdx = idx + dir;
          if (nextIdx < 0 || nextIdx >= state.items.length) return state;
          const items = [...state.items];
          const [item] = items.splice(idx, 1);
          items.splice(nextIdx, 0, item);
          return { items };
        }),
      setSort: (key) =>
        set((state) => ({
          sortKey: key,
          sortDir:
            state.sortKey === key
              ? state.sortDir === "asc"
                ? "desc"
                : "asc"
              : key === "symbol"
              ? "asc"
              : "desc",
        })),
      setFilter: (filter) => set({ filter }),
      setMomentumMode: (mode) => set({ momentumMode: mode }),
    }),
    {
      name: "custom_watchlist_store_v2",
      partialize: (state) => ({
        items: state.items,
        activeListId: state.activeListId,
        sortKey: state.sortKey,
        sortDir: state.sortDir,
        filter: state.filter,
        momentumMode: state.momentumMode,
      }),
    }
  )
);
