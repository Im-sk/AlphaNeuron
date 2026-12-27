import type { Account } from "@/types/api";
import { api } from "@/api/client";

/** True when another portfolio account already has a linked Zerodha login. */
export function needsKiteSwitchPrompt(
  accountId: number,
  accounts: Account[]
): Account[] {
  return accounts.filter(
    (a) =>
      a.id !== accountId &&
      a.kite_connected &&
      Boolean(a.kite_user_id?.trim())
  );
}

export function beginKiteLogin(accountId: number): void {
  window.location.assign(api.kiteLoginUrl(accountId));
}

/** Decode `?kite=error&message=...` from the post-OAuth redirect. */
export function parseKiteOAuthError(): string | null {
  const p = new URLSearchParams(window.location.search);
  if (p.get("kite") !== "error") return null;
  const raw = p.get("message");
  if (!raw) return "Kite login was cancelled or failed.";
  try {
    return decodeURIComponent(raw.replace(/\+/g, " "));
  } catch {
    return raw.replace(/\+/g, " ");
  }
}

export function clearKiteOAuthQueryParams(): void {
  const url = new URL(window.location.href);
  url.searchParams.delete("kite");
  url.searchParams.delete("account");
  url.searchParams.delete("message");
  const clean =
    url.pathname +
    (url.searchParams.toString() ? `?${url.searchParams}` : "") +
    url.hash;
  window.history.replaceState({}, document.title, clean);
}
