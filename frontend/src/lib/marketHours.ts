/**
 * NSE / BSE market hours helpers. All times computed in Asia/Kolkata
 * regardless of the user's local timezone. Public holidays are NOT
 * currently modeled — weekends + hours only.
 *
 * Regular trading: Mon-Fri, 09:15 to 15:30 IST
 * Pre-open session: 09:00 to 09:15 IST (order entry / matching)
 */

export type MarketStatus = "open" | "pre-open" | "closed";

const OPEN_MIN = 9 * 60 + 15; // 09:15
const CLOSE_MIN = 15 * 60 + 30; // 15:30
const PRE_OPEN_MIN = 9 * 60; // 09:00
const BUSINESS_DAYS = new Set(["Mon", "Tue", "Wed", "Thu", "Fri"]);

interface IstParts {
  weekday: string;
  hour: number;
  minute: number;
}

function getIstParts(now: Date): IstParts {
  const fmt = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    hour12: false,
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
  const parts = fmt.formatToParts(now);
  const map: Record<string, string> = {};
  for (const p of parts) map[p.type] = p.value;
  const hour = parseInt(map.hour ?? "0", 10);
  // Intl can render "24" for midnight in some locales; normalise.
  return {
    weekday: map.weekday ?? "",
    hour: hour === 24 ? 0 : hour,
    minute: parseInt(map.minute ?? "0", 10),
  };
}

export interface MarketInfo {
  status: MarketStatus;
  /** Current IST weekday short code (e.g. "Mon"). */
  weekdayIST: string;
  /** Current IST time as "HH:MM". */
  nowIST: string;
  /** Short label for UI: "Live", "Pre-open", "Closed". */
  label: string;
  /**
   * Friendly contextual text for the closed state:
   * "Closes at 15:30" when open, "Opens Mon 09:15" when closed, etc.
   */
  contextLabel: string;
}

/** Returns the NSE market status at the given moment (defaults to now). */
export function getMarketInfo(now: Date = new Date()): MarketInfo {
  const { weekday, hour, minute } = getIstParts(now);
  const mins = hour * 60 + minute;
  const isBusinessDay = BUSINESS_DAYS.has(weekday);

  let status: MarketStatus = "closed";
  if (isBusinessDay) {
    if (mins >= OPEN_MIN && mins <= CLOSE_MIN) status = "open";
    else if (mins >= PRE_OPEN_MIN && mins < OPEN_MIN) status = "pre-open";
  }

  const nowIST = `${hour.toString().padStart(2, "0")}:${minute
    .toString()
    .padStart(2, "0")}`;

  let label: string;
  let contextLabel: string;

  if (status === "open") {
    label = "Live";
    contextLabel = "Closes at 15:30 IST";
  } else if (status === "pre-open") {
    label = "Pre-open";
    contextLabel = "Opens at 09:15 IST";
  } else {
    label = "Closed";
    contextLabel = nextOpenLabel(weekday, mins);
  }

  return { status, weekdayIST: weekday, nowIST, label, contextLabel };
}

function nextOpenLabel(currentWeekday: string, minsNow: number): string {
  const order = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const idx = order.indexOf(currentWeekday);
  if (idx === -1) return "Opens Mon 09:15 IST";

  // Same day, before open: "Opens today 09:15 IST"
  if (BUSINESS_DAYS.has(currentWeekday) && minsNow < OPEN_MIN) {
    return "Opens today 09:15 IST";
  }

  // Otherwise find the next business day.
  for (let step = 1; step <= 7; step++) {
    const nextIdx = (idx + step) % 7;
    const nextDay = order[nextIdx];
    if (BUSINESS_DAYS.has(nextDay)) {
      const prefix = step === 1 ? "tomorrow" : nextDay;
      return `Opens ${prefix} 09:15 IST`;
    }
  }
  return "Opens Mon 09:15 IST";
}
