/**
 * Full-viewport modal shell — portals to document.body so parent overflow/transform
 * cannot clip or misposition the panel.
 */

import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import clsx from "clsx";

const openModalStack: symbol[] = [];
let savedBodyOverflow: string | null = null;
let savedBodyPaddingRight: string | null = null;

type Props = {
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  /** Panel width / layout classes (positioning handled here). */
  panelClassName?: string;
  /** aria-labelledby target id */
  labelledBy?: string;
  /** aria-label fallback when labelledBy is not set */
  ariaLabel?: string;
  /** When true (default), the panel scrolls vertically; when false, uses flex-col overflow-hidden for sticky headers + scrolling bodies. */
  scrollable?: boolean;
  /** Tailwind z-index class for the backdrop overlay (defaults to z-[200]). */
  zIndexClass?: string;
};

export function GlassModal({
  open,
  onClose,
  children,
  panelClassName,
  labelledBy,
  ariaLabel,
  scrollable = true,
  zIndexClass = "z-[200]",
}: Props) {
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    const id = Symbol("glass-modal");
    if (openModalStack.length === 0) {
      savedBodyOverflow = document.body.style.overflow;
      savedBodyPaddingRight = document.body.style.paddingRight;
      const scrollbarW = window.innerWidth - document.documentElement.clientWidth;
      if (scrollbarW > 0) {
        document.body.style.paddingRight = `${scrollbarW}px`;
      }
      document.body.style.overflow = "hidden";
    }
    openModalStack.push(id);

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && openModalStack[openModalStack.length - 1] === id) {
        onCloseRef.current();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      const idx = openModalStack.lastIndexOf(id);
      if (idx !== -1) openModalStack.splice(idx, 1);
      if (openModalStack.length === 0 && savedBodyOverflow !== null) {
        document.body.style.overflow = savedBodyOverflow;
        document.body.style.paddingRight = savedBodyPaddingRight ?? "";
        savedBodyOverflow = null;
        savedBodyPaddingRight = null;
      }
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  if (!open) return null;

  return createPortal(
    <div
      className={clsx(
        "fixed inset-0 flex items-center justify-center p-4 sm:p-6 glass-scrim",
        zIndexClass
      )}
      onMouseDown={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={labelledBy}
        aria-label={labelledBy ? undefined : ariaLabel}
        className={clsx(
          "relative w-full max-h-[min(90dvh,900px)] min-h-0 overscroll-contain rounded-2xl glass-modal modal-enter",
          scrollable ? "overflow-y-auto" : "flex flex-col overflow-hidden",
          panelClassName
        )}
        onMouseDown={(e) => e.stopPropagation()}
      >
        {children}
      </div>
    </div>,
    document.body
  );
}
