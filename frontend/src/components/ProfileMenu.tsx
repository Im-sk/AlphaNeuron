/**
 * ProfileMenu — macOS Control Center-style top-right account & appearance menu.
 *
 * Consolidates page Workspace/Sync actions (Account, Kite, Snapshot, Refresh,
 * Screener data), Light/Dark/Auto theme toggle, the live system-wide Liquid
 * Glass blur & opacity slider, and Sign out under one crisp profile trigger.
 */

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import clsx from "clsx";
import {
  Droplets,
  LogOut,
  Monitor,
  Moon,
  Sun,
  User,
} from "lucide-react";
import {
  DEFAULT_GLASS_INTENSITY,
  useTheme,
  type ThemePreference,
} from "@/theme/ThemeProvider";

const GLASS_PRESETS: readonly { label: string; value: number }[] = [
  { label: "Clear", value: 15 },
  { label: "Liquid", value: DEFAULT_GLASS_INTENSITY },
  { label: "Frosted", value: 75 },
];

const THEME_OPTIONS: readonly {
  id: ThemePreference;
  label: string;
  Icon: typeof Sun;
}[] = [
  { id: "light", label: "Light", Icon: Sun },
  { id: "dark", label: "Dark", Icon: Moon },
  { id: "system", label: "Auto", Icon: Monitor },
];

interface ProfileMenuProps {
  onSignOut: () => void;
  toolbar?: ReactNode;
  className?: string;
}

export function ProfileMenu({
  onSignOut,
  toolbar,
  className,
}: ProfileMenuProps) {
  const {
    preference,
    setPreference,
    glassIntensity,
    setGlassIntensity,
  } = useTheme();
  const [open, setOpen] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const [panelStyle, setPanelStyle] = useState<CSSProperties | null>(null);

  const updatePosition = useCallback(() => {
    const btn = buttonRef.current;
    if (!btn) return;
    const rect = btn.getBoundingClientRect();
    // Ignore hidden responsive duplicate (mobile vs desktop header capsule)
    if (rect.width === 0 && rect.height === 0) {
      setOpen(false);
      return;
    }
    const top = rect.bottom + 10;
    if (window.innerWidth < 640) {
      setPanelStyle({ top, left: 12, right: 12 });
    } else {
      const width = Math.min(340, window.innerWidth - 24);
      const left = Math.max(
        12,
        Math.min(rect.right - width, window.innerWidth - width - 12)
      );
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
    const onDocDown = (e: MouseEvent) => {
      const t = e.target as HTMLElement | null;
      if (!t) return;
      if (buttonRef.current?.contains(t)) return;
      if (panelRef.current?.contains(t)) return;
      // Close if the user clicks a modal-launching action (e.g. "Add account…") inside AccountSwitcher
      if (t.closest("[data-close-profile-menu='true']")) {
        setTimeout(() => setOpen(false), 0);
        return;
      }
      // Keep ProfileMenu open while interacting with nested AccountSwitcher portal
      if (t.closest("[data-account-switcher-menu='true']")) return;
      setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      // Let nested AccountSwitcher close first on Escape
      if (document.querySelector("[data-account-switcher-menu='true']")) return;
      setOpen(false);
    };
    document.addEventListener("mousedown", onDocDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const blurPx = Math.round(4 + (glassIntensity / 100) * 22);

  return (
    <div className={clsx("relative", className)}>
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label="Profile, workspace controls & glass settings"
        title="Profile & controls"
        className={clsx(
          "inline-flex items-center justify-center rounded-full w-8 h-8 border transition-all",
          "min-h-[40px] min-w-[40px] sm:min-h-0 sm:min-w-0",
          open
            ? "bg-brand text-on-brand border-brand shadow-sm"
            : "bg-fg/[0.06] dark:bg-white/[0.10] text-fg border-fg/10 dark:border-white/15 hover:bg-fg/[0.11] dark:hover:bg-white/[0.16]"
        )}
      >
        <User size={15} aria-hidden />
      </button>

      {open && panelStyle && typeof document !== "undefined"
        ? createPortal(
            <div
              ref={panelRef}
              role="menu"
              style={panelStyle}
              className="fixed z-[150] glass-menu dropdown-open overflow-hidden rounded-3xl"
            >
              <div className="max-h-[calc(100dvh-80px)] overflow-y-auto">
              {/* Header */}
              <div className="flex items-center justify-between gap-3 px-4 py-3 border-b border-line">
                <div className="flex items-center gap-2.5 min-w-0">
                  <div className="w-8 h-8 rounded-full bg-brand/15 text-brand border border-brand/25 flex items-center justify-center shrink-0">
                    <User size={15} aria-hidden />
                  </div>
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-fg leading-tight truncate">
                      Control Center
                    </div>
                    <div className="text-[11px] text-muted leading-tight truncate">
                      Workspace · Appearance · Glass
                    </div>
                  </div>
                </div>
                <span className="text-[10px] font-semibold tabular-nums rounded-full px-2 py-0.5 bg-fg/[0.06] dark:bg-white/[0.10] text-muted">
                  {glassIntensity}% glass
                </span>
              </div>

              <div className="p-3.5 space-y-3.5">
                {/* Workspace & Sync controls (Account, Kite, Snapshot, Refresh, Screener) */}
                {toolbar ? (
                  <div className="space-y-2">
                    <div className="text-[10px] font-semibold uppercase tracking-wider text-muted px-0.5">
                      Workspace &amp; Sync
                    </div>
                    <div
                      className="rounded-2xl border border-line bg-fg/[0.03] dark:bg-white/[0.04] p-2 flex flex-wrap items-center gap-1.5"
                      onClick={(e) => {
                        const btn = (e.target as HTMLElement | null)?.closest("button");
                        // Keep menu open only when toggling nested AccountSwitcher menu
                        if (btn && btn.getAttribute("aria-haspopup") !== "menu") {
                          setOpen(false);
                        }
                      }}
                    >
                      {toolbar}
                    </div>
                  </div>
                ) : null}

                {/* Appearance Theme Segmented Control */}
                <div className="space-y-2">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-muted px-0.5">
                    Appearance
                  </div>
                  <div
                    role="radiogroup"
                    aria-label="Theme preference"
                    className="grid grid-cols-3 gap-1 p-1 rounded-full border border-line bg-fg/[0.04] dark:bg-white/[0.05]"
                  >
                    {THEME_OPTIONS.map(({ id, label, Icon }) => {
                      const active = preference === id;
                      return (
                        <button
                          key={id}
                          type="button"
                          role="radio"
                          aria-checked={active}
                          onClick={() => setPreference(id)}
                          className={clsx(
                            "inline-flex items-center justify-center gap-1.5 rounded-full py-1.5 text-xs transition-all",
                            active
                              ? "bg-brand text-on-brand font-semibold shadow-sm"
                              : "text-muted hover:text-fg font-medium"
                          )}
                        >
                          <Icon size={13} aria-hidden />
                          <span>{label}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* macOS Control Center Liquid Glass Slider */}
                <div className="space-y-2.5 rounded-2xl border border-line bg-fg/[0.03] dark:bg-white/[0.04] p-3">
                  <div className="flex items-center justify-between gap-2">
                    <label
                      htmlFor="system-glass-slider"
                      className="inline-flex items-center gap-1.5 text-xs font-semibold text-fg"
                    >
                      <Droplets size={13} className="text-brand" aria-hidden />
                      <span>Liquid Glass</span>
                    </label>
                    <span className="text-[11px] font-medium tabular-nums text-muted">
                      {blurPx}px blur · {glassIntensity}%
                    </span>
                  </div>

                  {/* Pill-style slider inspired by macOS Tahoe Control Center */}
                  <div className="relative flex items-center">
                    <input
                      id="system-glass-slider"
                      type="range"
                      min={0}
                      max={100}
                      step={1}
                      value={glassIntensity}
                      onChange={(e) => setGlassIntensity(Number(e.target.value))}
                      aria-label="System Liquid Glass blur intensity"
                      className="glass-range-slider w-full"
                      style={{
                        ["--slider-pct" as string]: `${glassIntensity}%`,
                      }}
                    />
                  </div>

                  <div className="flex items-center justify-between gap-1.5">
                    {GLASS_PRESETS.map((preset) => {
                      const active = Math.abs(glassIntensity - preset.value) <= 3;
                      return (
                        <button
                          key={preset.label}
                          type="button"
                          onClick={() => setGlassIntensity(preset.value)}
                          className={clsx(
                            "flex-1 rounded-full py-1 text-[11px] transition-colors border",
                            active
                              ? "bg-brand/15 text-brand border-brand/35 font-semibold"
                              : "border-line text-muted hover:text-fg hover:bg-hover font-medium"
                          )}
                        >
                          {preset.label}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>

              {/* Footer Sign out */}
              <div className="px-3 py-2 border-t border-line">
                <button
                  type="button"
                  onClick={() => {
                    setOpen(false);
                    onSignOut();
                  }}
                  className="w-full flex items-center justify-between gap-2 rounded-xl px-3 py-2 text-xs font-medium text-neg-strong dark:text-neg hover:bg-neg/10 transition-colors"
                >
                  <span className="inline-flex items-center gap-2">
                    <LogOut size={14} aria-hidden />
                    <span>Sign out</span>
                  </span>
                </button>
              </div>
              </div>
            </div>,
            document.body
          )
        : null}
    </div>
  );
}
