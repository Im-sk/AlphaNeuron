import { useCallback, useState } from "react";
import type { Account } from "@/types/api";
import { beginKiteLogin, needsKiteSwitchPrompt } from "@/lib/kiteLogin";

type Pending = {
  accountId: number;
  accountName: string;
  linked: Account[];
};

/** Gate Kite OAuth with a switch-user prompt when another Zerodha login is already linked. */
export function useKiteOAuthGate(accounts: Account[]) {
  const [pending, setPending] = useState<Pending | null>(null);

  const requestLogin = useCallback(
    (accountId: number, accountName?: string) => {
      const linked = needsKiteSwitchPrompt(accountId, accounts);
      if (linked.length === 0) {
        beginKiteLogin(accountId);
        return;
      }
      const target = accounts.find((a) => a.id === accountId);
      setPending({
        accountId,
        accountName: accountName ?? target?.name ?? "this account",
        linked,
      });
    },
    [accounts]
  );

  const cancelLogin = useCallback(() => setPending(null), []);

  const confirmLogin = useCallback(() => {
    if (!pending) return;
    beginKiteLogin(pending.accountId);
    setPending(null);
  }, [pending]);

  return {
    requestLogin,
    cancelLogin,
    confirmLogin,
    switchPending: pending,
  };
}
