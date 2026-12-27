import { ExternalLink, X } from "lucide-react";
import type { Account } from "@/types/api";
import { GlassModal } from "@/components/GlassModal";

type Props = {
  open: boolean;
  targetAccountName: string;
  linkedAccounts: Account[];
  onCancel: () => void;
  onContinue: () => void;
};

/**
 * Shown before Kite OAuth when another Zerodha login is already linked.
 * Kite reuses the browser session at kite.zerodha.com — user must log out there first.
 */
export function KiteSwitchUserModal({
  open,
  targetAccountName,
  linkedAccounts,
  onCancel,
  onContinue,
}: Props) {
  return (
    <GlassModal
      open={open}
      onClose={onCancel}
      panelClassName="max-w-md p-5"
      labelledBy="kite-switch-user-title"
      zIndexClass="z-[220]"
    >
      <button
        type="button"
        onClick={onCancel}
        className="absolute top-3 right-3 text-muted hover:text-fg"
        aria-label="Close"
      >
        <X size={18} />
      </button>
      <h2 id="kite-switch-user-title" className="text-lg font-semibold pr-8">
        Link a different Zerodha login
      </h2>
      <p className="text-sm text-muted mt-2 leading-relaxed">
        You are linking <strong className="text-fg/90">{targetAccountName}</strong>.
        Zerodha will reuse whichever login is active in your browser — so if you
        stay signed in as your first account, both portfolio accounts end up with
        the same holdings.
      </p>
      <ul className="mt-3 text-sm text-muted space-y-1.5 list-disc pl-5">
        {linkedAccounts.map((a) => (
          <li key={a.id}>
            <span className="text-fg/90">{a.name}</span>
            {a.kite_user_id ? (
              <span className="text-muted"> · {a.kite_user_id}</span>
            ) : null}
          </li>
        ))}
      </ul>
      <ol className="mt-4 text-sm text-muted space-y-2 list-decimal pl-5">
        <li>
          Open{" "}
          <a
            href="https://kite.zerodha.com/"
            target="_blank"
            rel="noreferrer"
            className="text-brand hover:underline inline-flex items-center gap-0.5"
          >
            kite.zerodha.com
            <ExternalLink size={12} aria-hidden />
          </a>{" "}
          and <strong className="text-fg/90">log out</strong> of the current Zerodha user.
        </li>
        <li>Come back here and click Continue — you will be asked to sign in with the other Zerodha ID.</li>
      </ol>
      <p className="text-[11px] text-muted mt-3">
        Tip: a private/incognito window also works if you prefer not to log out.
      </p>
      <div className="flex justify-end gap-2 pt-4">
        <button type="button" className="btn-ghost" onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className="btn-primary" onClick={onContinue}>
          Continue to Zerodha login
        </button>
      </div>
    </GlassModal>
  );
}
