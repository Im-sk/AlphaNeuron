/**
 * Server-status subsystem
 *
 * Architecture
 * ─────────────
 * 1. `api/client.ts` fires custom window events:
 *      "pa:server:maintenance" — backend returned HTTP 503 (maintenance mode)
 *      "pa:server:unreachable" — network-level failure (ECONNREFUSED / fetch failed)
 *      "pa:server:ok"          — health check succeeded after a bad state
 *
 * 2. `ServerStatusProvider` (wraps the whole app in main.tsx) listens for those
 *    events and also polls /api/health on a fixed interval when status != "ok".
 *
 * 3. Any component can call `useServerStatus()` to read the current state.
 *
 * 4. `App.tsx` gates rendering: if status !== "ok" it renders `MaintenancePage`
 *    instead of the normal shell.
 *
 * Recovering from maintenance
 * ───────────────────────────
 * When /api/health comes back with status==="ok" the provider transitions back
 * to "ok" and the normal app re-mounts — no page reload needed.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

export type ServerStatus = "ok" | "maintenance" | "unreachable";

export interface ServerStatusValue {
  status: ServerStatus;
  /** Human-readable description (set by server or fallback). */
  message: string;
  /** Seconds remaining until the next automatic health re-check. 0 while idle/ok. */
  retryIn: number;
  /** Trigger an immediate health check + reset the retry timer. */
  checkNow: () => void;
}

const ServerStatusContext = createContext<ServerStatusValue | undefined>(undefined);

/** Interval between automatic health re-checks when status is not "ok". */
const RETRY_INTERVAL_S = 30;

export function ServerStatusProvider({ children }: { children: ReactNode }) {
  const [status, setStatus]   = useState<ServerStatus>("ok");
  const [message, setMessage] = useState("");
  const [retryIn, setRetryIn] = useState(0);

  const retryTimer    = useRef<ReturnType<typeof setInterval> | null>(null);
  const countdownRef  = useRef<ReturnType<typeof setInterval> | null>(null);
  const isBadRef      = useRef(false); // true while status !== "ok"

  // ── countdown ticker ────────────────────────────────────────────────────
  const startCountdown = useCallback(() => {
    if (countdownRef.current) clearInterval(countdownRef.current);
    setRetryIn(RETRY_INTERVAL_S);
    countdownRef.current = setInterval(() => {
      setRetryIn((prev) => {
        if (prev <= 1) {
          if (countdownRef.current) clearInterval(countdownRef.current);
          return 0;
        }
        return prev - 1;
      });
    }, 1_000);
  }, []);

  const stopCountdown = useCallback(() => {
    if (countdownRef.current) clearInterval(countdownRef.current);
    setRetryIn(0);
  }, []);

  // ── health probe ─────────────────────────────────────────────────────────
  const probe = useCallback(async () => {
    try {
      const res = await fetch("/api/health", {
        method: "GET",
        cache: "no-store",
      });
      if (res.status === 503) {
        const body = await res.json().catch(() => ({})) as Record<string, unknown>;
        setStatus("maintenance");
        setMessage(
          typeof body.message === "string"
            ? body.message
            : "We're making some improvements. Back shortly."
        );
        isBadRef.current = true;
      } else if (res.ok) {
        setStatus("ok");
        setMessage("");
        isBadRef.current = false;
        stopCountdown();
        if (retryTimer.current) clearInterval(retryTimer.current);
        window.dispatchEvent(new CustomEvent("pa:server:ok"));
      }
    } catch {
      setStatus("unreachable");
      setMessage("Cannot reach the server. Check your connection or wait a moment.");
      isBadRef.current = true;
    }
  }, [stopCountdown]);

  // ── start polling loop ───────────────────────────────────────────────────
  const startPolling = useCallback(() => {
    if (retryTimer.current) clearInterval(retryTimer.current);
    retryTimer.current = setInterval(async () => {
      await probe();
      if (isBadRef.current) startCountdown();
    }, RETRY_INTERVAL_S * 1_000);
  }, [probe, startCountdown]);

  // ── public: manual check now ─────────────────────────────────────────────
  const checkNow = useCallback(async () => {
    stopCountdown();
    await probe();
    if (isBadRef.current) {
      startCountdown();
      startPolling();
    }
  }, [probe, stopCountdown, startCountdown, startPolling]);

  // ── listen for events from api/client.ts ─────────────────────────────────
  useEffect(() => {
    const onMaintenance = (e: Event) => {
      const detail = (e as CustomEvent<{message?: string}>).detail ?? {};
      setStatus("maintenance");
      setMessage(detail.message ?? "System is under maintenance. Back shortly.");
      isBadRef.current = true;
      startCountdown();
      startPolling();
    };

    const onUnreachable = (e: Event) => {
      const detail = (e as CustomEvent<{message?: string}>).detail ?? {};
      setStatus("unreachable");
      setMessage(detail.message ?? "Cannot reach the server.");
      isBadRef.current = true;
      startCountdown();
      startPolling();
    };

    const onOk = () => {
      setStatus("ok");
      setMessage("");
      isBadRef.current = false;
      stopCountdown();
      if (retryTimer.current) clearInterval(retryTimer.current);
    };

    window.addEventListener("pa:server:maintenance", onMaintenance);
    window.addEventListener("pa:server:unreachable", onUnreachable);
    window.addEventListener("pa:server:ok",          onOk);

    return () => {
      window.removeEventListener("pa:server:maintenance", onMaintenance);
      window.removeEventListener("pa:server:unreachable", onUnreachable);
      window.removeEventListener("pa:server:ok",          onOk);
      if (retryTimer.current)   clearInterval(retryTimer.current);
      if (countdownRef.current) clearInterval(countdownRef.current);
    };
  }, [startCountdown, startPolling, stopCountdown]);

  return (
    <ServerStatusContext.Provider value={{ status, message, retryIn, checkNow }}>
      {children}
    </ServerStatusContext.Provider>
  );
}

export function useServerStatus(): ServerStatusValue {
  const ctx = useContext(ServerStatusContext);
  if (!ctx) throw new Error("useServerStatus must be used within ServerStatusProvider");
  return ctx;
}
