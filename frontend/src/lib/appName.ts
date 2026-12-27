/** Product name shown in shell UI (header, login, document title via index.html). */
export const APP_DISPLAY_NAME = "AlphaNeuron";

/**
 * Splits a PascalCase name (e.g. "AlphaNeuron") into two all-caps parts for the wordmark
 * (bold first half, lighter second half), matching a finance-style lockup.
 *
 * Implemented without RegExp lookbehind so older Safari / WebKit does not throw on import
 * (Home eagerly calls this at module load; a SyntaxError there yields a blank page).
 */
export function getAppWordmarkLockup(
  name: string
): { bold: string; light: string } {
  // First lowercase→uppercase transition (e.g. Alpha|Neuron). ASCII letters plus
  // common Latin-1 lowercase so we don't rely on RegExp lookbehind or \p{} (older browsers).
  let cut = -1;
  for (let i = 1; i < name.length; i++) {
    const prev = name[i - 1]!;
    const cur = name[i]!;
    const lowerThenUpper =
      /[a-zà-ÿ]/.test(prev) && /[A-Z]/.test(cur);
    if (lowerThenUpper) {
      cut = i;
      break;
    }
  }
  if (cut > 0) {
    return {
      bold: name.slice(0, cut).toUpperCase(),
      light: name.slice(cut).toUpperCase(),
    };
  }
  return { bold: name.toUpperCase(), light: "" };
}
