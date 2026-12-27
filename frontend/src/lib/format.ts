const inr = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});

const inr2 = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 2,
});

/** en-IN grouping with exactly `digits` decimals; one cached formatter per digit count. */
const numFormatters = new Map<number, Intl.NumberFormat>();
function numFormatter(digits: number): Intl.NumberFormat {
  const d = Math.min(20, Math.max(0, Math.trunc(digits)));
  let f = numFormatters.get(d);
  if (!f) {
    f = new Intl.NumberFormat("en-IN", {
      minimumFractionDigits: d,
      maximumFractionDigits: d,
    });
    numFormatters.set(d, f);
  }
  return f;
}

export function fmtInr(v: number | null | undefined, precise = false): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return (precise ? inr2 : inr).format(v);
}

/** Signed percent, e.g. `+1,234.50%` / `-0.75%`. */
export function fmtPct(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  const sign = v > 0 ? "+" : "";
  return `${sign}${numFormatter(digits).format(v)}%`;
}

/** en-IN number with exactly `digits` decimals (default 2), e.g. `1,23,456.70`. */
export function fmtNum(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return numFormatter(digits).format(v);
}

/** Compact rupees in Indian units, e.g. `₹1.25 Cr`, `-₹3.40 L`, `₹950`. */
export function fmtCompactInr(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1e7) return `${sign}₹${(abs / 1e7).toFixed(2)} Cr`;
  if (abs >= 1e5) return `${sign}₹${(abs / 1e5).toFixed(2)} L`;
  if (abs >= 1e3) return `${sign}₹${(abs / 1e3).toFixed(2)} K`;
  return `${sign}₹${abs.toFixed(0)}`;
}

export function signClass(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "text-fg/80";
  if (v > 0) return "num-pos";
  if (v < 0) return "num-neg";
  return "text-fg/80";
}

/** Locale date+time for ISO timestamps from the API (e.g. Kite last_sync_at). */
export function fmtIsoDateTime(iso: string | null | undefined): string | null {
  if (!iso) return null;
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return null;
    return d.toLocaleString(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    });
  } catch {
    return null;
  }
}

/** Short Indian date, e.g. "07 Dec 26"; "—" when missing. */
export function fmtShortDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" });
}

/**
 * Label for a "since the previous session" panel. A normal one-trading-day gap (incl. weekends)
 * reads "Since yesterday"; a larger gap (backend was off, long holiday) shows the real start
 * date instead, e.g. "Since Oct 6", so the label never claims "yesterday" for older data.
 */
export function sinceLabel(prevIso?: string | null, curIso?: string | null): string {
  if (!prevIso || !curIso) return "Since yesterday";
  const prev = new Date(`${prevIso}T12:00:00`);
  const cur = new Date(`${curIso}T12:00:00`);
  if (Number.isNaN(prev.getTime()) || Number.isNaN(cur.getTime())) return "Since yesterday";
  let weekdays = 0;
  for (const d = new Date(prev); d < cur; ) {
    d.setDate(d.getDate() + 1);
    const wd = d.getDay();
    if (wd !== 0 && wd !== 6) weekdays += 1;
  }
  if (weekdays <= 1) return "Since yesterday";
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `Since ${months[prev.getMonth()]} ${prev.getDate()}`;
}
