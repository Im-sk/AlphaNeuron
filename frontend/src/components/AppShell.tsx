import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import clsx from "clsx";
import { AppMainNav } from "@/components/AppMainNav";
import { AlphaNeuronLogoMark } from "@/components/AlphaNeuronLogoMark";
import { AlertsBell } from "@/components/AlertsBell";
import { MarketStatusBadge } from "@/components/MarketStatusBadge";
import { ProfileMenu } from "@/components/ProfileMenu";
import { APP_DISPLAY_NAME, getAppWordmarkLockup } from "@/lib/appName";

type ShellSlots = {
  bannerEl: HTMLDivElement | null;
  publishToolbar: (owner: symbol, node: ReactNode) => void;
  clearToolbar: (owner: symbol) => void;
};

const SHELL_CTX_KEY = Symbol.for("alphaneuron.AppShellSlotsContext");
const g = globalThis as Record<symbol, ReturnType<typeof createContext<ShellSlots | null>> | undefined>;
const AppShellSlotsContext =
  g[SHELL_CTX_KEY] ?? (g[SHELL_CTX_KEY] = createContext<ShellSlots | null>(null));

type Props = {
  currentPath: string;
  onNavigate: (path: string) => void;
  onSignOut: () => void;
  toolbar?: ReactNode;
  banner?: ReactNode;
  children: ReactNode;
};

const wordmark = getAppWordmarkLockup(APP_DISPLAY_NAME);

export function AppShell({
  currentPath,
  onNavigate,
  onSignOut,
  toolbar,
  banner,
  children,
}: Props) {
  const parentSlots = useContext(AppShellSlotsContext);
  const [bannerEl, setBannerEl] = useState<HTMLDivElement | null>(null);
  const [scrolled, setScrolled] = useState(false);

  // Ref-backed toolbar store lets nested pages publish Workspace/Sync controls
  // directly into ProfileMenu without re-rendering the root shell or causing loops.
  // Owner symbols prevent an unmounting page's cleanup from wiping a newly mounted page's toolbar.
  const pageToolbarRef = useRef<ReactNode>(null);
  const toolbarOwnerRef = useRef<symbol | null>(null);
  const listenersRef = useRef(new Set<() => void>());
  const myOwnerRef = useRef<symbol>(Symbol("AppShellPage"));

  const publishToolbar = useMemo(
    () => (owner: symbol, node: ReactNode) => {
      toolbarOwnerRef.current = owner;
      pageToolbarRef.current = node;
      listenersRef.current.forEach((fn) => fn());
    },
    []
  );

  const clearToolbar = useMemo(
    () => (owner: symbol) => {
      if (toolbarOwnerRef.current !== owner) return;
      toolbarOwnerRef.current = null;
      pageToolbarRef.current = null;
      listenersRef.current.forEach((fn) => fn());
    },
    []
  );

  const subscribeToolbar = useMemo(
    () => (cb: () => void) => {
      listenersRef.current.add(cb);
      return () => {
        listenersRef.current.delete(cb);
      };
    },
    []
  );

  const publishedToolbar = useSyncExternalStore(
    subscribeToolbar,
    () => pageToolbarRef.current
  );

  const slots = useMemo(
    () => ({ bannerEl, publishToolbar, clearToolbar }),
    [bannerEl, publishToolbar, clearToolbar]
  );

  useEffect(() => {
    if (parentSlots) return;
    const onScroll = () => setScrolled(window.scrollY > 12);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [parentSlots]);

  // Nested page AppShell publishes its toolbar into the persistent root ProfileMenu.
  useLayoutEffect(() => {
    if (!parentSlots) return;
    const owner = myOwnerRef.current;
    parentSlots.publishToolbar(owner, toolbar ?? null);
  }, [parentSlots, toolbar]);

  useLayoutEffect(() => {
    if (!parentSlots) return;
    const owner = myOwnerRef.current;
    return () => {
      parentSlots.clearToolbar(owner);
    };
  }, [parentSlots]);

  /* When nested inside the persistent App-level AppShell, portal this page's
     banner into the live shell slot without unmounting the nav bar,
     so the Liquid Glass pill glides seamlessly between Summary / Portfolio / Analyze. */
  if (parentSlots) {
    return (
      <>
        {banner && parentSlots.bannerEl
          ? createPortal(<div>{banner}</div>, parentSlots.bannerEl)
          : null}
        {children}
      </>
    );
  }

  const activeToolbar = toolbar ?? publishedToolbar;

  const dash = currentPath === "/" || currentPath === "";
  const portfolioPage = currentPath.startsWith("/portfolio");
  const analyze = currentPath.startsWith("/analyze");

  const shellBrandHint =
    dash || portfolioPage || analyze ? (
      <span
        className={clsx(
          "hidden sm:inline text-[10px] uppercase tracking-[0.14em] font-semibold",
          portfolioPage ? "text-brand/90" : analyze ? "text-pos/90" : "text-muted"
        )}
      >
        {portfolioPage ? "Holdings" : analyze ? "Insights" : "Overview"}
      </span>
    ) : null;

  return (
    <AppShellSlotsContext.Provider value={slots}>
      <div className="min-h-full flex flex-col">
        <header
          className={clsx(
            "theme-morph-fast bg-transparent border-0 shadow-none pointer-events-none max-sm:contents sm:sticky sm:top-0 sm:z-20 print:hidden",
            scrolled && "header-scrolled"
          )}
        >
          <div
            className={clsx(
              "relative",
              "max-sm:sticky max-sm:top-0 max-sm:z-20",
              "max-sm:pointer-events-none",
              "print:hidden"
            )}
          >
            {/* Apple Scroll Edge Effect: soft neutral veil behind floating header pills when scrolled */}
            <div
              aria-hidden
              className={clsx(
                "pointer-events-none absolute inset-x-0 top-0 h-16 z-0 bg-gradient-to-b from-bg/85 via-bg/40 to-transparent transition-opacity duration-200",
                scrolled ? "opacity-100" : "opacity-0"
              )}
            />
            <div className="relative z-10 max-w-[1800px] mx-auto px-4 sm:px-6 pt-2.5 pb-1.5">
              <div className="grid grid-cols-1 lg:grid-cols-[1fr_auto_1fr] items-center gap-2 sm:gap-3">
                {/* Left floating capsule: Brand pill + mobile utility capsule */}
                <div className="flex items-center justify-between gap-2.5 min-w-0 lg:justify-self-start">
                  <button
                    type="button"
                    onClick={() => onNavigate("/")}
                    className={clsx(
                      "pointer-events-auto glass-island rounded-full pl-2 pr-4 py-1.5 flex items-center gap-2.5 text-left shrink-0 min-w-0 transition-[transform,background-color,box-shadow] duration-150 hover:scale-[1.01] active:scale-[0.99]",
                      scrolled && "glass-island--scrolled"
                    )}
                    title="Summary"
                  >
                    <div className="w-7 h-7 rounded-full bg-white/55 dark:bg-white/[0.10] border border-fg/10 dark:border-white/15 shadow-[inset_0_1px_0_rgba(255,255,255,0.75)] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.18)] text-fg flex items-center justify-center p-0.5 shrink-0">
                      <AlphaNeuronLogoMark size={18} />
                    </div>
                    <div className="min-w-0">
                      <div className="text-[14.5px] leading-tight">
                        <span className="font-bold tracking-tight text-fg">
                          {wordmark.bold}
                        </span>
                        {wordmark.light ? (
                          <span className="font-light tracking-tight text-fg/80">
                            {wordmark.light}
                          </span>
                        ) : null}
                      </div>
                      <div className="text-[10px] text-muted flex items-center gap-1.5 leading-tight">
                        <span className="hidden sm:inline">Your stocks. Your way.</span>
                        {shellBrandHint}
                      </div>
                    </div>
                  </button>

                  <div
                    className={clsx(
                      "pointer-events-auto glass-island rounded-full px-1.5 py-1 flex items-center gap-1 lg:hidden shrink-0 transition-[background-color,box-shadow] duration-150",
                      scrolled && "glass-island--scrolled"
                    )}
                  >
                    <AlertsBell />
                    <ProfileMenu onSignOut={onSignOut} toolbar={activeToolbar} />
                  </div>
                </div>

                {/* Center floating capsule: Primary navigation SegmentedControl */}
                <div className="pointer-events-auto flex w-full justify-center min-w-0 order-3 lg:order-none">
                  <AppMainNav currentPath={currentPath} onNavigate={onNavigate} />
                </div>

                {/* Right floating capsule: Market status + Alerts + Profile Control Center */}
                <div className="hidden lg:flex items-center justify-end min-w-0">
                  <div
                    className={clsx(
                      "pointer-events-auto glass-island rounded-full pl-2.5 pr-1.5 py-1 inline-flex items-center gap-1.5 transition-[background-color,box-shadow] duration-150",
                      scrolled && "glass-island--scrolled"
                    )}
                  >
                    <MarketStatusBadge />
                    <span
                      aria-hidden
                      className="h-4 w-px bg-fg/15 dark:bg-white/15 shrink-0"
                    />
                    <AlertsBell />
                    <ProfileMenu onSignOut={onSignOut} toolbar={activeToolbar} />
                  </div>
                </div>
              </div>
            </div>
          </div>
        </header>

        {/* Mobile market status pill (non-sticky so header stays a single clean row) */}
        <div className="w-full max-w-[1800px] mx-auto px-4 sm:px-6 pt-1.5 lg:hidden flex justify-center print:hidden">
          <div className="glass-island rounded-full px-1.5 py-0.5 inline-flex items-center">
            <MarketStatusBadge />
          </div>
        </div>

        {/* Non-sticky banners (scroll smoothly with page content) */}
        {banner ? <div className="print:hidden">{banner}</div> : null}
        <div ref={setBannerEl} className="empty:hidden print:hidden" />

        {children}
      </div>
    </AppShellSlotsContext.Provider>
  );
}
