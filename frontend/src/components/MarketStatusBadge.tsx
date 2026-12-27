import clsx from "clsx";
import { useMarketStatus } from "@/hooks/useMarketStatus";

interface Props {
  compact?: boolean;
}

export function MarketStatusBadge({ compact }: Props) {
  const info = useMarketStatus();
  const isOpen = info.status === "open";
  const isPreOpen = info.status === "pre-open";

  const dotColor = isOpen
    ? "bg-pos"
    : isPreOpen
    ? "bg-warn"
    : "bg-muted";

  return (
    <div
      className="glass-pill inline-flex items-center gap-2 px-2.5 py-1 text-xs active:transform-none"
      title={`${info.label} · ${info.contextLabel} · ${info.weekdayIST} ${info.nowIST} IST`}
    >
      <span className="relative flex h-2 w-2">
        {isOpen ? (
          <span
            className={clsx(
              "absolute inline-flex h-full w-full rounded-full opacity-75 animate-ping",
              dotColor
            )}
          />
        ) : null}
        <span className={clsx("relative inline-flex rounded-full h-2 w-2", dotColor)} />
      </span>
      <span className="font-medium text-fg/90">{info.label}</span>
      {!compact ? (
        <span className="text-muted hidden sm:inline">· {info.contextLabel}</span>
      ) : null}
    </div>
  );
}
