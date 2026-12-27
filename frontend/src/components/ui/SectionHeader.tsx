import type { ReactNode } from "react";
import clsx from "clsx";

export type SectionHeaderProps = {
  title: ReactNode;
  subtitle?: ReactNode;
  /** Trailing slot (buttons, filters, a Chip…). */
  actions?: ReactNode;
  /** Id for the <h3>, so the parent can use `aria-labelledby`. */
  id?: string;
  className?: string;
};

/**
 * Card / panel header: a real <h3> title, optional subtitle and trailing actions.
 *
 * @example
 * <SectionHeader
 *   id="holdings-title"
 *   title="Holdings"
 *   subtitle="Live prices, refreshed every minute"
 *   actions={<Button size="sm" variant="ghost">Export</Button>}
 * />
 */
export function SectionHeader({ title, subtitle, actions, id, className }: SectionHeaderProps) {
  return (
    <div className={clsx("card-head", className)}>
      <div className="min-w-0">
        <h3 id={id} className="card-title truncate">
          {title}
        </h3>
        {subtitle != null && <p className="card-sub">{subtitle}</p>}
      </div>
      {actions != null && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}
