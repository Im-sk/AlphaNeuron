/**
 * Home "Updates" — unified interactive decision hub with Apple Liquid Glass
 * gliding tabs for Alerts, Daily Momentum Movers, and Post-Results Score Shifts.
 * Any stock across all 3 tabs opens the 4-tab StockDeepDiveModal in 1 click.
 */

import { useMemo, useState } from "react";
import { Activity, Bell, Sparkles } from "lucide-react";
import { DailyDeltaPanel, useDailyDelta } from "@/components/DailyDeltaPanel";
import { PortfolioAlertsPanel, usePortfolioAlerts } from "@/components/PortfolioAlertsPanel";
import { WhatsChangedPanel, useWhatsChanged } from "@/components/WhatsChangedPanel";
import { SegmentedControl, type SegmentedOption } from "@/components/SegmentedControl";
import { StockDeepDiveModal, type DeepDiveTab } from "@/components/StockDeepDiveModal";
import { sinceLabel } from "@/lib/format";

type UpdatesTab = "alerts" | "movers" | "results";

const STORAGE_KEY = "home-updates-tab";
const MOVERS_MIN_ABS = 5;

function initialTab(): UpdatesTab {
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    if (v === "alerts" || v === "movers" || v === "results") return v;
  } catch {
    /* ignore */
  }
  return "alerts";
}

export function HomeUpdatesCard({ accounts }: { accounts: string }) {
  const [tab, setTab] = useState<UpdatesTab>(initialTab);
  const [deepDive, setDeepDive] = useState<{
    symbol: string;
    tab?: DeepDiveTab;
  } | null>(null);

  const alertsQ = usePortfolioAlerts(accounts);
  const moversQ = useDailyDelta("all", MOVERS_MIN_ABS);
  const resultsQ = useWhatsChanged();

  const alertCount = alertsQ.data?.count ?? alertsQ.data?.alerts?.length;
  const moversCount = moversQ.data?.items?.length;
  const resultsCount = resultsQ.data?.items?.length;
  const moversLabel = sinceLabel(
    moversQ.data?.items?.[0]?.prev_date,
    moversQ.data?.items?.[0]?.date
  );

  const options: SegmentedOption<UpdatesTab>[] = useMemo(
    () => [
      {
        value: "alerts",
        label: alertCount != null ? `Alerts · ${alertCount}` : "Alerts",
        icon: <Bell />,
      },
      {
        value: "movers",
        label: moversCount != null ? `${moversLabel} · ${moversCount}` : moversLabel,
        icon: <Activity />,
      },
      {
        value: "results",
        label: resultsCount != null ? `After results · ${resultsCount}` : "After results",
        icon: <Sparkles />,
      },
    ],
    [alertCount, moversCount, moversLabel, resultsCount]
  );

  function select(id: UpdatesTab) {
    setTab(id);
    try {
      localStorage.setItem(STORAGE_KEY, id);
    } catch {
      /* ignore */
    }
  }

  return (
    <section className="card p-4 sm:p-5 min-w-0 space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h3 className="text-base font-semibold text-fg tracking-tight">Updates</h3>
          <p className="text-xs text-muted mt-0.5">
            Actionable portfolio alerts, daily momentum swings, and post-earnings score shifts.
          </p>
        </div>

        <SegmentedControl
          value={tab}
          onChange={select}
          options={options}
          size="sm"
          aria-label="Updates"
          className="self-start sm:self-auto"
        />
      </div>

      <div key={tab} className="glass-tab-enter">
        {tab === "alerts" ? (
          <PortfolioAlertsPanel
            accounts={accounts}
            embedded
            onSelectSymbol={(sym) => setDeepDive({ symbol: sym, tab: "overview" })}
          />
        ) : tab === "movers" ? (
          <DailyDeltaPanel
            scope="all"
            minAbs={MOVERS_MIN_ABS}
            embedded
            onSelectSymbol={(sym) => setDeepDive({ symbol: sym, tab: "overview" })}
          />
        ) : (
          <WhatsChangedPanel
            embedded
            onSelectSymbol={(sym) => setDeepDive({ symbol: sym, tab: "financials" })}
          />
        )}
      </div>

      <StockDeepDiveModal
        symbol={deepDive?.symbol ?? ""}
        initialTab={deepDive?.tab ?? "overview"}
        open={deepDive != null}
        onClose={() => setDeepDive(null)}
      />
    </section>
  );
}
