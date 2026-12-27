/**
 * InfoButton — a small ⓘ that shows a GlassPopover on hover/tap.
 *
 * Usage:
 *   <InfoButton width={320}>
 *     <InfoSection title="NMS — Narrative Momentum Score">
 *       Measures how far along the recognition cycle a stock is...
 *     </InfoSection>
 *     <InfoBands bands={[{ color: "green", range: "60–75", label: "Recognition zone — best time" }]} />
 *   </InfoButton>
 */

import type { ReactNode } from "react";
import { GlassPopover } from "@/components/GlassPopover";

// ── Sub-components for structured popover content ─────────────────────────────

export function InfoSection({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <div className="space-y-1">
      <div className="text-[11px] font-semibold text-fg uppercase tracking-wide">{title}</div>
      <div className="text-[11px] text-fg/85 leading-relaxed">{children}</div>
    </div>
  );
}

export function InfoDivider() {
  return <div className="h-px bg-line my-2" />;
}

export interface Band {
  color: "green" | "amber" | "orange" | "red" | "muted" | "blue" | "brand";
  range: string;
  label: string;
}

const bandDot: Record<Band["color"], string> = {
  green:  "bg-emerald-500",
  amber:  "bg-amber-400",
  orange: "bg-orange-400",
  red:    "bg-red-500",
  muted:  "bg-muted/50",
  blue:   "bg-blue-400",
  brand:  "bg-brand",
};
const bandText: Record<Band["color"], string> = {
  green:  "text-emerald-600 dark:text-emerald-300",
  amber:  "text-amber-600 dark:text-amber-300",
  orange: "text-orange-600 dark:text-orange-300",
  red:    "text-red-600 dark:text-red-300",
  muted:  "text-muted",
  blue:   "text-blue-600 dark:text-blue-300",
  brand:  "text-brand",
};

export function InfoBands({ bands, title = "Score guide" }: { bands: Band[]; title?: string }) {
  return (
    <div className="space-y-1.5">
      <div className="text-[11px] font-semibold text-fg uppercase tracking-wide">{title}</div>
      {bands.map((b) => (
        <div key={b.range} className="grid grid-cols-[auto_minmax(4.5rem,auto)_1fr] items-start gap-x-2">
          <span className={`mt-[4px] h-2 w-2 rounded-full shrink-0 ${bandDot[b.color]}`} />
          <span className={`text-[11px] font-medium whitespace-nowrap tabular-nums ${bandText[b.color]}`}>{b.range}</span>
          <span className="text-[11px] text-fg/85 leading-snug">{b.label}</span>
        </div>
      ))}
    </div>
  );
}

export function InfoRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex gap-2 text-[11px]">
      <span className="text-muted shrink-0 w-28">{label}</span>
      <span className="text-fg/80">{value}</span>
    </div>
  );
}

// ── InfoButton ────────────────────────────────────────────────────────────────

interface InfoButtonProps {
  children: ReactNode;
  width?: number;
  /** Extra classes on the ⓘ button itself */
  className?: string;
}

export function InfoButton({ children, width = 300, className = "" }: InfoButtonProps) {
  return (
    <GlassPopover
      width={width}
      showCaret
      touchToggle
      anchorClassName="!w-auto !min-w-0 inline-flex"
      content={
        <div className="p-3 space-y-2.5">
          {children}
        </div>
      }
    >
      <button
        type="button"
        aria-label="More information"
        className={`relative inline-flex items-center justify-center w-4 h-4 rounded-full [@media(hover:none)]:before:absolute [@media(hover:none)]:before:-inset-3 [@media(hover:none)]:before:content-[''] [@media(hover:none)]:before:rounded-full text-[10px] font-bold text-muted/70 hover:text-brand hover:bg-brand/10 transition-colors leading-none select-none ${className}`}
        style={{ fontFamily: "serif" }}
      >
        i
      </button>
    </GlassPopover>
  );
}
