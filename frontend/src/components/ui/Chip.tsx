import type { HTMLAttributes, ReactNode } from "react";
import clsx from "clsx";

export type ChipTone = "pos" | "neg" | "warn" | "brand" | "neutral";

export type ChipProps = HTMLAttributes<HTMLSpanElement> & {
  tone?: ChipTone;
  /** Leading icon, e.g. a 12px lucide icon. Rendered aria-hidden. */
  icon?: ReactNode;
};

const TONE_CLASS: Record<ChipTone, string> = {
  pos: "chip-pos",
  neg: "chip-neg",
  warn: "chip-warn",
  brand: "chip-brand",
  neutral: "chip-neutral",
};

/**
 * Small frosted glass status pill. Colours are AA-checked in both themes.
 *
 * @example
 * <Chip tone="pos" icon={<TrendingUp size={12} />}>Add candidate</Chip>
 *
 * @example
 * // With engine states:
 * <Chip tone={stateToneKey(raw)} title={raw}>{displayState(raw)}</Chip>
 */
export function Chip({ tone = "neutral", icon, className, children, ...rest }: ChipProps) {
  return (
    <span className={clsx("chip", TONE_CLASS[tone], className)} {...rest}>
      {icon != null && (
        <span aria-hidden="true" className="inline-flex shrink-0">
          {icon}
        </span>
      )}
      {children}
    </span>
  );
}
