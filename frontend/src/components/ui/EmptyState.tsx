import type { ReactNode } from "react";
import clsx from "clsx";
import { Inbox } from "lucide-react";

export type EmptyStateProps = {
  message: ReactNode;
  /** Optional bold line above the message. */
  title?: ReactNode;
  /** Defaults to an inbox icon; pass `null` for none. */
  icon?: ReactNode;
  /** e.g. a <Button> to create the first item. */
  action?: ReactNode;
  /** Tighter padding for use inside table cells / small cards. */
  compact?: boolean;
  className?: string;
};

/**
 * Neutral "nothing here yet" block.
 *
 * @example
 * <EmptyState
 *   title="No holdings"
 *   message="Connect Kite to import your portfolio."
 *   action={<Button size="sm" onClick={connect}>Connect Kite</Button>}
 * />
 */
export function EmptyState({
  message,
  title,
  icon = <Inbox size={20} />,
  action,
  compact = false,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={clsx(
        "flex flex-col items-center justify-center text-center",
        compact ? "gap-1.5 px-3 py-6" : "gap-2 px-4 py-10",
        className,
      )}
    >
      {icon != null && (
        <span aria-hidden="true" className="flex h-9 w-9 items-center justify-center rounded-full bg-subtle text-muted">
          {icon}
        </span>
      )}
      {title != null && <p className="text-sm font-semibold text-fg">{title}</p>}
      <p className="max-w-sm text-sm text-muted">{message}</p>
      {action != null && <div className="mt-2">{action}</div>}
    </div>
  );
}
