/**
 * AlertsBell — header bell with unread badge + dropdown list.
 * Lead mount: AppShell header next to MarketStatusBadge / ThemeToggle.
 */

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { createPortal } from "react-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import clsx from "clsx";
import { signalAlertsApi } from "@/api/signalAlertsApi";
import type { SignalAlert } from "@/types/signalAlerts";

const SEV_TONE: Record<string, string> = {
  high: "bg-neg/15 text-neg-strong dark:text-neg",
  warn: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  good: "bg-pos/15 text-pos-strong dark:text-pos",
  info: "bg-muted/20 text-muted",
};

/** Classify whether an alert represents positive / good-news momentum or upgrade. */
function isGoodNewsAlert(a: SignalAlert): boolean {
  const t = `${a.title ?? ""} ${a.detail ?? ""}`;
  // Positive score jump (e.g. "TALBROAUTO nms +5.2", "crossed above 70")
  if (/\s\+\d/.test(t) || /\bcrossed above\b/i.test(t)) return true;
  // Positive phase / state / classification transitions (e.g. "→ Recognition", "→ Momentum", "→ CORE HOLD", "→ Strong Bullish")
  if (
    /→\s*(Recognition|Momentum|CORE HOLD|Strong Bullish|Bullish|BUY|ADD)\b/i.test(t)
  ) {
    return true;
  }
  if (/Dormant\s*→\s*Accumulation\b/i.test(t)) return true;
  return false;
}

function alertBadge(a: SignalAlert): { label: string; tone: string } {
  if (a.severity === "high") {
    return { label: "high", tone: SEV_TONE.high };
  }
  if (isGoodNewsAlert(a)) {
    return { label: "good", tone: SEV_TONE.good };
  }
  if (a.severity === "warn") {
    return { label: "warn", tone: SEV_TONE.warn };
  }
  return { label: a.severity || "info", tone: SEV_TONE.info };
}

function AlertRow({
  a,
  onMark,
}: {
  a: SignalAlert;
  onMark: (id: number) => void;
}) {
  const unread = !a.read_at;
  const badge = alertBadge(a);
  return (
    <li
      className={clsx(
        "flex flex-col gap-0.5 px-3 py-2.5 border-b border-line/80 last:border-0 transition-colors hover:bg-hover",
        unread && "bg-brand/[0.06]"
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-sm font-medium truncate">{a.symbol}</span>
            <span
              className={clsx(
                "inline-flex rounded-full px-1.5 py-0.5 text-[10px] font-semibold",
                badge.tone
              )}
            >
              {badge.label}
            </span>
            <span className="text-[10px] text-muted">{a.alert_type.replace(/_/g, " ")}</span>
          </div>
          <p className="text-[12px] leading-snug text-fg/90 mt-0.5">{a.title}</p>
          {a.created_at ? (
            <p className="text-[10px] text-muted mt-0.5">
              {new Date(a.created_at).toLocaleString()}
            </p>
          ) : null}
        </div>
        {unread ? (
          <button
            type="button"
            className="btn-ghost text-[10px] shrink-0 px-2 py-0.5 max-sm:min-h-[36px] max-sm:text-[12px]"
            onClick={() => onMark(a.id)}
            title="Mark read"
          >
            Read
          </button>
        ) : null}
      </div>
    </li>
  );
}

export function AlertsBell({ className }: { className?: string }) {
  const [open, setOpen] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const [panelStyle, setPanelStyle] = useState<CSSProperties | null>(null);
  const qc = useQueryClient();

  const updatePosition = useCallback(() => {
    const btn = buttonRef.current;
    if (!btn) return;
    const rect = btn.getBoundingClientRect();
    // Ignore hidden duplicate instances (e.g. mobile/desktop responsive swap)
    if (rect.width === 0 && rect.height === 0) {
      setOpen(false);
      return;
    }
    const top = rect.bottom + 8;
    if (window.innerWidth < 640) {
      setPanelStyle({ top, left: 12, right: 12 });
    } else {
      const width = Math.min(360, window.innerWidth - 24);
      const left = Math.max(12, Math.min(rect.right - width, window.innerWidth - width - 12));
      setPanelStyle({ top, left, width });
    }
  }, []);

  useLayoutEffect(() => {
    if (!open) {
      setPanelStyle(null);
      return;
    }
    updatePosition();
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, { passive: true });
    return () => {
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition);
    };
  }, [open, updatePosition]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open]);

  const countQ = useQuery({
    queryKey: ["signal-alerts", "unread-count"],
    queryFn: () => signalAlertsApi.unreadCount(),
    refetchInterval: 60_000,
    staleTime: 30_000,
  });

  const listQ = useQuery({
    queryKey: ["signal-alerts", "list"],
    queryFn: () => signalAlertsApi.list(false, 30),
    enabled: open,
    staleTime: 15_000,
  });

  const markMut = useMutation({
    mutationFn: (ids: number[]) => signalAlertsApi.markRead(ids),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["signal-alerts"] });
    },
  });

  const markAllMut = useMutation({
    mutationFn: () => signalAlertsApi.markAllRead(),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["signal-alerts"] });
    },
  });

  const scanMut = useMutation({
    mutationFn: () => signalAlertsApi.scan(24, false),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["signal-alerts"] });
    },
  });

  const unread = countQ.data?.count ?? 0;
  const items = listQ.data?.items ?? [];

  return (
    <div className={clsx("relative", className)}>
      <button
        ref={buttonRef}
        type="button"
        className="btn-ghost p-2 relative inline-flex items-center justify-center min-h-[44px] min-w-[44px] sm:min-h-0 sm:min-w-0"
        title="Signal alerts"
        aria-label="Signal alerts"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <Bell size={16} />
        {unread > 0 ? (
          <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-neg text-white text-[10px] font-semibold flex items-center justify-center tabular-nums">
            {unread > 99 ? "99+" : unread}
          </span>
        ) : null}
      </button>

      {open && panelStyle && typeof document !== "undefined"
        ? createPortal(
            <>
              <button
                type="button"
                className="fixed inset-0 z-[149] cursor-default bg-transparent"
                aria-label="Close alerts"
                onClick={() => setOpen(false)}
              />
              <div
                ref={panelRef}
                style={panelStyle}
                className="fixed z-[150] glass-menu dropdown-open overflow-hidden"
              >
                <div className="flex items-center justify-between gap-2 px-3 py-2.5 border-b border-line bg-fg/[0.02] dark:bg-white/[0.02]">
                  <div>
                    <div className="text-sm font-semibold">Signal alerts</div>
                    <div className="text-[11px] text-muted">
                      {unread} unread · score &amp; state flips
                    </div>
                  </div>
                  <div className="flex items-center gap-1">
                    {unread > 0 ? (
                      <button
                        type="button"
                        className="btn-ghost text-[11px] px-2 py-1 max-sm:min-h-[36px] max-sm:text-[12px]"
                        disabled={markAllMut.isPending}
                        onClick={() => markAllMut.mutate()}
                      >
                        {markAllMut.isPending ? "Clearing…" : "Mark all"}
                      </button>
                    ) : null}
                    <button
                      type="button"
                      className="btn-ghost text-[11px] px-2 py-1 max-sm:min-h-[36px] max-sm:text-[12px]"
                      disabled={scanMut.isPending}
                      onClick={() => scanMut.mutate()}
                      title="Scan sources for new alerts"
                    >
                      {scanMut.isPending ? "Scanning…" : "Scan now"}
                    </button>
                  </div>
                </div>
                <ul className="max-h-[60dvh] sm:max-h-[360px] overflow-y-auto">
                  {listQ.isLoading ? (
                    <li className="px-3 py-4 text-[11px] text-muted">Loading…</li>
                  ) : items.length === 0 ? (
                    <li className="px-3 py-4 text-[11px] text-muted">No alerts yet.</li>
                  ) : (
                    items.map((a) => (
                      <AlertRow
                        key={a.id}
                        a={a}
                        onMark={(id) => markMut.mutate([id])}
                      />
                    ))
                  )}
                </ul>
              </div>
            </>,
            document.body
          )
        : null}
    </div>
  );
}
