/**
 * NoteEditorModal — macOS-style note editor built on GlassModal.
 *
 * Keyboard:
 *   ⌘/Ctrl + Enter  → save & close
 *   Esc             → cancel & close
 */

import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { GlassModal } from "@/components/GlassModal";

type Props = {
  open: boolean;
  symbol: string;
  initialValue: string;
  onSave: (value: string) => void;
  onClose: () => void;
  /** Optional anchor element (preserved for caller compatibility). */
  anchorEl?: HTMLElement | null;
};

export function NoteEditorModal({
  open,
  symbol,
  initialValue,
  onSave,
  onClose,
}: Props) {
  const [value, setValue] = useState(initialValue);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // Sync the value with the prop whenever the modal opens for a new note.
  useEffect(() => {
    if (open) {
      setValue(initialValue);
    }
  }, [open, initialValue]);

  // Focus and select the textarea once the modal opens.
  useEffect(() => {
    if (!open) return;
    const raf = requestAnimationFrame(() => {
      textareaRef.current?.focus();
      textareaRef.current?.select();
    });
    return () => cancelAnimationFrame(raf);
  }, [open]);

  function handleSave() {
    onSave(value.trim());
    onClose();
  }

  function handleCancel() {
    onClose();
  }

  return (
    <GlassModal
      open={open}
      onClose={handleCancel}
      zIndexClass="z-[220]"
      panelClassName="max-w-[min(560px,92vw)] text-fg"
      ariaLabel={`Edit note for ${symbol}`}
    >
      <div
        className="flex items-start justify-between gap-3 px-5 py-4"
        style={{ borderBottom: "1px solid var(--glass-border-b)" }}
      >
        <div>
          <div className="text-[10px] uppercase tracking-[0.18em] text-muted">
            Watchlist note
          </div>
          <div className="text-base font-semibold tracking-tight mt-0.5">
            {symbol}
          </div>
        </div>
        <button
          type="button"
          onClick={handleCancel}
          className="rounded-md p-1.5 text-muted hover:bg-hover hover:text-fg"
          aria-label="Close"
        >
          <X size={16} />
        </button>
      </div>

      <div className="px-5 py-4">
        <label className="block text-xs text-muted mb-2">
          Add or edit your note for this symbol. Saved locally with the
          watchlist.
        </label>
        <textarea
          ref={textareaRef}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.preventDefault();
              handleCancel();
            }
            if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
              e.preventDefault();
              handleSave();
            }
          }}
          rows={5}
          placeholder="e.g. buy below 1480 / wait for delivery confirmation / quarterly results due 28 Jan"
          className="input-base w-full resize-none px-3 py-2.5 text-sm leading-relaxed"
        />
        <div className="mt-2 flex items-center justify-between text-[11px] text-muted">
          <span>
            {value.length} character{value.length === 1 ? "" : "s"}
          </span>
          <span>
            <kbd className="rounded border border-line bg-subtle px-1 py-0.5">⌘</kbd>{" "}
            <kbd className="rounded border border-line bg-subtle px-1 py-0.5">↵</kbd>{" "}
            save · <kbd className="rounded border border-line bg-subtle px-1 py-0.5">Esc</kbd>{" "}
            cancel
          </span>
        </div>
      </div>

      <div
        className="flex justify-end gap-2 px-5 py-3"
        style={{ borderTop: "1px solid var(--glass-border-b)" }}
      >
        <button type="button" onClick={handleCancel} className="btn-ghost">
          Cancel
        </button>
        <button type="button" onClick={handleSave} className="btn-primary">
          Done
        </button>
      </div>
    </GlassModal>
  );
}
