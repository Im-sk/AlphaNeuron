import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { createPortal } from "react-dom";
import clsx from "clsx";
import { Check, ChevronDown, Plus, Trash2 } from "lucide-react";
import type { Account } from "@/types/api";
import { fmtIsoDateTime } from "@/lib/format";

interface Props {
  accounts: Account[];
  selection: string; // "all" | comma-separated ids
  onSelectionChange: (s: string) => void;
  onOpenAddAccount: () => void;
  onDelete: (id: number) => void;
}

function parseSelection(sel: string): Set<number> | "all" {
  if (sel === "all") return "all";
  const s = new Set<number>();
  sel.split(",").forEach((p) => {
    const n = parseInt(p.trim(), 10);
    if (!Number.isNaN(n)) s.add(n);
  });
  return s;
}

function labelFor(sel: string, accounts: Account[]): string {
  const p = parseSelection(sel);
  if (p === "all") return `All (${accounts.length})`;
  if (p.size === 0) return "None";
  if (p.size === 1) {
    const id = [...p][0];
    return accounts.find((a) => a.id === id)?.name ?? `#${id}`;
  }
  return `${p.size} accounts`;
}

function KiteAccountDot({ account: a }: { account: Account }) {
  let dot = "rounded-full w-2 h-2 shrink-0 ";
  let tip = "";
  if (!a.kite_connected) {
    dot += "bg-muted ring-1 ring-line";
    tip = "Kite not linked for this account";
  } else if (a.kite_session_status === "expired") {
    dot += "bg-amber-500";
    tip = "Kite session expired — open Kite → Connect / re-login";
  } else if (!a.kite_last_sync_at) {
    dot += "bg-amber-400";
    tip = "Linked — run Sync from Kite to load holdings";
  } else if (a.kite_session_status === "active") {
    dot += "bg-emerald-500";
    const when = fmtIsoDateTime(a.kite_last_sync_at);
    tip = when ? `Kite OK · last sync ${when}` : "Kite OK";
  } else {
    dot += "bg-sky-500";
    tip = "Kite linked";
  }
  return (
    <span
      className={dot}
      title={tip}
      aria-label={tip}
    />
  );
}

export function AccountSwitcher({
  accounts,
  selection,
  onSelectionChange,
  onOpenAddAccount,
  onDelete,
}: Props) {
  const [open, setOpen] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const [menuStyle, setMenuStyle] = useState<CSSProperties | null>(null);

  const updatePosition = useCallback(() => {
    const btn = buttonRef.current;
    if (!btn) return;
    const rect = btn.getBoundingClientRect();
    const top = rect.bottom + 8;
    const left = Math.max(12, Math.min(rect.right - 288, window.innerWidth - 300));
    setMenuStyle({ top, left });
  }, []);

  useLayoutEffect(() => {
    if (!open) {
      setMenuStyle(null);
      return;
    }
    updatePosition();
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, { passive: true });
    return () => {
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition);
    };
  }, [open, updatePosition]);

  useEffect(() => {
    if (!open) return;
    function onDoc(e: MouseEvent) {
      const target = e.target as Node;
      if (buttonRef.current?.contains(target)) return;
      if (menuRef.current?.contains(target)) return;
      setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const sel = parseSelection(selection);

  function toggle(id: number) {
    if (sel === "all") {
      const nextIds = accounts.filter((a) => a.id !== id).map((a) => a.id);
      onSelectionChange(nextIds.length ? nextIds.join(",") : "all");
      return;
    }
    const s = new Set(sel);
    if (s.has(id)) s.delete(id);
    else s.add(id);
    if (s.size === 0 || s.size === accounts.length) {
      onSelectionChange("all");
    } else {
      onSelectionChange([...s].join(","));
    }
  }

  return (
    <div className="relative">
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-haspopup="menu"
        className="btn-ghost"
      >
        <span className="text-muted">Account:</span>
        <span className="text-fg font-medium">{labelFor(selection, accounts)}</span>
        <ChevronDown size={14} />
      </button>

      {open && menuStyle && typeof document !== "undefined"
        ? createPortal(
            <div
              ref={menuRef}
              data-account-switcher-menu="true"
              style={menuStyle}
              className="fixed w-72 max-w-[calc(100vw-24px)] p-1.5 z-[160] glass-menu dropdown-open"
            >
              <button
                type="button"
                onClick={() => onSelectionChange("all")}
                className={clsx(
                  "w-full text-left px-2 py-1.5 rounded-lg text-sm flex items-center gap-2 transition-colors",
                  sel === "all"
                    ? "bg-brand/[0.12] text-brand font-semibold shadow-[inset_0_1px_0_rgb(var(--brand-rgb)/0.16)]"
                    : "text-fg/90 hover:bg-hover"
                )}
              >
                {sel === "all" ? <Check size={14} /> : <span className="w-3.5" />}
                <span>All accounts (combined)</span>
              </button>
              <div className="h-px bg-line my-1" />
              <div className="max-h-60 overflow-auto">
                {accounts.length === 0 ? (
                  <div className="text-xs text-muted px-2 py-2">
                    No accounts yet. Add one from the button below.
                  </div>
                ) : (
                  accounts.map((a) => {
                    const checked = sel === "all" || (sel as Set<number>).has(a.id);
                    return (
                      <div
                        key={a.id}
                        className={clsx(
                          "flex items-center justify-between group px-2 py-1.5 rounded-lg transition-colors",
                          checked ? "bg-brand/[0.08] hover:bg-brand/[0.12]" : "hover:bg-hover"
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => toggle(a.id)}
                          className="flex-1 text-left flex items-center gap-2 text-sm"
                        >
                          {checked ? <Check size={14} className="text-brand" /> : <span className="w-3.5" />}
                          <KiteAccountDot account={a} />
                          <span>{a.name}</span>
                          <span className="text-xs text-muted ml-auto">
                            {a.holdings_count}h · {a.trades_count}t
                          </span>
                        </button>
                        <button
                          type="button"
                          onClick={() => onDelete(a.id)}
                          className="opacity-0 group-hover:opacity-100 text-muted hover:text-neg ml-2"
                          title="Delete account"
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    );
                  })
                )}
              </div>
              <div className="h-px bg-line my-1" />
              <button
                type="button"
                data-close-profile-menu="true"
                className="w-full text-left px-2 py-2 rounded-lg text-sm flex items-center gap-2 text-brand hover:bg-hover font-medium transition-colors"
                onClick={() => {
                  onOpenAddAccount();
                  setOpen(false);
                }}
              >
                <Plus size={14} /> Add account…
              </button>
            </div>,
            document.body
          )
        : null}
    </div>
  );
}
