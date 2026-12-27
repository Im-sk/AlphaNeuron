import { useEffect, useState } from "react";
import { X, Info } from "lucide-react";
import clsx from "clsx";
import { GlassModal } from "@/components/GlassModal";

export type AddAccountValues = {
  name: string;
  connectKite: boolean;
  /** Non-empty = store as this account’s Kite app; empty = use server .env (if any). */
  kiteApiKey: string;
  kiteApiSecret: string;
};

type Props = {
  open: boolean;
  onClose: () => void;
  /** If true, server has `KITE_*` in .env; user can still override with fields below. */
  serverKiteEnvConfigured: boolean;
  isPending: boolean;
  onSubmit: (v: AddAccountValues) => void;
  defaultName?: string;
  title?: string;
  submitLabel?: string;
  /** Case-insensitive duplicate check before calling the API. */
  existingAccountNames?: string[];
  /** Last API error (e.g. 409 conflict); cleared when user edits fields if `onDismissApiError` is set. */
  submitError?: string | null;
  onDismissApiError?: () => void;
  /** When true, show a hint about logging out of Zerodha before linking another login. */
  hasLinkedKiteAccounts?: boolean;
};

/**
 * Add portfolio account with optional [Kite Connect](https://developers.kite.trade/) app
 * key + secret for this user when not using a shared key in the server .env.
 */
export function AddAccountModal({
  open,
  onClose,
  serverKiteEnvConfigured,
  isPending,
  onSubmit,
  defaultName = "",
  title = "Add account",
  submitLabel = "Create account",
  existingAccountNames = [],
  submitError = null,
  onDismissApiError,
  hasLinkedKiteAccounts = false,
}: Props) {
  const [name, setName] = useState(defaultName);
  const [connectKite, setConnectKite] = useState(true);
  const [kiteKey, setKiteKey] = useState("");
  const [kiteSecret, setKiteSecret] = useState("");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(defaultName);
      setErr(null);
    }
  }, [open, defaultName]);

  if (!open) return null;

  const canOAuthAfter =
    serverKiteEnvConfigured ||
    (kiteKey.trim().length > 0 && kiteSecret.trim().length > 0);

  function handleClose() {
    setErr(null);
    onClose();
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    const n = name.trim();
    if (!n) {
      setErr("Enter a name for this account.");
      return;
    }
    const lower = n.toLowerCase();
    if (
      existingAccountNames.some((x) => (x || "").trim().toLowerCase() === lower)
    ) {
      setErr(
        `An account named "${n}" already exists. Pick a different name, or use Kite for that account to update keys or sync.`
      );
      return;
    }
    if (kiteKey.trim() && !kiteSecret.trim()) {
      setErr("If you enter an API key, you must also enter the API secret.");
      return;
    }
    if (!kiteKey.trim() && kiteSecret.trim()) {
      setErr("If you enter a secret, you must also enter the API key.");
      return;
    }
    if (connectKite && !canOAuthAfter) {
      setErr(
        "To open Zerodha after creating, either set KITE_API_KEY + KITE_API_SECRET in the server .env or paste this account’s Kite app key and secret from developers.kite.trade."
      );
      return;
    }
    onSubmit({
      name: n,
      connectKite: connectKite && canOAuthAfter,
      kiteApiKey: kiteKey.trim(),
      kiteApiSecret: kiteSecret.trim(),
    });
  }

  return (
    <GlassModal
      open={open}
      onClose={handleClose}
      panelClassName="max-w-md p-5"
      labelledBy="add-account-modal-title"
    >
      <button
        type="button"
        onClick={handleClose}
        className="absolute top-3 right-3 text-muted hover:text-fg"
        aria-label="Close"
      >
        <X size={18} />
      </button>
      <h2 id="add-account-modal-title" className="text-lg font-semibold pr-8">
        {title}
      </h2>
      <p className="text-xs text-muted mt-1">
        One <strong className="text-fg/90 font-medium">Kite “app”</strong> is
        registered on{" "}
        <a
          className="text-brand hover:underline"
          href="https://developers.kite.trade/"
          target="_blank"
          rel="noreferrer"
        >
          developers.kite.trade
        </a>
        . The API key and secret identify that app (not your Zerodha
        password). You can set one shared pair in the server{" "}
        <code className="text-fg/80">.env</code>, or paste a pair for this
        account only.
      </p>

      <form onSubmit={handleSubmit} className="mt-4 space-y-3">
        <div>
          <label className="kpi-label">Account name</label>
          <input
            className="input-base mt-1 w-full"
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              onDismissApiError?.();
            }}
            placeholder="e.g. Primary, Family"
            autoFocus
          />
        </div>

        <div className="rounded-lg border border-line/80 bg-subtle/30 p-3 space-y-2">
          <div className="text-xs font-medium text-fg/90 flex items-center gap-1.5">
            <Info size={14} className="text-muted" />
            Kite Connect app (optional for this account)
          </div>
          <p className="text-[11px] text-muted leading-relaxed">
            {serverKiteEnvConfigured
              ? "The server is already using KITE_API_KEY in .env — you can leave these empty to reuse it."
              : "Paste the API key and secret for the Kite app that has this account’s redirect URL = your backend /api/kite/callback."}
          </p>
          <div>
            <label className="kpi-label">API key</label>
            <input
              className="input-base mt-1 w-full font-mono text-sm"
              value={kiteKey}
              onChange={(e) => {
                setKiteKey(e.target.value);
                onDismissApiError?.();
              }}
              placeholder="Optional if server .env is set"
              autoComplete="off"
            />
          </div>
          <div>
            <label className="kpi-label">API secret</label>
            <input
              type="password"
              className="input-base mt-1 w-full font-mono text-sm"
              value={kiteSecret}
              onChange={(e) => {
                setKiteSecret(e.target.value);
                onDismissApiError?.();
              }}
              placeholder="Optional if server .env is set"
              autoComplete="off"
            />
          </div>
        </div>

        <label className="flex items-start gap-2 text-sm text-muted cursor-pointer">
          <input
            type="checkbox"
            className="mt-0.5 rounded border-line"
            checked={connectKite}
            onChange={(e) => setConnectKite(e.target.checked)}
            disabled={!canOAuthAfter}
          />
          <span
            className={clsx(!canOAuthAfter && "opacity-60")}
          >
            After creating, open Zerodha to sign in and link this account
          </span>
        </label>
        {!canOAuthAfter ? (
          <p className="text-[11px] text-amber-600/90 dark:text-amber-400/90">
            Set server .env or fill API key+secret above to enable this
            option.
          </p>
        ) : hasLinkedKiteAccounts && connectKite ? (
          <p className="text-[11px] text-amber-600/90 dark:text-amber-400/90">
            Another account is already linked to Zerodha. You will be asked to
            log out at kite.zerodha.com first so you can sign in with a
            different Zerodha ID.
          </p>
        ) : null}

        {err || submitError ? (
          <p className="text-sm text-neg" role="alert">
            {err ?? submitError}
          </p>
        ) : null}

        <div className="flex justify-end gap-2 pt-1">
          <button type="button" className="btn-ghost" onClick={handleClose}>
            Cancel
          </button>
          <button
            type="submit"
            className="btn-primary"
            disabled={isPending}
          >
            {isPending ? "Saving…" : submitLabel}
          </button>
        </div>
      </form>
    </GlassModal>
  );
}
