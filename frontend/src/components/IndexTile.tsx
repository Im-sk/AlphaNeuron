import clsx from "clsx";
import { ArrowDown, ArrowUp } from "lucide-react";
import type { IndexTile as IndexTileT } from "@/types/api";
import { fmtNum, fmtPct, signClass } from "@/lib/format";
import {
  dayMovementFromDelta,
  dayMovementTileSurfaceClass,
} from "@/lib/dayMovement";
import { useMarketStatus } from "@/hooks/useMarketStatus";
import { SpotlightCard } from "@/components/SpotlightCard";
import {
  GlassPopover,
  GlassPopoverMiniTile,
} from "@/components/GlassPopover";
import { glassPopoverTheme } from "@/lib/glassPopoverTheme";

interface Props {
  tile: IndexTileT;
  onClick?: (tile: IndexTileT) => void;
  /** Render against a dark hero band (Tickertape-style). */
  onDark?: boolean;
}

export function IndexTile({ tile, onClick, onDark = false }: Props) {
  const up = (tile.day_change ?? 0) > 0;
  const down = (tile.day_change ?? 0) < 0;
  const dayMovement = dayMovementFromDelta(tile.day_change);
  const moveSurface = dayMovementTileSurfaceClass(
    dayMovement,
    onDark ? "dark" : "light",
    Boolean(onClick)
  );
  const market = useMarketStatus();
  const isLive = market.status === "open";
  const isPreOpen = market.status === "pre-open";

  const Wrapper: React.ElementType = onClick ? "button" : "div";

  const marketLabel = isLive
    ? "Market is open — live quotes"
    : isPreOpen
      ? "Pre-open session"
      : "Market closed · last session close";

  const popoverBody = (() => {
    const T = glassPopoverTheme();
    return (
      <div>
        <div className="px-4 pt-4 pb-3" style={{ borderBottom: `1px solid ${T.divider}` }}>
          <div
            className="text-[10px] font-semibold uppercase tracking-[0.14em]"
            style={{ color: T.label }}
          >
            {tile.display_name}
          </div>
          <div
            className="mt-1 text-xl font-bold tabular-nums"
            style={{ color: T.heading }}
          >
            {fmtNum(tile.last_price, 2)}
          </div>
          <p className="mt-2 text-xs" style={{ color: T.body }}>
            {tile.symbol} · {marketLabel}
          </p>
        </div>
        <div className="p-3 grid grid-cols-[minmax(0,1.45fr)_minmax(0,0.85fr)] gap-2">
          <GlassPopoverMiniTile
            label="Day change"
            value={
              tile.day_change != null
                ? `${tile.day_change.toFixed(2)} (${fmtPct(tile.day_change_pct)})`
                : "—"
            }
            theme={T}
          />
          <GlassPopoverMiniTile
            label="Status"
            value={isLive ? "Live" : isPreOpen ? "Pre-open" : "EOD"}
            theme={T}
          />
        </div>
        {onClick ? (
          <p className="px-4 pb-3 text-[11px]" style={{ color: T.muted }}>
            Click tile for full history chart.
          </p>
        ) : null}
      </div>
    );
  })();

  return (
    <SpotlightCard className="w-full min-w-0 h-full rounded-[14px]">
      <GlassPopover content={popoverBody} width={320} touchToggle={false} anchorClassName="h-full">
      <Wrapper
        {...(onClick ? ({ type: "button" as const } as const) : {})}
        onClick={onClick ? () => onClick(tile) : undefined}
        className={clsx(
          "relative z-[1] h-full p-3.5 flex flex-col justify-between gap-1.5 min-w-0 text-left w-full rounded-[14px] transition-all duration-150",
          onClick &&
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/60",
          moveSurface
        )}
      >
      <div className="flex items-center justify-between gap-2">
        <span
          className={clsx(
            "text-[11px] uppercase tracking-[0.14em] font-semibold truncate",
            onDark ? "text-slate-200" : "text-fg/90"
          )}
        >
          {tile.display_name}
        </span>
        <div className="flex items-center shrink-0">
          <StatusPill isLive={isLive} isPreOpen={isPreOpen} onDark={onDark} />
        </div>
      </div>
      <div
        className={clsx(
          "text-xl font-semibold tracking-tight tabular-nums",
          onDark ? "text-white" : "text-fg"
        )}
      >
        {fmtNum(tile.last_price, 2)}
      </div>
      <div
        className={clsx(
          "text-xs font-medium flex items-center gap-1 tabular-nums",
          onDark
            ? clsx(
                up && "text-emerald-300",
                down && "text-rose-300",
                !up && !down && "text-slate-200"
              )
            : signClass(tile.day_change)
        )}
      >
        {up ? <ArrowUp size={14} /> : down ? <ArrowDown size={14} /> : null}
        <span>
          {tile.day_change !== null ? tile.day_change.toFixed(2) : "—"} (
          {fmtPct(tile.day_change_pct)})
        </span>
      </div>
    </Wrapper>
      </GlassPopover>
    </SpotlightCard>
  );
}

function StatusPill({
  isLive,
  isPreOpen,
  onDark = false,
}: {
  isLive: boolean;
  isPreOpen: boolean;
  onDark?: boolean;
}) {
  const label = isLive ? "Live" : isPreOpen ? "Pre" : "EOD";
  const dot = isLive ? "bg-pos" : isPreOpen ? "bg-warn" : "bg-muted/70";
  const text = onDark
    ? isLive
      ? "text-emerald-300"
      : isPreOpen
      ? "text-amber-300"
      : "text-slate-300"
    : isLive
    ? "text-pos"
    : isPreOpen
    ? "text-warn"
    : "text-muted";

  return (
    <span className="inline-flex items-center gap-1 text-[10px] uppercase tracking-wider font-medium">
      <span className="relative flex h-1.5 w-1.5">
        {isLive ? (
          <span
            className={clsx(
              "absolute inline-flex h-full w-full rounded-full opacity-75 animate-ping",
              dot
            )}
          />
        ) : null}
        <span
          className={clsx("relative inline-flex rounded-full h-1.5 w-1.5", dot)}
        />
      </span>
      <span className={text}>{label}</span>
    </span>
  );
}
