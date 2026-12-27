import type { TooltipProps } from "recharts";
import { glassPopoverTheme, isDarkTheme } from "@/lib/glassPopoverTheme";
import { GlassPopoverMiniTile } from "@/components/GlassPopover";
import { fmtInr, fmtPct } from "@/lib/format";

type Row = {
  date: string;
  current_value?: number;
  invested?: number;
  portfolio_index?: number | null;
  nifty_index?: number | null;
  portfolio_return_pct?: number | null;
  nifty_return_pct?: number | null;
};

export function ChartGlassTooltip({
  active,
  payload,
  label,
  isReturnMode,
}: TooltipProps<number, string> & { isReturnMode: boolean }) {
  if (!active || !payload?.length) return null;

  const dark = isDarkTheme();
  const T = glassPopoverTheme(dark);
  const row = payload[0]?.payload as Row | undefined;
  if (!row) return null;

  return (
    <div
      className="glass-popover dropdown-open overflow-hidden pointer-events-none"
      style={{ borderRadius: 16, minWidth: 220 }}
    >
      <div className="px-3.5 pt-3 pb-2" style={{ borderBottom: `1px solid ${T.divider}` }}>
        <div
          className="text-[10px] font-semibold uppercase tracking-[0.12em]"
          style={{ color: T.label }}
        >
          {String(label ?? row.date)}
        </div>
      </div>
      <div className="p-3 grid grid-cols-1 gap-2">
        {isReturnMode ? (
          <>
            <GlassPopoverMiniTile
              label="Portfolio index"
              value={
                row.portfolio_index != null
                  ? `${row.portfolio_index.toFixed(2)} (${fmtPct(row.portfolio_return_pct ?? row.portfolio_index - 100)})`
                  : "—"
              }
              theme={T}
            />
            <GlassPopoverMiniTile
              label="NIFTY 50 index"
              value={
                row.nifty_index != null
                  ? `${row.nifty_index.toFixed(2)} (${fmtPct(row.nifty_return_pct ?? row.nifty_index - 100)})`
                  : "—"
              }
              theme={T}
            />
          </>
        ) : (
          <>
            <GlassPopoverMiniTile
              label="Current value"
              value={fmtInr(row.current_value)}
              theme={T}
            />
            <GlassPopoverMiniTile
              label="Invested"
              value={fmtInr(row.invested)}
              theme={T}
            />
          </>
        )}
      </div>
    </div>
  );
}
