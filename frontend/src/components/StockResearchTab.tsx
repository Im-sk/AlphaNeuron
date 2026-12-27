import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { api } from "@/api/client";
import { GrowthScenariosCard } from "@/components/GrowthScenariosCard";
import { SectorRankingCard } from "@/components/SectorRankingCard";
import { RecentFilingsCard } from "@/components/RecentFilingsCard";
import { QualityScoresCard } from "@/components/QualityScoresCard";
import { CanonScoreCard } from "@/components/CanonScoreCard";
import { SimilarStocksPanel } from "@/components/SimilarStocksPanel";
import { StockDeepDiveModal } from "@/components/StockDeepDiveModal";

interface Props {
  initialSymbol?: string | null;
  onSymbolChange?: (symbol: string | null) => void;
}

/** Analyze → Stock Research: pick a watchlist symbol or search any NSE company/symbol. */
export function StockResearchTab({ initialSymbol, onSymbolChange }: Props = {}) {
  const itemsQ = useQuery({
    queryKey: ["scanner-watchlist-items"],
    queryFn: () => api.watchlist(),
    staleTime: 5 * 60_000,
  });
  const symbols = useMemo(
    () => [...new Set((itemsQ.data ?? []).map((i) => i.symbol.toUpperCase()))].sort(),
    [itemsQ.data]
  );

  const [picked, setPicked] = useState<string>(() =>
    initialSymbol ? initialSymbol.trim().toUpperCase() : ""
  );
  const [searchInput, setSearchInput] = useState<string>("");
  const [searchOpen, setSearchOpen] = useState<boolean>(false);
  const [deepDiveOpen, setDeepDiveOpen] = useState(false);
  const searchWrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!initialSymbol) return;
    const clean = initialSymbol.trim().toUpperCase();
    if (clean) {
      setPicked(clean);
      setSearchInput("");
    }
  }, [initialSymbol]);

  useEffect(() => {
    function onDoc(e: MouseEvent) {
      if (searchWrapRef.current?.contains(e.target as Node)) return;
      setSearchOpen(false);
    }
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  const suggestionsQ = useQuery({
    queryKey: ["stock-research-search", searchInput],
    queryFn: () => api.symbolSearch(searchInput.trim(), 8),
    enabled: searchInput.trim().length >= 2,
    staleTime: 30_000,
  });

  const symbol = (picked || symbols[0] || "").toUpperCase();

  useEffect(() => {
    onSymbolChange?.(symbol || null);
  }, [symbol, onSymbolChange]);

  function selectStock(sym: string) {
    const clean = sym.trim().toUpperCase();
    if (!clean) return;
    setPicked(clean);
    setSearchInput("");
    setSearchOpen(false);
  }

  return (
    <div className="space-y-4">
      <div className="card p-4 sm:p-5 flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
        <div className="min-w-0">
          <h2 className="text-base font-semibold text-fg tracking-tight">Stock Research</h2>
          <p className="text-xs text-muted mt-0.5">
            Compare 5/10y forward growth scenarios, sector percentile rank, quality scores, and similar peers.
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-2.5">
          <label className="flex flex-col gap-1">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-muted">
              Watchlist symbol
            </span>
            <select
              className="input-base h-9 min-w-[144px] py-0 text-sm"
              value={symbols.includes(symbol) ? symbol : ""}
              onChange={(e) => {
                if (e.target.value) selectStock(e.target.value);
              }}
            >
              {!symbols.includes(symbol) && symbol ? (
                <option value="">{symbol} (search)</option>
              ) : null}
              {symbols.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </label>

          {/* Full NSE company name & symbol autocomplete search */}
          <div ref={searchWrapRef} className="relative flex flex-col gap-1 w-full sm:w-64">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-muted">
              Search any NSE stock
            </span>
            <div className="relative">
              <Search
                size={14}
                className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted"
                aria-hidden
              />
              <input
                type="text"
                className="input-base h-9 w-full pl-8 pr-3 py-0 text-sm placeholder:normal-case"
                placeholder="Search name or symbol (e.g. Dixon)"
                aria-label="Search any NSE stock by name or symbol"
                value={searchInput}
                onFocus={() => setSearchOpen(true)}
                onChange={(e) => {
                  setSearchInput(e.target.value);
                  setSearchOpen(true);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Escape") {
                    setSearchOpen(false);
                  } else if (e.key === "Enter") {
                    e.preventDefault();
                    const first = suggestionsQ.data?.[0]?.symbol;
                    selectStock(first || searchInput);
                  }
                }}
              />
            </div>

            {searchOpen && searchInput.trim().length >= 2 ? (
              <div className="glass-menu dropdown-open absolute left-0 right-0 top-[calc(100%+6px)] z-40 max-h-72 overflow-y-auto py-1">
                {suggestionsQ.isLoading ? (
                  <div className="px-3 py-2.5 text-xs text-muted">Searching NSE…</div>
                ) : (suggestionsQ.data?.length ?? 0) === 0 ? (
                  <button
                    type="button"
                    onClick={() => selectStock(searchInput)}
                    className="block w-full text-left px-3 py-2 text-xs text-muted hover:bg-hover hover:text-fg"
                  >
                    Research <strong className="text-fg">{searchInput.trim().toUpperCase()}</strong> directly
                  </button>
                ) : (
                  (suggestionsQ.data ?? []).map((r) => (
                    <button
                      key={r.symbol}
                      type="button"
                      onClick={() => selectStock(r.symbol)}
                      className="flex w-full items-baseline justify-between gap-2 text-left px-3 py-2 text-xs hover:bg-hover transition-colors"
                    >
                      <span className="font-semibold text-fg shrink-0">{r.symbol}</span>
                      <span className="text-muted truncate">{r.name}</span>
                    </button>
                  ))
                )}
              </div>
            ) : null}
          </div>

          {symbol ? (
            <button
              type="button"
              className="btn-primary rounded-full h-9 px-4 py-0 text-xs font-semibold"
              onClick={() => setDeepDiveOpen(true)}
            >
              Full deep dive
            </button>
          ) : null}
        </div>
      </div>
      {symbol ? (
        <div className="grid gap-4 lg:grid-cols-2 items-stretch [&>*]:min-w-0">
          <GrowthScenariosCard symbol={symbol} />
          <SectorRankingCard symbol={symbol} />
          <QualityScoresCard symbol={symbol} />
          <CanonScoreCard symbol={symbol} />
          <div className="lg:col-span-2">
            <RecentFilingsCard symbol={symbol} />
          </div>
          <div className="lg:col-span-2">
            <SimilarStocksPanel
              symbol={symbol}
              onSelectSymbol={(s) => selectStock(s)}
            />
          </div>
        </div>
      ) : (
        <div className="card p-6 text-center text-sm text-muted">
          Add symbols to a watchlist or search any NSE stock above to research it here.
        </div>
      )}
      <StockDeepDiveModal
        symbol={symbol}
        open={deepDiveOpen}
        onClose={() => setDeepDiveOpen(false)}
      />
    </div>
  );
}
