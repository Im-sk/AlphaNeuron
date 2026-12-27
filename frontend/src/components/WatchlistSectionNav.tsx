import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import clsx from "clsx";
import { ChevronDown } from "lucide-react";
import { SegmentedControl, type SegmentedOption } from "@/components/SegmentedControl";

/** Top-level Portfolio page sections (Trendlyne-style; excludes My Metrics, Forecaster, F&O). */
export type WatchlistSection =
  | "report"
  | "portfolio"
  | "watchlist"
  | "shareholding"
  | "technicals"
  | "fundamentals";

type FlatSection = "portfolio" | "watchlist" | "shareholding";
type DropdownSection = Exclude<WatchlistSection, FlatSection>;

const FLAT_SECTIONS = new Set<WatchlistSection>(["portfolio", "watchlist", "shareholding"]);

function isFlatSection(s: WatchlistSection): s is FlatSection {
  return FLAT_SECTIONS.has(s);
}

export const DEFAULT_SUB: Record<WatchlistSection, string> = {
  report: "summary",
  portfolio: "",
  watchlist: "",
  shareholding: "",
  technicals: "technicals",
  fundamentals: "valuation",
};

export type SectionSubItem = { id: string; label: string };

export const SECTION_DROPDOWNS: Record<DropdownSection, SectionSubItem[]> = {
  report: [
    { id: "summary", label: "Summary" },
    { id: "realized-pnl", label: "Realized P&L" },
    { id: "tax-report", label: "Tax Report" },
    { id: "diversification", label: "Diversification" },
  ],
  technicals: [
    { id: "price-charts", label: "Price Charts" },
    { id: "technicals", label: "Technicals" },
  ],
  fundamentals: [
    { id: "valuation", label: "Valuation and Ratios" },
    { id: "portfolio-agg", label: "Portfolio Fundamentals" },
  ],
};

function entrySubFor(section: DropdownSection): string {
  const items = SECTION_DROPDOWNS[section];
  return items.find((x) => x.id === DEFAULT_SUB[section])?.id ?? items[0]?.id ?? "";
}

export function labelForSub(section: WatchlistSection, subId: string): string {
  if (isFlatSection(section)) return "";
  const list = SECTION_DROPDOWNS[section];
  return list?.find((x) => x.id === subId)?.label ?? subId;
}

const SECTION_LABEL: Record<DropdownSection, string> = {
  report: "Report",
  technicals: "Technicals",
  fundamentals: "Fundamentals",
};

const FLAT_LABELS: Record<FlatSection, string> = {
  portfolio: "Holdings",
  watchlist: "Watchlist",
  shareholding: "Shareholding",
};

const ORDERED_SECTIONS: readonly WatchlistSection[] = [
  "portfolio",
  "watchlist",
  "shareholding",
  "report",
  "technicals",
  "fundamentals",
];

type Props = {
  section: WatchlistSection;
  subId: string;
  onSelect: (section: WatchlistSection, subId: string) => void;
};

export function WatchlistSectionNav({ section, subId, onSelect }: Props) {
  const [openMenu, setOpenMenu] = useState<{
    id: DropdownSection;
    top: number;
    left: number;
  } | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLUListElement>(null);

  useEffect(() => {
    if (!openMenu) return;
    function onDoc(e: MouseEvent) {
      const target = e.target as Node;
      if (wrapRef.current?.contains(target)) return;
      if (menuRef.current?.contains(target)) return;
      setOpenMenu(null);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpenMenu(null);
    }
    const dismiss = () => setOpenMenu(null);
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", dismiss, { passive: true });
    window.addEventListener("resize", dismiss, { passive: true });
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", dismiss);
      window.removeEventListener("resize", dismiss);
    };
  }, [openMenu]);

  const options: SegmentedOption<WatchlistSection>[] = useMemo(
    () =>
      ORDERED_SECTIONS.map((id) => {
        if (isFlatSection(id)) {
          return { value: id, label: FLAT_LABELS[id] };
        }
        const isOpen = openMenu?.id === id;
        return {
          value: id,
          label: SECTION_LABEL[id],
          ariaHasPopup: "menu",
          ariaExpanded: isOpen,
          trailing: (
            <ChevronDown
              size={13}
              className={clsx(
                "transition-transform duration-150 opacity-75",
                isOpen && "rotate-180 opacity-100"
              )}
              aria-hidden
            />
          ),
        };
      }),
    [openMenu?.id]
  );

  return (
    <div
      ref={wrapRef}
      className="flex w-full min-w-0 items-center"
      role="navigation"
      aria-label="Portfolio data views"
    >
      <SegmentedControl<WatchlistSection>
        value={section}
        options={options}
        size="sm"
        aria-label="Portfolio data views"
        onChange={(next) => {
          if (isFlatSection(next)) {
            setOpenMenu(null);
            onSelect(next, "");
          } else if (next !== section) {
            onSelect(next, entrySubFor(next));
          }
        }}
        onTabClick={(clicked, rect) => {
          if (isFlatSection(clicked)) {
            setOpenMenu(null);
            return;
          }
          setOpenMenu((cur) => {
            if (cur?.id === clicked) return null;
            const left = Math.max(12, Math.min(rect.left, window.innerWidth - 236));
            return { id: clicked, top: rect.bottom + 8, left };
          });
        }}
      />

      {openMenu && typeof document !== "undefined"
        ? createPortal(
            <ul
              ref={menuRef}
              role="menu"
              style={{ top: openMenu.top, left: openMenu.left }}
              className="fixed z-[150] min-w-[220px] py-1.5 glass-menu dropdown-open"
            >
              {SECTION_DROPDOWNS[openMenu.id].map((item) => (
                <li key={item.id} role="none" className="px-1">
                  <button
                    type="button"
                    role="menuitem"
                    className={clsx(
                      "w-full text-left px-3 py-2 text-sm rounded-lg transition-colors",
                      section === openMenu.id && subId === item.id
                        ? "font-semibold text-brand bg-brand/[0.12] shadow-[inset_0_1px_0_rgb(var(--brand-rgb)/0.16)]"
                        : "text-fg/90 hover:text-fg hover:bg-hover"
                    )}
                    onClick={() => {
                      onSelect(openMenu.id, item.id);
                      setOpenMenu(null);
                    }}
                  >
                    {item.label}
                  </button>
                </li>
              ))}
            </ul>,
            document.body
          )
        : null}
    </div>
  );
}
