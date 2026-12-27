import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import clsx from "clsx";
import {
  GLASS_POPOVER_DEFAULT_W,
  GLASS_POPOVER_GAP,
  glassPopoverTheme,
} from "@/lib/glassPopoverTheme";

export type GlassPopoverPlacement = {
  placement: "above" | "below";
  top?: number;
  bottom?: number;
  left: number;
  caretLeft: number;
  /** Effective width, clamped to the viewport. */
  width: number;
  /** Max card height so it fits on-screen. */
  maxHeight: number;
};

export function computeGlassPopoverPlacement(
  anchor: DOMRect,
  width: number,
  gap = GLASS_POPOVER_GAP
): GlassPopoverPlacement {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  width = Math.max(200, Math.min(width, vw - 24));
  const spaceAbove = anchor.top;
  const spaceBelow = vh - anchor.bottom;
  const placement = spaceAbove >= spaceBelow ? "above" : "below";
  const anchorCentreX = anchor.left + anchor.width / 2;
  const left = Math.max(12, Math.min(anchorCentreX - width / 2, vw - width - 12));
  const caretLeft = Math.min(Math.max(18, anchorCentreX - left), width - 18);

  if (placement === "above") {
    return {
      placement,
      bottom: vh - anchor.top + gap,
      left,
      caretLeft,
      width,
      maxHeight: Math.max(160, anchor.top - gap - 12),
    };
  }
  return {
    placement,
    top: anchor.bottom + gap,
    left,
    caretLeft,
    width,
    maxHeight: Math.max(160, vh - anchor.bottom - gap - 12),
  };
}

interface Props {
  children: ReactNode;
  content: ReactNode;
  width?: number;
  className?: string;
  anchorClassName?: string;
  disabled?: boolean;
  /** Show a pointer caret toward the anchor. */
  showCaret?: boolean;
  /** Tap to pin on touch devices; set false when anchor has its own click action. */
  touchToggle?: boolean;
}

export function GlassPopover({
  children,
  content,
  width = GLASS_POPOVER_DEFAULT_W,
  className,
  anchorClassName,
  disabled = false,
  showCaret = true,
  touchToggle = true,
}: Props) {
  const anchorRef = useRef<HTMLDivElement>(null);
  const popRef = useRef<HTMLDivElement>(null);
  const closeTimerRef = useRef<number | null>(null);
  const [visible, setVisible] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [pos, setPos] = useState<GlassPopoverPlacement>({
    placement: "above",
    bottom: 0,
    left: 0,
    caretLeft: width / 2,
    width,
    maxHeight: 400,
  });

  const open = !disabled && (visible || pinned);
  const T = glassPopoverTheme();

  function cancelClose() {
    if (closeTimerRef.current != null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }

  function reposition() {
    const el = anchorRef.current;
    if (!el) return;
    setPos(computeGlassPopoverPlacement(el.getBoundingClientRect(), width));
  }

  function show() {
    if (disabled) return;
    cancelClose();
    reposition();
    setVisible(true);
  }

  function hide() {
    if (pinned) return;
    cancelClose();
    // Brief grace timer so desktop users can move into tall popovers to scroll them
    closeTimerRef.current = window.setTimeout(() => setVisible(false), 120);
  }

  useEffect(() => () => cancelClose(), []);

  function onAnchorClick(e: React.MouseEvent) {
    // Clicks inside the portaled popover bubble through React; ignore them.
    if (!anchorRef.current?.contains(e.target as Node)) return;
    if (!touchToggle || !window.matchMedia("(hover: none)").matches) return;
    e.stopPropagation();
    reposition();
    setPinned((p) => !p);
    setVisible(false);
  }

  useEffect(() => {
    if (!open) return;
    const dismiss = () => {
      setVisible(false);
      setPinned(false);
    };
    const onDoc = (e: MouseEvent) => {
      const t = e.target as Node;
      if (anchorRef.current?.contains(t) || popRef.current?.contains(t)) return;
      dismiss();
    };
    const onScroll = (e: Event) => {
      // Scrolling inside the (now height-capped) card must not close it.
      if (popRef.current && e.target instanceof Node && popRef.current.contains(e.target)) return;
      dismiss();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") dismiss();
    };
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", onScroll, { passive: true, capture: true });
    window.addEventListener("resize", dismiss, { passive: true });
    document.addEventListener("mousedown", onDoc);
    return () => {
      window.removeEventListener("scroll", onScroll, { capture: true });
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", dismiss);
      document.removeEventListener("mousedown", onDoc);
    };
  }, [open]);

  /* Mount portal only when open (zero idle backdrop-filter layers) and NEVER
     put an opacity/transform animation on a parent wrapper of `.glass-popover`
     (that creates a CSS Backdrop Root and breaks `backdrop-filter` sampling). */
  const shellStyle: CSSProperties = {
    position: "fixed",
    top: pos.top,
    bottom: pos.bottom,
    left: pos.left,
    width: pos.width,
    zIndex: 9999,
    pointerEvents: "auto",
  };

  const popover = open
    ? createPortal(
        <div
          ref={popRef}
          role="tooltip"
          style={shellStyle}
          className={className}
          onMouseEnter={cancelClose}
          onMouseLeave={hide}
        >
          <div
            className="glass-popover"
            style={{
              borderRadius: 18,
              overflow: "hidden",
            }}
          >
            <div
              style={{
                overflowX: "hidden",
                overflowY: "auto",
                maxHeight: `min(calc(100dvh - 24px), ${pos.maxHeight}px)`,
              }}
            >
              {content}
            </div>
          </div>
          {showCaret ? (
            <div
              aria-hidden
              style={{
                position: "absolute",
                left: pos.caretLeft,
                transform: "translateX(-50%) rotate(45deg)",
                width: 12,
                height: 12,
                background: T.caretBg,
                backdropFilter: "var(--glass-pop-filter)",
                WebkitBackdropFilter: "var(--glass-pop-filter)",
                ...(pos.placement === "above"
                  ? {
                      bottom: -6,
                      borderBottomRightRadius: 3,
                      borderBottom: `1px solid ${T.caretBorder}`,
                      borderRight: `1px solid ${T.caretBorder}`,
                      boxShadow: "0.5px 0.5px 0 var(--glass-pop-caret-ring)",
                    }
                  : {
                      top: -6,
                      borderTopLeftRadius: 3,
                      borderTop: `1px solid ${T.caretBorder}`,
                      borderLeft: `1px solid ${T.caretBorder}`,
                      boxShadow: "-0.5px -0.5px 0 var(--glass-pop-caret-ring)",
                    }),
              }}
            />
          ) : null}
        </div>,
        document.body
      )
    : null;

  return (
    <div
      ref={anchorRef}
      className={clsx("relative w-full min-w-0", anchorClassName)}
      onMouseEnter={show}
      onMouseLeave={hide}
      onClick={onAnchorClick}
    >
      {children}
      {popover}
    </div>
  );
}

/** Mini tile row inside a glass popover (Control Center module style). */
export function GlassPopoverMiniTile({
  label,
  value,
  theme,
}: {
  label: string;
  value: ReactNode;
  theme: ReturnType<typeof glassPopoverTheme>;
}) {
  return (
    <div
      className="rounded-xl px-3 py-2 min-w-0"
      style={theme.miniTile}
    >
      <div
        className="text-[10px] font-semibold uppercase tracking-wider truncate"
        style={{ color: theme.muted }}
      >
        {label}
      </div>
      <div
        className="text-sm font-semibold tabular-nums mt-0.5 truncate"
        style={{ color: theme.heading }}
      >
        {value}
      </div>
    </div>
  );
}
