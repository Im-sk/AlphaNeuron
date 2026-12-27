import { useMemo, useState } from "react";
import { AlertTriangle, Info, Link2, X } from "lucide-react";
import type { Account } from "@/types/api";
import { fmtIsoDateTime } from "@/lib/format";

const STORAGE_EXPIRED = "pa:dismiss-kite-expired";
const STORAGE_FIRST = "pa:dismiss-kite-first-sync";
const STORAGE_STALE = "pa:dismiss-kite-stale";

/** Holdings older than this are flagged as possibly stale (broker-side). */
const STALE_SYNC_MS = 72 * 60 * 60 * 1000;

function namesJoined(accounts: Account[]): string {
  return accounts.map((a) => a.name).join(", ");
}

interface Props {
  accounts: Account[];
  onOpenKite: () => void;
}

/**
 * Global strip below the header when Kite needs attention — expired session,
 * first-time sync, or old last_sync (stale-while-revalidate messaging).
 */
export function KiteSessionBanner({ accounts, onOpenKite }: Props) {
  const [dismissedExpired, setDismissedExpired] = useState(() =>
    sessionStorage.getItem(STORAGE_EXPIRED) === "1"
  );
  const [dismissedFirst, setDismissedFirst] = useState(() =>
    sessionStorage.getItem(STORAGE_FIRST) === "1"
  );
  const [dismissedStale, setDismissedStale] = useState(() =>
    sessionStorage.getItem(STORAGE_STALE) === "1"
  );

  const expired = useMemo(
    () => accounts.filter((a) => a.kite_connected && a.kite_session_status === "expired"),
    [accounts]
  );

  const needsFirstSync = useMemo(
    () =>
      accounts.filter(
        (a) =>
          a.kite_connected &&
          a.kite_app_ready &&
          !a.kite_last_sync_at &&
          a.kite_session_status !== "expired"
      ),
    [accounts]
  );

  const staleSynced = useMemo(() => {
    const now = Date.now();
    return accounts.filter((a) => {
      if (!a.kite_connected || a.kite_session_status === "expired") return false;
      if (!a.kite_last_sync_at) return false;
      const t = new Date(a.kite_last_sync_at).getTime();
      if (Number.isNaN(t)) return false;
      return now - t > STALE_SYNC_MS;
    });
  }, [accounts]);

  const tier = useMemo(() => {
    if (expired.length > 0 && !dismissedExpired) return "expired" as const;
    if (needsFirstSync.length > 0 && !dismissedFirst) return "first" as const;
    if (staleSynced.length > 0 && !dismissedStale) return "stale" as const;
    return null;
  }, [
    expired.length,
    needsFirstSync.length,
    staleSynced.length,
    dismissedExpired,
    dismissedFirst,
    dismissedStale,
  ]);

  if (!tier) return null;

  function dismiss(key: typeof STORAGE_EXPIRED | typeof STORAGE_FIRST | typeof STORAGE_STALE) {
    sessionStorage.setItem(key, "1");
    if (key === STORAGE_EXPIRED) setDismissedExpired(true);
    if (key === STORAGE_FIRST) setDismissedFirst(true);
    if (key === STORAGE_STALE) setDismissedStale(true);
  }

  const strip = "theme-morph-fast border-t border-b";
  const inner =
    "max-w-[1800px] mx-auto w-full px-4 sm:px-6 py-2.5 flex flex-wrap items-start gap-3 justify-between";

  if (tier === "expired") {
    return (
      <div
        className={`${strip} border-warn/25 bg-warn/[0.12] dark:bg-warn/[0.14]`}
        role="alert"
      >
        <div className={inner}>
          <div className="flex gap-2 min-w-0 flex-1">
            <AlertTriangle
              className="shrink-0 text-warn-strong mt-0.5"
              size={18}
              aria-hidden
            />
            <p className="text-sm text-fg/90 leading-snug">
              <span className="font-semibold text-warn-strong">Zerodha session expired</span>
              {expired.length ? (
                <>
                  {" "}
                  ({namesJoined(expired)}). Figures on this page still reflect your{" "}
                  <strong className="text-fg">last successful sync</strong> — we keep showing them until you
                  reconnect (stale-while-revalidate). Open{" "}
                  <strong className="text-fg">Kite</strong> → Connect / re-login → Sync from
                  Kite to refresh holdings.
                </>
              ) : null}
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onOpenKite}
              className="btn-primary btn-sm"
            >
              <Link2 size={14} /> Open Kite
            </button>
            <button
              type="button"
              className="text-muted hover:text-fg p-1 rounded-lg transition-colors hover:bg-hover"
              aria-label="Dismiss"
              onClick={() => dismiss(STORAGE_EXPIRED)}
            >
              <X size={18} />
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (tier === "first") {
    return (
      <div
        className={`${strip} border-brand/25 bg-brand/[0.10] dark:bg-brand/[0.12]`}
        role="status"
      >
        <div className={inner}>
          <div className="flex gap-2 min-w-0 flex-1">
            <Info className="shrink-0 text-brand mt-0.5" size={18} aria-hidden />
            <p className="text-sm text-fg/90 leading-snug">
              <span className="font-semibold text-fg">Finish loading holdings</span> —{" "}
              {namesJoined(needsFirstSync)} linked to Kite but not synced yet. Open{" "}
              <strong className="text-fg">Kite</strong> and run <strong className="text-fg">Sync from Kite</strong>.
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onOpenKite}
              className="btn-primary btn-sm"
            >
              <Link2 size={14} /> Open Kite
            </button>
            <button
              type="button"
              className="text-muted hover:text-fg p-1 rounded-lg transition-colors hover:bg-hover"
              aria-label="Dismiss"
              onClick={() => dismiss(STORAGE_FIRST)}
            >
              <X size={18} />
            </button>
          </div>
        </div>
      </div>
    );
  }

  const oldest = staleSynced
    .map((a) => ({ a, t: a.kite_last_sync_at ? new Date(a.kite_last_sync_at).getTime() : 0 }))
    .sort((x, y) => x.t - y.t)[0];
  const oldestLabel = oldest?.a.kite_last_sync_at
    ? fmtIsoDateTime(oldest.a.kite_last_sync_at)
    : null;

  return (
    <div
      className={`${strip} border-line bg-fg/[0.04] dark:bg-white/[0.05]`}
      role="status"
    >
      <div className={inner}>
        <div className="flex gap-2 min-w-0 flex-1">
          <Info className="shrink-0 text-muted mt-0.5" size={18} aria-hidden />
          <p className="text-sm text-fg/90 leading-snug">
            <span className="font-semibold text-fg">Broker data may be dated</span> — last Kite
            sync for {namesJoined(staleSynced)}
            {oldestLabel ? (
              <>
                {" "}
                was <strong className="text-fg">{oldestLabel}</strong> (over 72h ago). The app keeps serving that
                snapshot and refreshes <strong className="text-fg">Yahoo</strong> quotes; run{" "}
                <strong className="text-fg">Sync from Kite</strong> for latest Zerodha positions.
              </>
            ) : (
              <> over 72 hours ago. Sync from Kite when convenient.</>
            )}
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={onOpenKite}
            className="btn-ghost btn-sm"
          >
            <Link2 size={14} /> Kite
          </button>
          <button
            type="button"
            className="text-muted hover:text-fg p-1 rounded-lg transition-colors hover:bg-hover"
            aria-label="Dismiss"
            onClick={() => dismiss(STORAGE_STALE)}
          >
            <X size={18} />
          </button>
        </div>
      </div>
    </div>
  );
}
