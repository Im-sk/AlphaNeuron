import { useQuery, type QueryKey, type UseQueryOptions } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { WatchlistMetric } from "@/types/api";

type Options = Omit<
  UseQueryOptions<WatchlistMetric[], Error, WatchlistMetric[], QueryKey>,
  "queryKey" | "queryFn"
>;

/**
 * Shared `api.watchlistMetrics(symbols)` query. Callers keep their own `queryKey`
 * (cache identity) and react-query options (staleTime, enabled, refetchInterval,
 * placeholderData, ...), so migrating an existing inline `useQuery` is a pure swap:
 *
 *   const metricsQ = useWatchlistMetrics(["scanner-metrics", key], symbols, { staleTime: 60_000 });
 *
 * `enabled` defaults to "there is at least one symbol".
 */
export function useWatchlistMetrics(
  queryKey: QueryKey,
  symbols: string[],
  options: Options = {},
) {
  return useQuery<WatchlistMetric[], Error, WatchlistMetric[], QueryKey>({
    enabled: symbols.length > 0,
    ...options,
    queryKey,
    queryFn: () => api.watchlistMetrics(symbols),
  });
}
