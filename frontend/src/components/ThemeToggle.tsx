import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { createPortal } from "react-dom";
import { Check, Monitor, Moon, Sun } from "lucide-react";
import clsx from "clsx";
import { useTheme, type ThemePreference } from "@/theme/ThemeProvider";

const OPTIONS: { id: ThemePreference; label: string; icon: typeof Sun }[] = [
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
  { id: "system", label: "System", icon: Monitor },
];

export function ThemeToggle() {
  const { theme, preference, setPreference, toggle } = useTheme();
  const [open, setOpen] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const pressTimer = useRef<number | null>(null);
  const pressStart = useRef<{ x: number; y: number } | null>(null);
  const longPressed = useRef(false);
  const [sysFlash, setSysFlash] = useState(false);
  const [menuStyle, setMenuStyle] = useState<CSSProperties | null>(null);
  const [flashStyle, setFlashStyle] = useState<CSSProperties | null>(null);

  function clearPress() {
    if (pressTimer.current != null) {
      window.clearTimeout(pressTimer.current);
      pressTimer.current = null;
    }
    pressStart.current = null;
  }

  const updatePositions = useCallback(() => {
    const btn = buttonRef.current;
    if (!btn) return;
    const rect = btn.getBoundingClientRect();
    const top = rect.bottom + 8;
    const menuWidth = 160;
    const left = Math.max(12, Math.min(rect.right - menuWidth, window.innerWidth - menuWidth - 12));
    setMenuStyle({ top, left });
    setFlashStyle({ top, right: Math.max(12, window.innerWidth - rect.right) });
  }, []);

  useLayoutEffect(() => {
    if (!open && !sysFlash) {
      setMenuStyle(null);
      setFlashStyle(null);
      return;
    }
    updatePositions();
    window.addEventListener("resize", updatePositions);
    window.addEventListener("scroll", updatePositions, { passive: true });
    return () => {
      window.removeEventListener("resize", updatePositions);
      window.removeEventListener("scroll", updatePositions);
    };
  }, [open, sysFlash, updatePositions]);

  useEffect(() => {
    if (!sysFlash) return;
    const t = window.setTimeout(() => setSysFlash(false), 1600);
    return () => window.clearTimeout(t);
  }, [sysFlash]);

  useEffect(() => () => clearPress(), []);

  useEffect(() => {
    if (!open) return;
    function onDoc(e: MouseEvent) {
      const target = e.target as Node;
      if (buttonRef.current?.contains(target)) return;
      if (menuRef.current?.contains(target)) return;
      setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const Icon = theme === "dark" ? Moon : Sun;

  return (
    <div className="relative">
      <button
        ref={buttonRef}
        type="button"
        onPointerDown={(e) => {
          if (e.pointerType === "mouse" && e.button !== 0) return;
          longPressed.current = false;
          clearPress();
          pressStart.current = { x: e.clientX, y: e.clientY };
          pressTimer.current = window.setTimeout(() => {
            pressTimer.current = null;
            longPressed.current = true;
            setPreference("system");
            setOpen(false);
            setSysFlash(true);
          }, 500);
        }}
        onPointerMove={(e) => {
          const s0 = pressStart.current;
          if (s0 && Math.hypot(e.clientX - s0.x, e.clientY - s0.y) > 10) clearPress();
        }}
        onPointerUp={clearPress}
        onPointerCancel={clearPress}
        onPointerLeave={clearPress}
        onClick={(e) => {
          if (longPressed.current) {
            // Swallow the click that follows a long-press.
            longPressed.current = false;
            return;
          }
          // Plain click toggles light/dark; shift-click opens the menu
          // for picking "System". Most users will just click.
          if (e.shiftKey) {
            setOpen((v) => !v);
          } else {
            toggle();
          }
        }}
        onContextMenu={(e) => {
          e.preventDefault();
          // On touch, the long-press already selected System; don't also open the menu.
          if (longPressed.current) return;
          setOpen((v) => !v);
        }}
        className={clsx(
          "btn-ghost p-2 inline-flex items-center justify-center min-h-[44px] min-w-[44px] sm:min-h-0 sm:min-w-0 select-none [-webkit-touch-callout:none]",
          (sysFlash || preference === "system") && "ring-1 ring-brand/60"
        )}
        aria-expanded={open}
        aria-label={`Switch theme (current: ${theme}${preference === "system" ? ", following system" : ""}). Tap to toggle light or dark; long-press or right-click for options and System mode.`}
        title={`Theme: ${preference === "system" ? "System" : theme === "dark" ? "Dark" : "Light"} (long-press or right-click for System/options)`}
      >
        <Icon size={16} />
      </button>

      {sysFlash && flashStyle && typeof document !== "undefined"
        ? createPortal(
            <div
              role="status"
              style={flashStyle}
              className="fixed z-[150] whitespace-nowrap glass-popover rounded-full px-2.5 py-1 text-[11px] font-medium text-fg dropdown-open"
            >
              Theme: System
            </div>,
            document.body
          )
        : null}

      {open && menuStyle && typeof document !== "undefined"
        ? createPortal(
            <div
              ref={menuRef}
              style={menuStyle}
              className="fixed w-40 p-1.5 z-[150] glass-menu dropdown-open"
            >
              {OPTIONS.map((opt) => {
                const OptIcon = opt.icon;
                const selected = preference === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => {
                      setPreference(opt.id);
                      setOpen(false);
                    }}
                    className={clsx(
                      "w-full text-left px-2.5 py-1.5 rounded-lg text-sm flex items-center gap-2 transition-colors",
                      selected
                        ? "bg-brand/[0.12] text-brand font-semibold shadow-[inset_0_1px_0_rgb(var(--brand-rgb)/0.16)]"
                        : "text-fg/90 hover:bg-hover"
                    )}
                  >
                    <OptIcon size={14} />
                    <span className="flex-1">{opt.label}</span>
                    {selected ? <Check size={14} /> : null}
                  </button>
                );
              })}
            </div>,
            document.body
          )
        : null}
    </div>
  );
}
