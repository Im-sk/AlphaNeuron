import { useEffect, useState } from "react";

/**
 * Subscribe to a CSS media query. SSR-safe: returns `defaultValue` when
 * `window.matchMedia` is unavailable, then syncs on mount.
 */
export function useMediaQuery(query: string, defaultValue = false): boolean {
  const get = () =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia(query).matches
      : defaultValue;
  const [matches, setMatches] = useState<boolean>(get);

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const mql = window.matchMedia(query);
    const onChange = () => setMatches(mql.matches);
    onChange();
    mql.addEventListener("change", onChange);
    return () => mql.removeEventListener("change", onChange);
  }, [query]);

  return matches;
}
