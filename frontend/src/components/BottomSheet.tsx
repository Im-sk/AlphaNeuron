import { useEffect, useRef, type CSSProperties, type ReactNode } from "react";
import { createPortal } from "react-dom";

interface Props {
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  /** Optional surface style override (defaults to .glass-modal). */
  surfaceStyle?: CSSProperties;
  /** Drag-handle colour. */
  handleColor?: string;
  label?: string;
}

/** Above popovers (9999) and GlassModal (z-200). */
const SHEET_Z = 10000;

export function BottomSheet({
  open,
  onClose,
  children,
  surfaceStyle,
  handleColor = "rgba(128,128,128,0.45)",
  label = "Details",
}: Props) {
  const panelRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCloseRef.current();
    };
    document.addEventListener("keydown", onKey);
    const prevFocus = document.activeElement as HTMLElement | null;
    panelRef.current?.focus({ preventScroll: true });
    return () => {
      document.body.style.overflow = prevOverflow;
      document.removeEventListener("keydown", onKey);
      prevFocus?.focus?.({ preventScroll: true });
    };
  }, [open]);

  return createPortal(
    <div
      aria-hidden={!open}
      style={{
        position: "fixed",
        inset: 0,
        zIndex: SHEET_Z,
        pointerEvents: open ? "auto" : "none",
      }}
    >
      {/* Backdrop */}
      <div
        className="glass-scrim"
        onClick={onClose}
        style={{
          position: "absolute",
          inset: 0,
          opacity: open ? 1 : 0,
          transition: "opacity 200ms ease",
        }}
      />
      {/* Panel */}
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        tabIndex={-1}
        className="glass-modal rounded-t-2xl rounded-b-none"
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          bottom: 0,
          maxHeight: "80dvh",
          display: "flex",
          flexDirection: "column",
          borderBottom: "none",
          overflow: "hidden",
          outline: "none",
          transform: open ? "translateY(0)" : "translateY(100%)",
          transition: "transform 240ms cubic-bezier(0.16,1,0.3,1)",
          ...surfaceStyle,
        }}
      >
        <button
          type="button"
          aria-label="Close"
          onClick={onClose}
          style={{
            flexShrink: 0,
            display: "flex",
            justifyContent: "center",
            padding: "10px 0 8px",
            background: "transparent",
            border: "none",
            cursor: "pointer",
          }}
        >
          <span style={{ width: 40, height: 4, borderRadius: 999, background: handleColor }} />
        </button>
        <div style={{ overflowY: "auto", overscrollBehavior: "contain", minHeight: 0, flex: 1 }}>
          {children}
        </div>
      </div>
    </div>,
    document.body
  );
}
