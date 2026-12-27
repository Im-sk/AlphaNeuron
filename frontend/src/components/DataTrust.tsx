import clsx from "clsx";
import type { ReactNode } from "react";

export function confidenceLabel(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "No source";
  if (v >= 0.75) return "High";
  if (v >= 0.5) return "Medium";
  return "Low";
}

export function isDataStale(iso: string | null | undefined, days = 7): boolean {
  if (!iso) return true;
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return true;
  return Date.now() - t > days * 24 * 60 * 60 * 1000;
}

export function ConfidenceBadge({
  confidence,
  updatedAt,
}: {
  confidence: number | null | undefined;
  updatedAt?: string | null;
}) {
  const stale = isDataStale(updatedAt);
  const label = confidenceLabel(confidence);
  return (
    <span
      className={clsx(
        "inline-flex rounded-full border px-2 py-0.5 text-[11px]",
        (confidence ?? 0) >= 0.75
          ? "border-emerald-500/30 text-emerald-600 dark:text-emerald-300 bg-emerald-500/10"
          : (confidence ?? 0) >= 0.5
            ? "border-yellow-500/30 text-yellow-700 dark:text-yellow-300 bg-yellow-500/10"
            : "border-orange-500/30 text-orange-700 dark:text-orange-300 bg-orange-500/10"
      )}
    >
      {label}
      {stale ? " · Stale" : ""}
    </span>
  );
}

export function sourceTooltip({
  definition,
  source,
  confidence,
  updatedAt,
  validation,
}: {
  definition: string;
  source?: string | null;
  confidence?: number | null;
  updatedAt?: string | null;
  validation?: string | null;
}): string {
  const updated = updatedAt ? new Date(updatedAt).toLocaleString() : "—";
  return [
    definition,
    `Source: ${source ?? "—"}`,
    `Confidence: ${confidenceLabel(confidence)}`,
    `Updated: ${updated}`,
    validation ? `Validation: ${validation}` : null,
  ]
    .filter(Boolean)
    .join("\n");
}

export function MetricWithSourceTooltip({
  children,
  title,
}: {
  children: ReactNode;
  title: string;
}) {
  return <span title={title}>{children}</span>;
}
