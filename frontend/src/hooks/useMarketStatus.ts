import { useEffect, useState } from "react";
import { getMarketInfo, type MarketInfo } from "@/lib/marketHours";

/**
 * Subscribes to NSE market status, recomputed at the top of every minute so
 * the UI flips automatically when the market opens or closes.
 */
export function useMarketStatus(): MarketInfo {
  const [info, setInfo] = useState<MarketInfo>(() => getMarketInfo());

  useEffect(() => {
    // Align the first tick to the next minute boundary so transitions
    // (e.g. 15:30 -> 15:31) land at the right moment.
    const now = new Date();
    const msToNextMinute = 60_000 - (now.getSeconds() * 1000 + now.getMilliseconds());

    let interval: number | undefined;
    const timeout = window.setTimeout(() => {
      setInfo(getMarketInfo());
      interval = window.setInterval(() => setInfo(getMarketInfo()), 60_000);
    }, msToNextMinute);

    return () => {
      window.clearTimeout(timeout);
      if (interval !== undefined) window.clearInterval(interval);
    };
  }, []);

  return info;
}
