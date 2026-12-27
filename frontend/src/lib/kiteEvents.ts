/** Dispatched from {@link App} after Kite OAuth redirect + sync completes. */
export const KITE_SYNC_COMPLETE_EVENT = "pa:kite-sync-complete";

export type KiteSyncCompleteDetail =
  | { ok: true }
  | { ok: false; message: string };

/** Set before navigating so Summary/Portfolio can open the Kite dialog on arrival. */
export const PENDING_OPEN_KITE_DIALOG_KEY = "pa:pending-open-kite-dialog";

export function requestOpenKiteDialogThenNavigate(
  navigate: (path: string) => void,
  path: "/portfolio" | "/" = "/portfolio"
): void {
  try {
    sessionStorage.setItem(PENDING_OPEN_KITE_DIALOG_KEY, "1");
  } catch {
    /* ignore */
  }
  navigate(path);
}
