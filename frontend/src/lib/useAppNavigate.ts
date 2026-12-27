import { useCallback, useEffect, useState } from "react";

const NAV_EVENT = "pa:navigate";

/**
 * Lightweight SPA paths without react-router (works with Vite dev server).
 * Broadcasts a shared `pa:navigate` event so any component calling
 * `useAppPath().navigate(...)` updates the root App shell immediately.
 */
export function useAppPath() {
  const [path, setPath] = useState(() => window.location.pathname);

  const navigate = useCallback((to: string) => {
    const next = to.startsWith("/") ? to : `/${to}`;
    const currentFull = window.location.pathname + window.location.search;
    if (next !== currentFull) {
      window.history.pushState({}, "", next);
      window.dispatchEvent(new Event(NAV_EVENT));
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }, []);

  useEffect(() => {
    const sync = () => setPath(window.location.pathname);
    window.addEventListener("popstate", sync);
    window.addEventListener(NAV_EVENT, sync);
    return () => {
      window.removeEventListener("popstate", sync);
      window.removeEventListener(NAV_EVENT, sync);
    };
  }, []);

  return { path, navigate };
}
