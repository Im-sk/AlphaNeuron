import clsx from "clsx";
import type { ReactNode } from "react";
import { SpotlightCard } from "@/components/SpotlightCard";
import {
  dayMovementBorderClass,
  dayMovementTileSurfaceClass,
  type DayMovement,
} from "@/lib/dayMovement";

interface Props {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  subClass?: string;
  icon?: ReactNode;
  accent?: "brand" | "pos" | "neg" | "neutral";
  /**
   * Left day-movement strip (green / red / gray). If omitted, derived from
   * `accent` only for pos → up and neg → down (brand/neutral → no strip).
   */
  dayMovement?: DayMovement | undefined;
  /** When set, the card is keyboard-clickable (e.g. open a detail modal). */
  onClick?: () => void;
  /** Native tooltip when interactive. */
  title?: string;
  /**
   * Render against a Tickertape-style dark hero band.
   * Switches to a translucent glass surface with high-contrast light text in both themes.
   */
  onDark?: boolean;
}

export function KpiCard({
  label,
  value,
  sub,
  subClass,
  icon,
  accent = "neutral",
  dayMovement: dayMovementProp,
  onClick,
  title,
  onDark = false,
}: Props) {
  const dayMovementFromAccent: DayMovement | undefined =
    accent === "pos" ? "up" : accent === "neg" ? "down" : undefined;
  const dayMovement = dayMovementProp ?? dayMovementFromAccent;

  const surfaceTone = onDark ? "dark" : "light";
  const moveBorder = dayMovementBorderClass(dayMovement, surfaceTone);
  const moveSurface = dayMovementTileSurfaceClass(
    dayMovement,
    surfaceTone,
    Boolean(onClick)
  );

  return (
    <SpotlightCard className="w-full h-full min-w-0">
      <div
        role={onClick ? "button" : undefined}
        tabIndex={onClick ? 0 : undefined}
        title={title}
        onClick={onClick}
        onKeyDown={
          onClick
            ? (e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onClick();
                }
              }
            : undefined
        }
        className={clsx(
          "relative z-[1] p-4 h-full overflow-hidden rounded-xl transition-all duration-150",
          onDark && "backdrop-blur-md",
          moveSurface,
          moveBorder,
          onClick &&
            "cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
        )}
      >
        <div className="flex items-center justify-between gap-2">
          <div className={clsx("kpi-label", onDark && "!text-slate-200")}>
            {label}
          </div>
          {icon ? (
            <div className={onDark ? "text-slate-200" : "text-muted"}>
              {icon}
            </div>
          ) : null}
        </div>
        <div className={clsx("mt-2 kpi-value", onDark ? "text-white" : "text-fg")}>
          {value}
        </div>
        {sub !== undefined ? (
          <div
            className={clsx(
              "mt-1 text-sm",
              subClass ?? (onDark ? "text-slate-200/90" : "text-muted")
            )}
          >
            {sub}
          </div>
        ) : null}
      </div>
    </SpotlightCard>
  );
}
