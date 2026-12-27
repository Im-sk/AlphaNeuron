import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { clearToken, getToken } from "@/lib/authToken";
import { useAppPath } from "@/lib/useAppNavigate";
import { api } from "@/api/client";
import { LoginPage } from "./pages/LoginPage";
import { MaintenancePage } from "./pages/MaintenancePage";
import { AppShell } from "@/components/AppShell";
import { useServerStatus } from "@/lib/serverStatus";

import { KITE_SYNC_COMPLETE_EVENT } from "@/lib/kiteEvents";

const Home = lazy(() =>
  import("./pages/Home").then((m) => ({ default: m.Home }))
);
const WatchlistPage = lazy(() =>
  import("./pages/WatchlistPage").then((m) => ({ default: m.WatchlistPage }))
);
const AnalyzePage = lazy(() =>
  import("./pages/AnalyzePage").then((m) => ({ default: m.AnalyzePage }))
);

function BootScreen() {
  return (
    <div className="min-h-screen flex items-center justify-center text-muted text-sm bg-bg">
      Loading…
    </div>
  );
}

export default function App() {
  const { status: serverStatus } = useServerStatus();

  return serverStatus !== "ok" ? <MaintenancePage /> : <AuthGate />;
}

function AuthGate() {
  const qc = useQueryClient();
  const [ok, setOk] = useState<boolean | null>(() =>
    getToken() ? null : false
  );

  const revalidate = useCallback(() => {
    const t = getToken();
    if (!t) {
      setOk(false);
      return;
    }
    setOk(null);
    api
      .me()
      .then(() => setOk(true))
      .catch(() => {
        qc.clear();
        clearToken();
        setOk(false);
      });
  }, [qc]);

  useEffect(() => {
    revalidate();
  }, [revalidate]);

  useEffect(() => {
    const h = () => {
      qc.clear();
      clearToken();
      setOk(false);
    };
    window.addEventListener("pa:auth:logout", h);
    return () => window.removeEventListener("pa:auth:logout", h);
  }, [qc]);

  if (ok === null) return <BootScreen />;
  if (ok === false) {
    return (
      <LoginPage
        onSuccess={() => {
          qc.clear();
          setOk(true);
        }}
      />
    );
  }
  return (
    <Suspense fallback={<BootScreen />}>
      <AuthedApp
        onSignOut={() => {
          qc.clear();
          clearToken();
          setOk(false);
        }}
      />
    </Suspense>
  );
}

function AuthedApp({ onSignOut }: { onSignOut: () => void }) {
  const { path, navigate } = useAppPath();
  const qc = useQueryClient();
  const kiteOAuthReturnHandled = useRef(false);

  /** After Kite OAuth, Zerodha redirects here with ?kite=ok&account=id — sync immediately so
   *  holdings + broker LTP match Kite without a manual “Sync” click (tokens expire ~daily). */
  useEffect(() => {
    if (kiteOAuthReturnHandled.current) return;
    const p = new URLSearchParams(window.location.search);
    if (p.get("kite") !== "ok") return;
    const raw = p.get("account");
    const accountId = raw ? parseInt(raw, 10) : NaN;
    if (Number.isNaN(accountId)) return;

    kiteOAuthReturnHandled.current = true;

    void api
      .kiteSync(accountId)
      .then(() => {
        void qc.invalidateQueries({ queryKey: ["accounts"] });
        void qc.invalidateQueries({ queryKey: ["summary"] });
        void qc.invalidateQueries({ queryKey: ["performance"] });
        void qc.invalidateQueries({ queryKey: ["kiteStatus"] });
        window.dispatchEvent(
          new CustomEvent(KITE_SYNC_COMPLETE_EVENT, {
            detail: { ok: true as const },
          })
        );
      })
      .catch((err: unknown) => {
        const msg =
          err instanceof Error
            ? err.message
            : "Could not sync holdings after Kite login.";
        window.dispatchEvent(
          new CustomEvent(KITE_SYNC_COMPLETE_EVENT, {
            detail: { ok: false as const, message: msg },
          })
        );
      })
      .finally(() => {
        const url = new URL(window.location.href);
        url.searchParams.delete("kite");
        url.searchParams.delete("account");
        const clean =
          url.pathname +
          (url.searchParams.toString() ? `?${url.searchParams}` : "") +
          url.hash;
        window.history.replaceState({}, document.title, clean);
      });
  }, [qc]);

  useEffect(() => {
    if (path.startsWith("/watchlist")) {
      navigate("/portfolio" + path.slice("/watchlist".length));
    }
  }, [path, navigate]);

  const portfolioPath =
    path.startsWith("/watchlist") || path.startsWith("/portfolio")
      ? path.startsWith("/watchlist")
        ? "/portfolio" + path.slice("/watchlist".length)
        : path
      : path;

  const activeTab: "summary" | "portfolio" | "analyze" =
    path.startsWith("/portfolio") || path.startsWith("/watchlist")
      ? "portfolio"
      : path.startsWith("/analyze")
        ? "analyze"
        : "summary";

  const TAB_ORDER: Record<"summary" | "portfolio" | "analyze", number> = {
    summary: 0,
    portfolio: 1,
    analyze: 2,
  };
  const prevTabRef = useRef(activeTab);
  const pageDirRef = useRef<"right" | "left" | "none">("none");
  if (prevTabRef.current !== activeTab) {
    pageDirRef.current =
      TAB_ORDER[activeTab] > TAB_ORDER[prevTabRef.current] ? "right" : "left";
    prevTabRef.current = activeTab;
  }
  const pageTransitionCls =
    pageDirRef.current === "right"
      ? "glass-page-enter-right"
      : pageDirRef.current === "left"
        ? "glass-page-enter-left"
        : "glass-tab-enter";

  return (
    <AppShell
      currentPath={portfolioPath}
      onNavigate={navigate}
      onSignOut={onSignOut}
    >
      <Suspense fallback={<BootScreen />}>
        <div
          key={activeTab}
          className={`${pageTransitionCls} flex-1 flex flex-col min-w-0`}
        >
          {activeTab === "portfolio" ? (
            <WatchlistPage
              onSignOut={onSignOut}
              navigate={navigate}
              currentPath={portfolioPath}
            />
          ) : activeTab === "analyze" ? (
            <AnalyzePage
              onSignOut={onSignOut}
              navigate={navigate}
              currentPath={path}
            />
          ) : (
            <Home
              onSignOut={onSignOut}
              navigate={navigate}
              currentPath={path}
            />
          )}
        </div>
      </Suspense>
    </AppShell>
  );
}
