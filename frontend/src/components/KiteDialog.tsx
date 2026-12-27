import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, ChevronDown, Link2, RefreshCw, Unplug, X } from "lucide-react";
import type { Account } from "@/types/api";
import { api } from "@/api/client";
import { fmtIsoDateTime } from "@/lib/format";
import { useKiteOAuthGate } from "@/lib/useKiteOAuthGate";
import { KiteSwitchUserModal } from "@/components/KiteSwitchUserModal";
import { GlassModal } from "@/components/GlassModal";

interface Props {
  accounts: Account[];
  open: boolean;
  onClose: () => void;
  onDataChanged: () => void;
}

/**
 * Kite Connect: connect / re-login, sync holdings, disconnect. (No file upload.)
 */
export function KiteDialog({ accounts, open, onClose, onDataChanged }: Props) {
  const [accountId, setAccountId] = useState<number | null>(null);
  const [kiteMsg, setKiteMsg] = useState<string | null>(null);
  const [kiteBusy, setKiteBusy] = useState(false);
  const [acctDropOpen, setAcctDropOpen] = useState(false);
  const acctDropRef = useRef<HTMLDivElement>(null);
  const { data: kiteStatus } = useQuery({
    queryKey: ["kiteStatus"],
    queryFn: api.kiteStatus,
    enabled: open,
  });
  const { requestLogin, cancelLogin, confirmLogin, switchPending } =
    useKiteOAuthGate(accounts);

  useEffect(() => {
    if (open && accounts.length > 0 && accountId === null) {
      setAccountId(accounts[0].id);
    }
  }, [open, accounts, accountId]);

  useEffect(() => {
    function onDoc(e: MouseEvent) {
      if (acctDropRef.current && !acctDropRef.current.contains(e.target as Node)) {
        setAcctDropOpen(false);
      }
    }
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  if (!open) return null;

  const selected = accounts.find((a) => a.id === accountId) ?? null;

  function onKiteConnect() {
    if (!accountId) return;
    if (!selected?.kite_app_ready) {
      setKiteMsg(
        "No Kite app is configured. Set KITE_API_KEY + KITE_API_SECRET in the server .env, or add this account again with a key+secret from developers.kite.trade (same redirect URL in that app as your backend /api/kite/callback)."
      );
      return;
    }
    setKiteMsg("Opening Zerodha login…");
    requestLogin(accountId, selected?.name);
  }

  async function onKiteSync() {
    if (!accountId) return;
    if (!selected?.kite_connected) {
      setKiteMsg("Connect Kite for this account first.");
      return;
    }
    setKiteBusy(true);
    setKiteMsg(null);
    try {
      const r = await api.kiteSync(accountId);
      setKiteMsg(
        `Synced: ${r.holdings_replaced} holdings, +${r.trades_inserted} today’s trades (${r.trades_skipped} skipped).`
      );
      onDataChanged();
    } catch (e: unknown) {
      setKiteMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setKiteBusy(false);
    }
  }

  async function onKiteDisconnect() {
    if (!accountId) return;
    if (!selected?.kite_connected) return;
    setKiteBusy(true);
    setKiteMsg(null);
    try {
      await api.kiteDisconnect(accountId);
      setKiteMsg("Kite session disconnected for this account.");
      onDataChanged();
    } catch (e: unknown) {
      setKiteMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setKiteBusy(false);
    }
  }

  return (
    <>
      <GlassModal
        open={open}
        onClose={onClose}
        panelClassName="max-w-md p-5"
        labelledBy="kite-dialog-title"
      >
        <button
          type="button"
          onClick={onClose}
          className="absolute top-3 right-3 text-muted hover:text-fg"
          aria-label="Close"
        >
          <X size={18} />
        </button>
        <div className="flex items-center gap-2">
          <Link2 size={18} className="text-brand" />
          <h3 id="kite-dialog-title" className="text-lg font-semibold">
            Zerodha (Kite Connect)
          </h3>
        </div>
        <p className="text-xs text-muted mt-1">
          Link a portfolio account, then pull holdings and today&apos;s trades
          from Kite. The server can auto-sync periodically on weekdays
          (default every 1 minute during market hours) while your session is
          valid. Zerodha may require
          re-login after the next session (~6:00 am).
        </p>

        <div className="mt-4 space-y-3">
          <div>
            <label className="kpi-label">Account</label>
            <div className="relative mt-1" ref={acctDropRef}>
              {/* Trigger button styled like input-base */}
              <button
                type="button"
                className="input-base w-full flex items-center justify-between gap-2 py-2 text-left"
                onClick={() => setAcctDropOpen((v) => !v)}
                disabled={accounts.length === 0}
              >
                <span className={selected ? "text-fg" : "text-muted"}>
                  {accounts.length === 0
                    ? "No accounts. Add one in Account menu."
                    : (selected?.name ?? "Select account")}
                </span>
                <ChevronDown
                  size={14}
                  className="text-muted shrink-0 transition-transform duration-150"
                  style={{ transform: acctDropOpen ? "rotate(180deg)" : "rotate(0deg)" }}
                />
              </button>

              {/* Dropdown */}
              {acctDropOpen && accounts.length > 0 && (
                <div className="absolute left-0 right-0 top-[calc(100%+6px)] z-50 rounded-xl py-1 glass-popover dropdown-open">
                  {accounts.map((a) => (
                    <div className="px-1" key={a.id}>
                      <button
                        type="button"
                        className="w-full flex items-center gap-2 px-3 py-2 text-sm rounded-lg transition-colors text-left"
                        style={
                          a.id === accountId
                            ? {
                                background: "rgba(var(--brand-rgb)/0.12)",
                                boxShadow: "inset 0 1px 0 rgba(var(--brand-rgb)/0.15)",
                                color: "var(--brand)",
                                fontWeight: 600,
                              }
                            : undefined
                        }
                        onMouseEnter={(e) => {
                          if (a.id !== accountId)
                            (e.currentTarget as HTMLButtonElement).style.background = "rgba(var(--brand-rgb)/0.07)";
                        }}
                        onMouseLeave={(e) => {
                          if (a.id !== accountId)
                            (e.currentTarget as HTMLButtonElement).style.background = "";
                        }}
                        onClick={() => {
                          setAccountId(a.id);
                          setAcctDropOpen(false);
                        }}
                      >
                        {a.id === accountId ? (
                          <Check size={13} className="shrink-0" />
                        ) : (
                          <span className="w-[13px] shrink-0" />
                        )}
                        {a.name}
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>

        <div className="mt-3 rounded-md border border-line bg-subtle/40 p-3 text-sm">
          {selected && !selected.kite_app_ready ? (
            <p className="text-xs text-muted">
              Add a <strong className="text-fg/90 font-medium">Kite</strong> app: use{" "}
              <strong className="text-fg/90">Account → Add account</strong> and
              paste API key+secret, or set{" "}
              <code className="text-fg/80">KITE_API_KEY</code> and{" "}
              <code className="text-fg/80">KITE_API_SECRET</code> in the server{" "}
              <code className="text-fg/80">.env</code> (app from{" "}
              <a
                href="https://developers.kite.trade/"
                target="_blank"
                rel="noreferrer"
                className="text-brand hover:underline"
              >
                developers.kite.trade
              </a>
              ; redirect = backend <code className="text-fg/80">/api/kite/callback</code>
              ). Callback URL: {kiteStatus?.callback_url ?? "—"}.
            </p>
          ) : selected && selected.kite_app_ready && !selected.kite_connected ? (
            <p className="text-xs text-muted">
              Log in to Zerodha to link this account. The Kite app&apos;s redirect
              must match the backend (see <code className="text-fg/80">KITE_REDIRECT_URL</code>).
            </p>
          ) : selected && selected.kite_app_ready && selected.kite_connected ? (
            <div className="space-y-2 text-xs text-muted">
              {selected.kite_session_status === "expired" ? (
                <p className="flex items-start gap-1.5 text-amber-600 dark:text-amber-400">
                  <AlertTriangle size={14} className="shrink-0 mt-0.5" />
                  <span>
                    Kite session looks expired. Use <strong>Connect / re-login</strong>, then{" "}
                    <strong>Sync from Kite</strong>.
                  </span>
                </p>
              ) : null}
              <p>
                Connected as {selected.kite_user_id ?? "Kite"}.
                {fmtIsoDateTime(selected.kite_last_sync_at) ? (
                  <>
                    {" "}
                    Last successful sync:{" "}
                    <span className="text-fg/80">{fmtIsoDateTime(selected.kite_last_sync_at)}</span>
                    .
                  </>
                ) : (
                  <> No sync completed yet — run Sync from Kite.</>
                )}
              </p>
            </div>
          ) : null}
          <div className="mt-2 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={onKiteConnect}
              disabled={!accountId || !selected?.kite_app_ready}
              className="btn border border-line-strong text-fg/80 hover:bg-hover text-xs"
            >
              <Link2 size={14} /> Connect / re-login
            </button>
            <button
              type="button"
              onClick={onKiteSync}
              disabled={!accountId || !selected?.kite_connected || kiteBusy}
              className="btn bg-brand/90 text-on-brand hover:bg-brand text-xs"
            >
              <RefreshCw
                size={14}
                className={kiteBusy ? "animate-spin" : ""}
              />
              Sync from Kite
            </button>
            {selected?.kite_connected ? (
              <button
                type="button"
                onClick={onKiteDisconnect}
                disabled={kiteBusy}
                className="btn-ghost text-xs text-muted"
              >
                <Unplug size={14} /> Disconnect
              </button>
            ) : null}
          </div>
          {kiteMsg ? (
            <p className="text-xs text-muted mt-2 whitespace-pre-wrap">
              {kiteMsg}
            </p>
          ) : null}
        </div>

        <div className="flex justify-end gap-2 pt-4">
          <button onClick={onClose} className="btn-ghost" type="button">
            Close
          </button>
        </div>
      </GlassModal>

      <KiteSwitchUserModal
        open={switchPending != null}
        targetAccountName={switchPending?.accountName ?? ""}
        linkedAccounts={switchPending?.linked ?? []}
        onCancel={cancelLogin}
        onContinue={confirmLogin}
      />
    </>
  );
}
