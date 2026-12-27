import type { CSSProperties } from "react";
import clsx from "clsx";

export type SkeletonVariant = "block" | "line" | "table";

export type SkeletonProps = {
  variant?: SkeletonVariant;
  /**
   * Height of the block, of each line, or of each table row (number = px).
   * Defaults: block 88, line 12, table 36.
   */
  height?: number | string;
  /** Width of a block / single line (number = px). Defaults to 100%. */
  width?: number | string;
  /** `line`: number of lines (the last one is shortened). Default 1. */
  lines?: number;
  /** `table`: rows / columns. Defaults 5 × 4. */
  rows?: number;
  columns?: number;
  className?: string;
};

const DEFAULT_HEIGHT: Record<SkeletonVariant, number> = { block: 88, line: 12, table: 36 };

/**
 * Loading placeholder. Decorative (aria-hidden); put `aria-busy` on the region
 * it stands in for. Animation stops under prefers-reduced-motion.
 *
 * @example
 * <Skeleton />                                 // 88px block (Stat-sized)
 * <Skeleton variant="line" lines={3} />
 * <Skeleton variant="table" rows={8} columns={6} height={32} />
 */
export function Skeleton({
  variant = "block",
  height,
  width,
  lines = 1,
  rows = 5,
  columns = 4,
  className,
}: SkeletonProps) {
  const h = height ?? DEFAULT_HEIGHT[variant];

  if (variant === "line") {
    return (
      <div aria-hidden="true" className={clsx("flex flex-col gap-2", className)} style={{ width }}>
        {Array.from({ length: Math.max(1, lines) }, (_, i) => (
          <div
            key={i}
            className="skeleton"
            style={{ height: h, width: lines > 1 && i === lines - 1 ? "60%" : "100%" }}
          />
        ))}
      </div>
    );
  }

  if (variant === "table") {
    const cols = Math.max(1, columns);
    const rowStyle: CSSProperties = {
      height: h,
      display: "grid",
      gridTemplateColumns: `2fr repeat(${cols - 1}, 1fr)`,
    };
    return (
      <div aria-hidden="true" className={clsx("flex flex-col", className)} style={{ width }}>
        {Array.from({ length: Math.max(1, rows) }, (_, r) => (
          <div key={r} className="items-center gap-4 border-b border-line px-3" style={rowStyle}>
            {Array.from({ length: cols }, (_, c) => (
              <div key={c} className="skeleton h-3" style={{ width: c === 0 ? "70%" : "60%", justifySelf: c === 0 ? "start" : "end" }} />
            ))}
          </div>
        ))}
      </div>
    );
  }

  return (
    <div
      aria-hidden="true"
      className={clsx("skeleton rounded-xl border border-line/60", className)}
      style={{ height: h, width }}
    />
  );
}
