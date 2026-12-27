import type { MouseEvent, ReactNode } from "react";
import clsx from "clsx";

export type SymbolCellProps = {
  symbol: string;
  /** Company name, shown muted and truncated under the symbol. */
  name?: string | null;
  /** When set, the symbol is a button that calls onOpen(symbol). */
  onOpen?: (symbol: string) => void;
  /** Trailing inline content (e.g. a Chip). */
  badge?: ReactNode;
  className?: string;
};

/**
 * Symbol + optional company name for table/list cells. With `onOpen` it is a
 * real <button> (Tab / Enter / Space work) and stops propagation so a parent
 * row's onRowClick does not also fire.
 *
 * @example
 * { key: "symbol", header: "Symbol", sticky: true, width: 180,
 *   render: (r) => <SymbolCell symbol={r.symbol} name={r.name} onOpen={openDeepDive} /> }
 */
export function SymbolCell({ symbol, name, onOpen, badge, className }: SymbolCellProps) {
  const body = (
    <>
      <span className="block truncate font-semibold text-fg group-hover:text-brand">{symbol}</span>
      {name ? <span className="block truncate text-2xs text-muted">{name}</span> : null}
    </>
  );

  return (
    <div className={clsx("flex min-w-0 items-center gap-2", className)}>
      {onOpen ? (
        <button
          type="button"
          onClick={(e: MouseEvent<HTMLButtonElement>) => {
            e.stopPropagation();
            onOpen(symbol);
          }}
          onKeyDown={(e) => e.stopPropagation()}
          title={name ? `${symbol} · ${name}` : symbol}
          aria-label={name ? `Open ${symbol}, ${name}` : `Open ${symbol}`}
          className="group min-w-0 rounded text-left"
        >
          {body}
        </button>
      ) : (
        <div className="min-w-0" title={name ? `${symbol} · ${name}` : symbol}>
          {body}
        </div>
      )}
      {badge}
    </div>
  );
}
