import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { AppShell } from "@/components/AppShell";
import { SegmentedControl, type SegmentedOption } from "@/components/SegmentedControl";
import { KiteSessionBanner } from "@/components/KiteSessionBanner";
import { StrategyScanner } from "@/components/StrategyScanner";
import IpoStrategyScanner from "@/components/IpoStrategyScanner";
import IpoUturnScanner from "@/components/IpoUturnScanner";
import NearLowScanner from "@/components/NearLowScanner";
import { MultibaggerDashboard } from "@/components/MultibaggerDashboard";
import { PositionExitPlanner } from "@/components/PositionExitPlanner";
import { api } from "@/api/client";
import { requestOpenKiteDialogThenNavigate } from "@/lib/kiteEvents";
import { KpiBasketPanel } from "@/components/KpiBasketPanel";
import { KpiBasketTiles } from "@/components/KpiBasketTiles";
import { PortfolioOptimizerPanel as PortfolioIntelligencePanel } from "@/components/PortfolioOptimizerPanel";
import { StockResearchTab } from "@/components/StockResearchTab";
import TrendTemplateScanner from "@/components/TrendTemplateScanner";
import TurnaroundScanner from "@/components/TurnaroundScanner";
import EarningsThesisTracker from "@/components/EarningsThesisTracker";
import { SectorRotationPanel } from "@/components/SectorRotationPanel";
import { SignalTrackPanel } from "@/components/SignalTrackPanel";
import { AnalystViewPanel } from "@/components/AnalystViewPanel";

type AnalyzeSection =
  | "baskets"
  | "sector-rotation"
  | "multibagger"
  | "research"
  | "breakout"
  | "trend-template"
  | "recovery"
  | "turnaround"
  | "ipo"
  | "ipo-uturn"
  | "intelligence"
  | "exit-planner"
  | "earnings-thesis"
  | "track-record"
  | "analyst-view";

type CategoryId = "market" | "scanners" | "ipo" | "portfolio";

interface AnalyzeTab {
  id: AnalyzeSection;
  label: string;
}

interface AnalyzeCategory {
  id: CategoryId;
  label: string;
  tabs: readonly AnalyzeTab[];
}

const CATEGORIES: readonly AnalyzeCategory[] = [
  {
    id: "market",
    label: "Market & Research",
    tabs: [
      { id: "baskets", label: "KPI Baskets" },
      { id: "sector-rotation", label: "Sector Rotation" },
      { id: "multibagger", label: "Multibagger" },
      { id: "research", label: "Stock Research" },
    ],
  },
  {
    id: "scanners",
    label: "Scanners",
    tabs: [
      { id: "breakout", label: "Breakout" },
      { id: "trend-template", label: "Trend" },
      { id: "recovery", label: "Recovery Rally" },
      { id: "turnaround", label: "Turnaround" },
    ],
  },
  {
    id: "ipo",
    label: "IPO",
    tabs: [
      { id: "ipo", label: "IPO Trading" },
      { id: "ipo-uturn", label: "IPO U-Turn" },
    ],
  },
  {
    id: "portfolio",
    label: "Portfolio & Strategy",
    tabs: [
      { id: "intelligence", label: "Intelligence Engine" },
      { id: "exit-planner", label: "Exit Planner" },
      { id: "earnings-thesis", label: "Earnings Thesis" },
      { id: "analyst-view", label: "Analyst View" },
      { id: "track-record", label: "Track Record" },
    ],
  },
];

const VALID_SECTIONS = new Set<AnalyzeSection>(
  CATEGORIES.flatMap((c) => c.tabs.map((t) => t.id))
);

function isAnalyzeSection(value: string | null): value is AnalyzeSection {
  return value !== null && VALID_SECTIONS.has(value as AnalyzeSection);
}

function categoryForSection(section: AnalyzeSection): AnalyzeCategory {
  return (
    CATEGORIES.find((c) => c.tabs.some((t) => t.id === section)) ?? CATEGORIES[0]!
  );
}

function readInitialSection(): AnalyzeSection {
  if (typeof window === "undefined") return "baskets";
  try {
    const param = new URLSearchParams(window.location.search).get("tab");
    if (isAnalyzeSection(param)) return param;
  } catch {
    // ignore malformed URL
  }
  return "baskets";
}

function readInitialSymbol(): string | null {
  if (typeof window === "undefined") return null;
  try {
    const sym = new URLSearchParams(window.location.search).get("symbol");
    return sym && sym.trim() ? sym.trim().toUpperCase() : null;
  } catch {
    return null;
  }
}

interface Props {
  onSignOut: () => void;
  navigate: (path: string) => void;
  currentPath: string;
}

export function AnalyzePage({ onSignOut, navigate, currentPath }: Props) {
  const accountsQ = useQuery({
    queryKey: ["accounts"],
    queryFn: api.listAccounts,
  });
  const accounts = accountsQ.data ?? [];
  const hasAccounts = accounts.length > 0;

  const [section, setSection] = useState<AnalyzeSection>(() => readInitialSection());
  const [plannerSymbol, setPlannerSymbol] = useState<string | null>(() =>
    readInitialSection() === "exit-planner" ? readInitialSymbol() : null
  );
  const [researchSymbol, setResearchSymbol] = useState<string | null>(() =>
    readInitialSection() === "research" ? readInitialSymbol() : null
  );
  const lastTabByCategory = useRef<Partial<Record<CategoryId, AnalyzeSection>>>({});

  const activeCategory = useMemo(() => categoryForSection(section), [section]);

  // Remember the active tab for its category and sync ?tab= (and ?symbol= on exit-planner / research) in the URL
  useEffect(() => {
    lastTabByCategory.current[activeCategory.id] = section;
    try {
      const url = new URL(window.location.href);
      let changed = false;
      if (url.searchParams.get("tab") !== section) {
        url.searchParams.set("tab", section);
        changed = true;
      }
      const activeSym =
        section === "exit-planner"
          ? plannerSymbol
          : section === "research"
            ? researchSymbol
            : null;
      if (activeSym) {
        if (url.searchParams.get("symbol") !== activeSym) {
          url.searchParams.set("symbol", activeSym);
          changed = true;
        }
      } else if (url.searchParams.has("symbol")) {
        url.searchParams.delete("symbol");
        changed = true;
      }
      if (changed) {
        window.history.replaceState(
          {},
          document.title,
          url.pathname + url.search + url.hash
        );
      }
    } catch {
      // ignore history errors in restricted contexts
    }
  }, [section, activeCategory.id, plannerSymbol, researchSymbol]);

  const handlePlanTrade = (sym: string) => {
    const clean = sym.trim().toUpperCase();
    if (!clean) return;
    setPlannerSymbol(clean);
    setSection("exit-planner");
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const handleSelectCategory = (cat: AnalyzeCategory) => {
    if (cat.id === activeCategory.id) return;
    const remembered = lastTabByCategory.current[cat.id];
    const target =
      remembered && cat.tabs.some((t) => t.id === remembered)
        ? remembered
        : cat.tabs[0]!.id;
    setSection(target);
  };

  return (
    <AppShell
      currentPath={currentPath}
      onNavigate={navigate}
      onSignOut={onSignOut}
      banner={
        hasAccounts ? (
          <KiteSessionBanner
            accounts={accounts}
            onOpenKite={() => requestOpenKiteDialogThenNavigate(navigate, "/portfolio")}
          />
        ) : null
      }
    >
      <main className="w-full min-w-0 max-w-[1800px] mx-auto px-4 sm:px-6 pt-5 pb-8 flex-1 overflow-x-clip">
        {/* Page heading */}
        <div className="max-w-4xl">
          <h1 className="text-2xl font-semibold tracking-tight text-fg">
            Analyze
          </h1>
          <p className="mt-1 text-sm text-muted leading-relaxed">
            KPI baskets, technical scanners, IPO setups, and portfolio strategy tools.
          </p>
        </div>

        {/* Two-row workflow navigation */}
        <nav
          aria-label="Analyze sections"
          className="mt-5 card p-2 sm:p-2.5"
        >
          {/* Row 1: Primary Categories with Apple iOS 26 Expanding Liquid Glass Droplet */}
          <SegmentedControl
            value={activeCategory.id}
            onChange={(catId) => {
              const found = CATEGORIES.find((c) => c.id === catId);
              if (found) handleSelectCategory(found);
            }}
            options={CATEGORIES.map(
              (c): SegmentedOption<CategoryId> => ({ value: c.id, label: c.label })
            )}
            size="sm"
            aria-label="Analyze categories"
          />

          {/* Row 2: Sub-tabs of active category with Apple iOS 26 Expanding Liquid Glass Droplet */}
          <div className="pt-2.5 mt-2.5 border-t border-line">
            <SegmentedControl<AnalyzeSection>
              key={activeCategory.id}
              value={section}
              onChange={setSection}
              options={activeCategory.tabs.map(
                ({ id, label }): SegmentedOption<AnalyzeSection> => ({
                  value: id,
                  label,
                })
              )}
              size="sm"
              aria-label={`${activeCategory.label} sections`}
            />
          </div>
        </nav>

      <div className="mt-5 min-w-0 w-full">
        <div key={section} className="glass-tab-enter min-w-0 w-full">
          {section === "baskets" && (
            <div className="space-y-5">
              <KpiBasketTiles />
              <KpiBasketPanel alwaysOpen />
            </div>
          )}
          {section === "breakout" && <StrategyScanner alwaysOpen onPlanTrade={handlePlanTrade} />}
          {section === "ipo" && <IpoStrategyScanner alwaysOpen />}
          {section === "ipo-uturn" && <IpoUturnScanner alwaysOpen />}
          {section === "recovery" && <NearLowScanner alwaysOpen onPlanTrade={handlePlanTrade} />}
          {section === "multibagger" && <MultibaggerDashboard alwaysOpen />}
          {section === "exit-planner" && (
            <PositionExitPlanner alwaysOpen initialSymbol={plannerSymbol} />
          )}
          {section === "intelligence" && <PortfolioIntelligencePanel alwaysOpen />}
          {section === "trend-template" && (
            <TrendTemplateScanner alwaysOpen onPlanTrade={handlePlanTrade} />
          )}
          {section === "turnaround" && (
            <TurnaroundScanner alwaysOpen onPlanTrade={handlePlanTrade} />
          )}
          {section === "earnings-thesis" && <EarningsThesisTracker selection="all" />}
          {section === "sector-rotation" && <SectorRotationPanel />}
          {section === "analyst-view" && <AnalystViewPanel />}
          {section === "track-record" && <SignalTrackPanel />}
          {section === "research" && (
            <StockResearchTab
              initialSymbol={researchSymbol}
              onSymbolChange={setResearchSymbol}
            />
          )}
        </div>
        </div>
      </main>
    </AppShell>
  );
}
