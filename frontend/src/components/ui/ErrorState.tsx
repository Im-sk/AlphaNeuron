import type { ReactNode } from "react";
import clsx from "clsx";
import { AlertTriangle, RotateCw } from "lucide-react";
import { Button } from "./Button";

export type ErrorStateProps = {
  message: ReactNode;
  /** Shows a Retry button when provided. */
  onRetry?: () => void;
  retryLabel?: string;
  /** True while a retry is in flight (spinner on the button). */
  retrying?: boolean;
  /** Technical details (error text, status code) behind a disclosure. */
  details?: ReactNode | Error;
  compact?: boolean;
  className?: string;
};

function detailsText(details: ReactNode | Error): ReactNode {
  if (details instanceof Error) return details.message;
  return details;
}

/**
 * Error block with optional retry and a collapsed "Details" disclosure.
 * Announced to screen readers via role="alert".
 *
 * @example
 * if (q.isError) {
 *   return (
 *     <ErrorState
 *       message="Couldn't load holdings."
 *       onRetry={() => q.refetch()}
 *       retrying={q.isFetching}
 *       details={String(q.error)}
 *     />
 *   );
 * }
 */
export function ErrorState({
  message,
  onRetry,
  retryLabel = "Retry",
  retrying = false,
  details,
  compact = false,
  className,
}: ErrorStateProps) {
  return (
    <div
      role="alert"
      className={clsx(
        "flex flex-col items-center justify-center text-center",
        compact ? "gap-1.5 px-3 py-6" : "gap-2 px-4 py-10",
        className,
      )}
    >
      <span aria-hidden="true" className="flex h-9 w-9 items-center justify-center rounded-full bg-neg/10 text-neg">
        <AlertTriangle size={18} />
      </span>
      <p className="max-w-sm text-sm text-fg">{message}</p>
      {onRetry && (
        <Button
          variant="secondary"
          size="sm"
          onClick={onRetry}
          loading={retrying}
          leftIcon={<RotateCw size={14} />}
          className="mt-1"
        >
          {retryLabel}
        </Button>
      )}
      {details != null && details !== "" && (
        <details className="mt-1 w-full max-w-md text-left">
          <summary className="cursor-pointer select-none text-center text-xs text-muted hover:text-fg">
            Details
          </summary>
          <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-subtle p-2 text-2xs text-muted">
            {detailsText(details)}
          </pre>
        </details>
      )}
    </div>
  );
}
