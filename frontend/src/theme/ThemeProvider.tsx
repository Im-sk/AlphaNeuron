import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

export type Theme = "light" | "dark";
export type ThemePreference = Theme | "system";

const STORAGE_KEY = "theme";
const GLASS_STORAGE_KEY = "an_glass_intensity";

/** Default 35% matches macOS Tahoe Control Center clear Liquid Glass (~12px blur). */
export const DEFAULT_GLASS_INTENSITY = 35;

interface ThemeContextValue {
  theme: Theme;
  preference: ThemePreference;
  setPreference: (p: ThemePreference) => void;
  toggle: () => void;
  /** System-wide Liquid Glass intensity: 0 (ultra-clear) → 35 (macOS Liquid) → 100 (deep frosted). */
  glassIntensity: number;
  setGlassIntensity: (value: number) => void;
}

const ThemeContext = createContext<ThemeContextValue | undefined>(undefined);

function systemTheme(): Theme {
  if (typeof window === "undefined") return "dark";
  return window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

function readStoredPreference(): ThemePreference {
  if (typeof window === "undefined") return "system";
  const raw = window.localStorage.getItem(STORAGE_KEY);
  if (raw === "light" || raw === "dark" || raw === "system") return raw;
  return "system";
}

function clampIntensity(n: number): number {
  if (!Number.isFinite(n)) return DEFAULT_GLASS_INTENSITY;
  return Math.max(0, Math.min(100, Math.round(n)));
}

function readStoredGlassIntensity(): number {
  if (typeof window === "undefined") return DEFAULT_GLASS_INTENSITY;
  const raw = window.localStorage.getItem(GLASS_STORAGE_KEY);
  if (raw == null) return DEFAULT_GLASS_INTENSITY;
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? clampIntensity(parsed) : DEFAULT_GLASS_INTENSITY;
}

function applyTheme(theme: Theme) {
  const root = document.documentElement;
  if (theme === "dark") root.classList.add("dark");
  else root.classList.remove("dark");
  root.setAttribute("data-theme", theme);
  // "only light" / "dark" prevents Safari & Chromium Auto Dark Mode from
  // force-inverting our native light or dark palettes.
  const scheme = theme === "light" ? "only light" : "dark";
  root.style.colorScheme = scheme;
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (meta) meta.setAttribute("content", scheme);
}

const GLASS_INLINE_PROPS = [
  "--glass-popover-blur",
  "--glass-island-blur",
  "--glass-island-scrolled-blur",
  "--glass-chrome-blur",
  "--glass-menu-blur",
  "--glass-modal-blur",
  "--glass-pop-filter",
  "--glass-popover-bg",
  "--glass-pop-caret-bg",
  "--glass-island-bg",
  "--glass-island-scrolled-bg",
  "--glass-chrome-bg",
  "--glass-menu-bg",
  "--glass-modal-bg",
] as const;

function clearGlassInlineProps() {
  if (typeof document === "undefined") return;
  const root = document.documentElement.style;
  for (const prop of GLASS_INLINE_PROPS) root.removeProperty(prop);
}

/**
 * Push live system-wide Liquid Glass CSS custom properties to `:root`.
 * Runs synchronously on slider drag (0ms) so every Layer B surface
 * (islands, chrome, popovers, menus, modals) updates together in real time.
 * Yields to `@media (prefers-reduced-transparency: reduce)` solid fallbacks when enabled.
 */
function applyGlassIntensity(intensity: number, theme: Theme, reducedTransparency: boolean) {
  if (typeof document === "undefined") return;
  if (reducedTransparency) {
    clearGlassInlineProps();
    return;
  }
  const root = document.documentElement.style;
  const t = clampIntensity(intensity) / 100;

  // Blur radius in px: 0% -> 4px (crystal), 35% -> 12px (macOS Tahoe), 100% -> 26px (deep frost)
  const popBlur = Math.round(4 + t * 22);
  const islandBlur = Math.round(5 + t * 20);
  const islandScrolledBlur = Math.round(8 + t * 20);
  const menuBlur = Math.round(6 + t * 22);
  const modalBlur = Math.round(8 + t * 20);
  const sat = theme === "dark" ? (1.95 - t * 0.15).toFixed(2) : (2.05 - t * 0.15).toFixed(2);
  const bright = theme === "dark" ? (1.07 - t * 0.03).toFixed(2) : (1.05 - t * 0.03).toFixed(2);

  root.setProperty("--glass-popover-blur", `${popBlur}px`);
  root.setProperty("--glass-island-blur", `${islandBlur}px`);
  root.setProperty("--glass-island-scrolled-blur", `${islandScrolledBlur}px`);
  root.setProperty("--glass-chrome-blur", `${islandBlur}px`);
  root.setProperty("--glass-menu-blur", `${menuBlur}px`);
  root.setProperty("--glass-modal-blur", `${modalBlur}px`);
  root.setProperty("--glass-pop-filter", `blur(${popBlur}px) saturate(${sat}) brightness(${bright})`);

  const f = (v: number) => Math.max(0.08, Math.min(0.96, v)).toFixed(3);

  if (theme === "dark") {
    const popTop = 0.22 + t * 0.64;
    const popBot = 0.16 + t * 0.62;
    const islandTop = 0.24 + t * 0.60;
    const islandBot = 0.18 + t * 0.58;
    const scrolledTop = 0.34 + t * 0.56;
    const scrolledBot = 0.28 + t * 0.56;
    const menuTop = 0.30 + t * 0.58;
    const menuBot = 0.24 + t * 0.58;
    const modalTop = 0.34 + t * 0.56;
    const modalBot = 0.26 + t * 0.56;

    root.setProperty(
      "--glass-popover-bg",
      `linear-gradient(180deg, rgba(36, 36, 42, ${f(popTop)}) 0%, rgba(18, 18, 22, ${f(popBot)}) 100%)`
    );
    root.setProperty("--glass-pop-caret-bg", `rgba(34, 34, 40, ${f(popTop + 0.08)})`);
    root.setProperty(
      "--glass-island-bg",
      `linear-gradient(180deg, rgba(36, 36, 42, ${f(islandTop)}) 0%, rgba(18, 18, 22, ${f(islandBot)}) 100%)`
    );
    root.setProperty(
      "--glass-island-scrolled-bg",
      `linear-gradient(180deg, rgba(30, 30, 36, ${f(scrolledTop)}) 0%, rgba(16, 16, 20, ${f(scrolledBot)}) 100%)`
    );
    root.setProperty(
      "--glass-chrome-bg",
      `linear-gradient(180deg, rgba(36, 36, 42, ${f(islandTop)}) 0%, rgba(18, 18, 22, ${f(islandBot)}) 100%)`
    );
    root.setProperty(
      "--glass-menu-bg",
      `linear-gradient(180deg, rgba(34, 34, 40, ${f(menuTop)}) 0%, rgba(18, 18, 22, ${f(menuBot)}) 100%)`
    );
    root.setProperty(
      "--glass-modal-bg",
      `linear-gradient(180deg, rgba(34, 34, 40, ${f(modalTop)}) 0%, rgba(18, 18, 22, ${f(modalBot)}) 100%)`
    );
  } else {
    const popTop = 0.28 + t * 0.62;
    const popBot = 0.20 + t * 0.62;
    const islandTop = 0.30 + t * 0.60;
    const islandBot = 0.22 + t * 0.60;
    const scrolledTop = 0.44 + t * 0.48;
    const scrolledBot = 0.36 + t * 0.50;
    const menuTop = 0.38 + t * 0.54;
    const menuBot = 0.30 + t * 0.54;
    const modalTop = 0.44 + t * 0.48;
    const modalBot = 0.36 + t * 0.48;

    root.setProperty(
      "--glass-popover-bg",
      `linear-gradient(180deg, rgba(255, 255, 255, ${f(popTop)}) 0%, rgba(248, 249, 252, ${f(popBot)}) 100%)`
    );
    root.setProperty("--glass-pop-caret-bg", `rgba(255, 255, 255, ${f(popTop + 0.10)})`);
    root.setProperty(
      "--glass-island-bg",
      `linear-gradient(180deg, rgba(255, 255, 255, ${f(islandTop)}) 0%, rgba(248, 249, 252, ${f(islandBot)}) 100%)`
    );
    root.setProperty(
      "--glass-island-scrolled-bg",
      `linear-gradient(180deg, rgba(255, 255, 255, ${f(scrolledTop)}) 0%, rgba(250, 250, 252, ${f(scrolledBot)}) 100%)`
    );
    root.setProperty(
      "--glass-chrome-bg",
      `linear-gradient(180deg, rgba(255, 255, 255, ${f(islandTop)}) 0%, rgba(248, 249, 252, ${f(islandBot)}) 100%)`
    );
    root.setProperty(
      "--glass-menu-bg",
      `linear-gradient(180deg, rgba(255, 255, 255, ${f(menuTop)}) 0%, rgba(250, 250, 252, ${f(menuBot)}) 100%)`
    );
    root.setProperty(
      "--glass-modal-bg",
      `linear-gradient(180deg, rgba(255, 255, 255, ${f(modalTop)}) 0%, rgba(250, 250, 252, ${f(modalBot)}) 100%)`
    );
  }
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [preference, setPreferenceState] = useState<ThemePreference>(() =>
    readStoredPreference()
  );
  const [systemPref, setSystemPref] = useState<Theme>(() => systemTheme());
  const [glassIntensity, setGlassIntensityState] = useState<number>(() =>
    readStoredGlassIntensity()
  );
  const [reducedTransparency, setReducedTransparency] = useState<boolean>(() =>
    typeof window !== "undefined"
      ? window.matchMedia("(prefers-reduced-transparency: reduce)").matches
      : false
  );

  // Watch system preference changes
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const handler = (e: MediaQueryListEvent) => {
      setSystemPref(e.matches ? "dark" : "light");
    };
    mq.addEventListener?.("change", handler);

    const rtMq = window.matchMedia("(prefers-reduced-transparency: reduce)");
    const rtHandler = (e: MediaQueryListEvent) => {
      setReducedTransparency(e.matches);
    };
    rtMq.addEventListener?.("change", rtHandler);

    return () => {
      mq.removeEventListener?.("change", handler);
      rtMq.removeEventListener?.("change", rtHandler);
    };
  }, []);

  const theme: Theme = preference === "system" ? systemPref : preference;

  useEffect(() => {
    applyTheme(theme);
    applyGlassIntensity(glassIntensity, theme, reducedTransparency);
  }, [theme, glassIntensity, reducedTransparency]);

  const setPreference = useCallback((p: ThemePreference) => {
    setPreferenceState(p);
    try {
      window.localStorage.setItem(STORAGE_KEY, p);
    } catch {
      /* ignore quota / private mode */
    }
  }, []);

  const toggle = useCallback(() => {
    setPreference(theme === "dark" ? "light" : "dark");
  }, [theme, setPreference]);

  const setGlassIntensity = useCallback((value: number) => {
    const clamped = clampIntensity(value);
    setGlassIntensityState(clamped);
    try {
      window.localStorage.setItem(GLASS_STORAGE_KEY, String(clamped));
    } catch {
      /* ignore quota / private mode */
    }
  }, []);

  const value = useMemo<ThemeContextValue>(
    () => ({
      theme,
      preference,
      setPreference,
      toggle,
      glassIntensity,
      setGlassIntensity,
    }),
    [theme, preference, setPreference, toggle, glassIntensity, setGlassIntensity]
  );

  return (
    <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
  );
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (ctx === undefined) {
    throw new Error("useTheme must be used within a ThemeProvider");
  }
  return ctx;
}

/**
 * Chart / SVG colours derived from the current theme. Recharts and our custom
 * SVGs don't read Tailwind classes, so we hand them concrete colour strings.
 */
export interface ChartColors {
  grid: string;
  axis: string;
  tooltipBg: string;
  tooltipBorder: string;
  tooltipLabel: string;
  brand: string;
  investedStroke: string;
  investedFill: string;
  trackMuted: string;
  surface: string;
}

export function useChartColors(): ChartColors {
  const { theme } = useTheme();
  const isDark = theme === "dark";
  return useMemo<ChartColors>(
    () => ({
      grid: isDark ? "rgba(148,163,184,0.10)" : "rgba(15,23,42,0.08)",
      axis: isDark ? "#8793aa" : "#64748b",
      tooltipBg: isDark ? "rgba(18,22,40,0.80)" : "rgba(248,250,255,0.82)",
      tooltipBorder: isDark ? "rgba(148,163,184,0.18)" : "rgba(15,23,42,0.1)",
      tooltipLabel: isDark ? "#8b97ad" : "#64748b",
      brand: isDark ? "#687eff" : "#4f6bed",
      investedStroke: isDark ? "rgba(203,213,225,0.32)" : "rgba(15,23,42,0.35)",
      investedFill: isDark ? "rgba(148,163,184,0.12)" : "rgba(15,23,42,0.08)",
      trackMuted: isDark ? "rgba(148,163,184,0.13)" : "rgba(15,23,42,0.08)",
      surface: isDark ? "#0a0d16" : "#ffffff",
    }),
    [isDark]
  );
}
