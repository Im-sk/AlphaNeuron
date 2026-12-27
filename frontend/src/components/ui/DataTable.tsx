import type { CSSProperties, KeyboardEvent, Key, ReactNode } from "react";
import clsx from "clsx";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";

export type DataTableAlign = "left" | "right" | "center";

export type DataTableColumn<T> = {
  /** Unique column id; also the default field read from the row when `render` is absent. */
  key: string;
  header: ReactNode;
  /** Defaults to `right` for numeric columns, `left` otherwise. */
  align?: DataTableAlign;
  /** Applied once via <colgroup>, so header and cells always share it (number = px). */
  width?: number | string;
  /** Pin this column to the left edge while scrolling horizontally. At most one column. */
  sticky?: boolean;
  /** Tabular, right-aligned figures (`.num`). */
  numeric?: boolean;
  render?: (row: T, index: number) => ReactNode;
  /** Native tooltip for the header cell. */
  headerTitle?: string;
  /** Extra classes for this column's body cells. */
  className?: string;
};

export type DataTableDensity = "compact" | "comfortable";

export type DataTableProps<T> = {
  columns: ReadonlyArray<DataTableColumn<T>>;
  rows: ReadonlyArray<T>;
  rowKey: (row: T, index: number) => Key;
  /** Makes rows clickable and keyboard-activatable (Enter / Space). */
  onRowClick?: (row: T, index: number) => void;
  density?: DataTableDensity;
  /** Shown when not loading and `rows` is empty. */
  emptyState?: ReactNode;
  loading?: boolean;
  /** Number of skeleton rows while loading. Default 5. */
  loadingRows?: number;
  /**
   * Mobile layout: below `sm` render each row with this instead of the table.
   * Omit to keep the (horizontally scrollable) table on all sizes.
   */
  renderCard?: (row: T, index: number) => ReactNode;
  /** Accessible table caption (visually hidden). */
  caption?: string;
  /** Scroll height for the wrapper; the sticky header only pins inside a bounded height. */
  maxHeight?: number | string;
  rowClassName?: (row: T, index: number) => string | undefined;
  className?: string;
};

const ALIGN_CLASS: Record<DataTableAlign, string> = {
  left: "text-left",
  right: "text-right",
  center: "text-center",
};

const DENSITY_CELL: Record<DataTableDensity, string> = {
  compact: "px-3 py-1.5",
  comfortable: "px-4 py-2.5",
};

function cssSize(v: number | string | undefined): string | undefined {
  return typeof v === "number" ? `${v}px` : v;
}

function defaultCell<T>(row: T, key: string): ReactNode {
  const v = (row as unknown as Record<string, unknown>)[key];
  if (v == null || v === "") return "—";
  return typeof v === "number" || typeof v === "string" ? v : String(v);
}

/**
 * Typed data table: one column definition drives header, width, alignment and cells.
 * Header is sticky with an opaque background; numeric columns are right-aligned
 * with tabular figures; one column may be pinned left.
 *
 * @example
 * type Row = { symbol: string; name: string; qty: number; pnlPct: number };
 * const columns: DataTableColumn<Row>[] = [
 *   { key: "symbol", header: "Symbol", sticky: true, width: 180,
 *     render: (r) => <SymbolCell symbol={r.symbol} name={r.name} onOpen={open} /> },
 *   { key: "qty", header: "Qty", numeric: true, width: 80 },
 *   { key: "pnlPct", header: "P&L %", numeric: true, width: 96,
 *     render: (r) => <span className={signClass(r.pnlPct)}>{fmtPct(r.pnlPct)}</span> },
 * ];
 * <DataTable
 *   columns={columns}
 *   rows={rows}
 *   rowKey={(r) => r.symbol}
 *   onRowClick={(r) => open(r.symbol)}
 *   loading={q.isLoading}
 *   maxHeight={480}
 *   emptyState={<EmptyState compact message="No holdings yet." />}
 *   renderCard={(r) => <HoldingCard row={r} />}
 * />
 */
export function DataTable<T>({
  columns,
  rows,
  rowKey,
  onRowClick,
  density = "compact",
  emptyState,
  loading = false,
  loadingRows = 5,
  renderCard,
  caption,
  maxHeight,
  rowClassName,
  className,
}: DataTableProps<T>) {
  // Only the first `sticky` column is pinned.
  const stickyIndex = columns.findIndex((c) => c.sticky);
  const allWidths = columns.length > 0 && columns.every((c) => c.width != null);
  const cellPad = DENSITY_CELL[density];
  const textSize = density === "compact" ? "text-dense" : "text-sm";
  const isEmpty = !loading && rows.length === 0;

  const alignOf = (c: DataTableColumn<T>): DataTableAlign => c.align ?? (c.numeric ? "right" : "left");
  const stickyCell = (i: number) => i === stickyIndex && "sticky left-0 bg-table-sticky";

  const onRowKeyDown = (e: KeyboardEvent<HTMLElement>, row: T, i: number) => {
    if (e.target !== e.currentTarget) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onRowClick?.(row, i);
    }
  };

  const empty = emptyState ?? <EmptyState compact message="No data to show." />;

  const table = (
    <div
      className={clsx("card-data relative w-full overflow-auto", renderCard && "hidden sm:block")}
      style={{ maxHeight: cssSize(maxHeight) }}
      aria-busy={loading || undefined}
    >
      <table
        className={clsx("w-full border-separate border-spacing-0", textSize)}
        style={{ tableLayout: allWidths ? "fixed" : "auto" } as CSSProperties}
      >
        {caption && <caption className="sr-only">{caption}</caption>}
        <colgroup>
          {columns.map((c) => (
            <col key={c.key} style={{ width: cssSize(c.width) }} />
          ))}
        </colgroup>
        <thead>
          <tr>
            {columns.map((c, i) => (
              <th
                key={c.key}
                scope="col"
                title={c.headerTitle}
                className={clsx(
                  "sticky top-0 z-sticky whitespace-nowrap border-b border-line bg-table-sticky text-2xs font-semibold uppercase text-muted shadow-sticky",
                  cellPad,
                  ALIGN_CLASS[alignOf(c)],
                  c.numeric && "num",
                  i === stickyIndex && "left-0 z-20",
                )}
              >
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {loading
            ? Array.from({ length: Math.max(1, loadingRows) }, (_, r) => (
                <tr key={`sk-${r}`} aria-hidden="true">
                  {columns.map((c, i) => (
                    <td key={c.key} className={clsx("border-b border-line", cellPad, stickyCell(i), i === stickyIndex && "z-[5]")}>
                      <Skeleton
                        variant="line"
                        height={12}
                        width={alignOf(c) === "right" ? "60%" : "80%"}
                        className={alignOf(c) === "right" ? "ml-auto" : undefined}
                      />
                    </td>
                  ))}
                </tr>
              ))
            : isEmpty
              ? (
                  <tr>
                    <td colSpan={columns.length}>{empty}</td>
                  </tr>
                )
              : rows.map((row, r) => (
                  <tr
                    key={rowKey(row, r)}
                    className={clsx(
                      "group/row",
                      onRowClick && "tr-hover cursor-pointer",
                      rowClassName?.(row, r),
                    )}
                    onClick={onRowClick ? () => onRowClick(row, r) : undefined}
                    onKeyDown={onRowClick ? (e) => onRowKeyDown(e, row, r) : undefined}
                    tabIndex={onRowClick ? 0 : undefined}
                  >
                    {columns.map((c, i) => (
                      <td
                        key={c.key}
                        className={clsx(
                          "border-b border-line text-fg group-last/row:border-b-0",
                          cellPad,
                          ALIGN_CLASS[alignOf(c)],
                          c.numeric && "num",
                          stickyCell(i),
                          i === stickyIndex && "z-[5]",
                          c.className,
                        )}
                      >
                        {c.render ? c.render(row, r) : defaultCell(row, c.key)}
                      </td>
                    ))}
                  </tr>
                ))}
        </tbody>
      </table>
    </div>
  );

  if (!renderCard) return <div className={className}>{table}</div>;

  return (
    <div className={className}>
      {table}
      <ul className="flex flex-col gap-2 sm:hidden" aria-busy={loading || undefined}>
        {loading
          ? Array.from({ length: Math.max(1, Math.min(loadingRows, 4)) }, (_, r) => (
              <li key={`sk-${r}`}>
                <Skeleton height={72} />
              </li>
            ))
          : isEmpty
            ? <li>{empty}</li>
            : rows.map((row, r) => (
                <li
                  key={rowKey(row, r)}
                  onClick={onRowClick ? () => onRowClick(row, r) : undefined}
                  onKeyDown={onRowClick ? (e) => onRowKeyDown(e, row, r) : undefined}
                  tabIndex={onRowClick ? 0 : undefined}
                  className={clsx(onRowClick && "cursor-pointer rounded-xl")}
                >
                  {renderCard(row, r)}
                </li>
              ))}
      </ul>
    </div>
  );
}
