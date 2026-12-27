/**
 * SegmentedControl — Apple iOS 26 / macOS Tahoe Expanding Liquid Glass Droplet Tabs.
 *
 * Physics & interaction model:
 * - On tab switch (or press-and-hold): the active pill LIFTS & EXPANDS beyond
 *   the track bounds (+14px wide, +10px tall) into a clear refractive Liquid Glass
 *   droplet with Fresnel specular + subtle prismatic rim highlights.
 * - Dual-edge damped springs (leading edge snappy, trailing edge silky) pour
 *   the glass droplet organically across intermediate tabs at 60/120fps.
 * - Labels passing underneath the expanded lens gently magnify (1.06×) and
 *   refract along the curved rim via an SVG `feDisplacementMap` filter (zero
 *   distortion at rest).
 * - Press & drag on the active pill to scrub across tabs with iOS rubber-band
 *   overdrag; release to snap & settle cleanly onto the hovered tab.
 */

import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type {
  CSSProperties,
  KeyboardEvent,
  PointerEvent as ReactPointerEvent,
  ReactNode,
} from "react";
import clsx from "clsx";
import {
  getLensDisplacementDataUri,
  rubberBand,
  stepSpring,
  supportsSvgBackdropRefraction,
  type SpringState,
} from "@/lib/liquidGlassLens";

export type SegmentedOption<T extends string> = {
  value: T;
  label: string;
  icon?: ReactNode;
  /** Optional trailing element (e.g. dropdown chevron) rendered after the label. */
  trailing?: ReactNode;
  title?: string;
  ariaHasPopup?: "menu" | "listbox";
  ariaExpanded?: boolean;
  onDoubleClick?: () => void;
};

type Props<T extends string> = {
  value: T | null;
  onChange: (value: T) => void;
  /** Called on every tab click (even when clicking the already-active tab) with the button's DOMRect. */
  onTabClick?: (value: T, rect: DOMRect) => void;
  options: SegmentedOption<T>[];
  /** md = primary app nav; sm = compact (e.g. Portfolio / modal / Updates tabs). */
  size?: "sm" | "md";
  /** Stretch across 100% of container width with equal dynamic tab distribution. */
  fullWidth?: boolean;
  className?: string;
  /** Accessible label for the group. */
  "aria-label"?: string;
};

type HoverThumbState = {
  x: number;
  width: number;
  visible: boolean;
};

type OverflowState = {
  left: boolean;
  right: boolean;
};

type TabBox = { left: number; right: number; width: number; height: number; center: number };

const LEAD_K = 460;
const LEAD_C = 28;
const TRAIL_K = 285;
const TRAIL_C = 23;
const LIFT_K = 360;
const LIFT_C = 26;

export function SegmentedControl<T extends string>({
  value,
  onChange,
  onTabClick,
  options,
  size = "md",
  fullWidth = false,
  className,
  "aria-label": ariaLabel = "View",
}: Props<T>) {
  const uid = useId().replace(/:/g, "");
  const filterId = `lg-lens-${uid}`;

  const trackRef = useRef<HTMLDivElement>(null);
  const dropletRef = useRef<HTMLSpanElement>(null);
  const feDispRef = useRef<SVGFEDisplacementMapElement>(null);
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const labelRefs = useRef<Array<HTMLSpanElement | null>>([]);

  const [overflow, setOverflow] = useState<OverflowState>({
    left: false,
    right: false,
  });
  const [hoverThumb, setHoverThumb] = useState<HoverThumbState>({
    x: 0,
    width: 0,
    visible: false,
  });

  // Stable refs for 60/120fps rAF loop (zero React re-renders during motion)
  const boxesRef = useRef<TabBox[]>([]);
  const leftSpring = useRef<SpringState>({ value: 0, velocity: 0 });
  const rightSpring = useRef<SpringState>({ value: 0, velocity: 0 });
  const liftSpring = useRef<SpringState>({ value: 0, velocity: 0 });
  const targetIdxRef = useRef<number>(-1);
  const prevIdxRef = useRef<number>(-1);
  const initializedRef = useRef(false);
  const rafRef = useRef<number>(0);
  const lastFrameRef = useRef<number>(0);
  const pulseUntilRef = useRef<number>(0);

  // Drag-to-scrub state
  const dragRef = useRef<{
    pointerId: number;
    startX: number;
    grabOffset: number;
    dragging: boolean;
    pillWidth: number;
    currentCenter: number;
  } | null>(null);
  const suppressClickRef = useRef(false);

  const mapUri = useMemo(() => getLensDisplacementDataUri(), []);
  const canSvgRefract = useMemo(() => supportsSvgBackdropRefraction(), []);

  const activeIndex = useMemo(
    () => (value === null ? -1 : options.findIndex((o) => o.value === value)),
    [options, value]
  );

  const updateOverflow = useCallback(() => {
    const el = trackRef.current;
    if (!el) return;
    const hasOverflow = el.scrollWidth > el.clientWidth + 2;
    const left = hasOverflow && el.scrollLeft > 2;
    const right = hasOverflow && el.scrollLeft + el.clientWidth < el.scrollWidth - 2;
    setOverflow((prev) =>
      prev.left === left && prev.right === right ? prev : { left, right }
    );
  }, []);

  const readBoxes = useCallback((): TabBox[] => {
    const boxes: TabBox[] = [];
    for (let i = 0; i < options.length; i++) {
      const btn = tabRefs.current[i];
      if (!btn) {
        boxes.push({ left: 0, right: 0, width: 0, height: 0, center: 0 });
      } else {
        const left = btn.offsetLeft;
        const width = btn.offsetWidth;
        boxes.push({
          left,
          right: left + width,
          width,
          height: btn.offsetHeight,
          center: left + width / 2,
        });
      }
    }
    boxesRef.current = boxes;
    return boxes;
  }, [options.length]);

  const nearestTabIndex = useCallback((centerX: number): number => {
    const boxes = boxesRef.current;
    if (!boxes.length) return -1;
    let best = 0;
    let bestDist = Infinity;
    for (let i = 0; i < boxes.length; i++) {
      const d = Math.abs(boxes[i]!.center - centerX);
      if (d < bestDist) {
        bestDist = d;
        best = i;
      }
    }
    return best;
  }, []);

  const paintDroplet = useCallback(
    (l: number, r: number, lift: number) => {
      const el = dropletRef.current;
      if (!el) return;
      const baseW = Math.max(0, r - l);
      if (baseW <= 0.5) {
        el.style.opacity = "0";
        return;
      }

      const clampedLift = Math.max(0, Math.min(1.25, lift));
      // Apple iOS 26 expansion: swells outward horizontally (+14px) and vertically (+10px)
      // breaking past the track edges into a clear liquid glass droplet while switching/dragging!
      const expandX = clampedLift * 7;
      const expandY = clampedLift * 5.5;
      const x = l - expandX;
      const w = baseW + expandX * 2;

      el.style.opacity = "1";
      el.style.width = `${w.toFixed(2)}px`;
      el.style.top = `${(-expandY).toFixed(2)}px`;
      el.style.bottom = `${(-expandY).toFixed(2)}px`;
      el.style.transform = `translate3d(${x.toFixed(2)}px, 0, 0)`;
      el.style.setProperty("--droplet-lift", clampedLift.toFixed(3));
      el.setAttribute("data-lifted", clampedLift > 0.08 ? "true" : "false");

      // Animate SVG displacement rim refraction scale strictly with lift (0 at rest!)
      if (feDispRef.current) {
        const scale = clampedLift > 0.02 ? clampedLift * 15 : 0;
        feDispRef.current.setAttribute("scale", scale.toFixed(2));
      }

      // Live optical label magnification under the traveling expanded glass lens
      const center = (l + r) / 2;
      const halfSpan = Math.max(24, w * 0.55);
      const boxes = boxesRef.current;
      for (let i = 0; i < boxes.length; i++) {
        const lbl = labelRefs.current[i];
        if (!lbl) continue;
        if (clampedLift <= 0.03) {
          lbl.style.transform = "";
        } else {
          const dist = Math.abs(boxes[i]!.center - center);
          const prox = Math.max(0, 1 - dist / halfSpan);
          const mag = 1 + prox * clampedLift * 0.068;
          lbl.style.transform = mag > 1.002 ? `scale(${mag.toFixed(4)})` : "";
        }
      }
    },
    []
  );

  const startLoop = useCallback(() => {
    if (rafRef.current) return;
    lastFrameRef.current = 0;

    const tick = (now: number) => {
      rafRef.current = 0;
      const dt = lastFrameRef.current
        ? Math.min(0.045, Math.max(0.001, (now - lastFrameRef.current) / 1000))
        : 1 / 60;
      lastFrameRef.current = now;

      const boxes = boxesRef.current;
      const drag = dragRef.current;
      const idx = targetIdxRef.current;

      if (idx < 0 || !boxes[idx]) {
        if (dropletRef.current) dropletRef.current.style.opacity = "0";
        return;
      }

      let goalL = boxes[idx]!.left;
      let goalR = boxes[idx]!.right;
      let goalLift = 0;

      if (drag?.dragging) {
        const minCenter = (boxes[0]?.center ?? 0);
        const maxCenter = (boxes[boxes.length - 1]?.center ?? minCenter);
        const c = rubberBand(drag.currentCenter, minCenter, maxCenter);
        const nearIdx = nearestTabIndex(c);
        const w = boxes[nearIdx]?.width || drag.pillWidth;
        goalL = c - w / 2;
        goalR = c + w / 2;
        goalLift = 1.0;

        // Snappier spring tracking finger/cursor during drag
        stepSpring(leftSpring.current, goalL, 620, 34, dt);
        stepSpring(rightSpring.current, goalR, 620, 34, dt);
        stepSpring(liftSpring.current, goalLift, LIFT_K, LIFT_C, dt);
      } else {
        const movingRight = goalL > leftSpring.current.value + 0.5;
        const movingLeft = goalL < leftSpring.current.value - 0.5;
        // Dual-edge liquid pour: leading edge snaps faster, trailing edge stretches behind!
        const kL = movingLeft ? LEAD_K : movingRight ? TRAIL_K : 380;
        const cL = movingLeft ? LEAD_C : movingRight ? TRAIL_C : 26;
        const kR = movingRight ? LEAD_K : movingLeft ? TRAIL_K : 380;
        const cR = movingRight ? LEAD_C : movingLeft ? TRAIL_C : 26;

        stepSpring(leftSpring.current, goalL, kL, cL, dt);
        stepSpring(rightSpring.current, goalR, kR, cR, dt);

        const speed = Math.max(
          Math.abs(leftSpring.current.velocity),
          Math.abs(rightSpring.current.velocity)
        );
        const dist = Math.max(
          Math.abs(goalL - leftSpring.current.value),
          Math.abs(goalR - rightSpring.current.value)
        );
        const inPulse = now < pulseUntilRef.current;
        // Stay lifted into the expanded liquid glass bubble while traveling / pulsing, then settle
        goalLift = inPulse || dist > 6 || speed > 55 ? 1.0 : 0;
        stepSpring(liftSpring.current, goalLift, LIFT_K, LIFT_C, dt);
      }

      paintDroplet(
        leftSpring.current.value,
        rightSpring.current.value,
        liftSpring.current.value
      );

      const settled =
        !drag?.dragging &&
        now >= pulseUntilRef.current &&
        Math.abs(goalL - leftSpring.current.value) < 0.2 &&
        Math.abs(goalR - rightSpring.current.value) < 0.2 &&
        Math.abs(leftSpring.current.velocity) < 1.5 &&
        Math.abs(rightSpring.current.velocity) < 1.5 &&
        liftSpring.current.value < 0.008 &&
        Math.abs(liftSpring.current.velocity) < 0.05;

      if (settled) {
        leftSpring.current.value = goalL;
        leftSpring.current.velocity = 0;
        rightSpring.current.value = goalR;
        rightSpring.current.velocity = 0;
        liftSpring.current.value = 0;
        liftSpring.current.velocity = 0;
        paintDroplet(goalL, goalR, 0);
        return;
      }

      rafRef.current = requestAnimationFrame(tick);
    };

    rafRef.current = requestAnimationFrame(tick);
  }, [nearestTabIndex, paintDroplet]);

  // Measure & trigger liquid droplet transition when active tab changes
  useLayoutEffect(() => {
    updateOverflow();
    const boxes = readBoxes();
    targetIdxRef.current = activeIndex;

    if (activeIndex < 0 || !boxes[activeIndex]) {
      initializedRef.current = false;
      prevIdxRef.current = -1;
      if (dropletRef.current) dropletRef.current.style.opacity = "0";
      return;
    }

    const box = boxes[activeIndex]!;
    // Ensure deep-linked / right-side active tabs scroll into view on narrow mobile screens
    const activeBtn = tabRefs.current[activeIndex];
    const track = trackRef.current;
    if (activeBtn && track && track.scrollWidth > track.clientWidth + 2) {
      activeBtn.scrollIntoView({ inline: "nearest", block: "nearest", behavior: "smooth" });
    }
    const reducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    if (!initializedRef.current || reducedMotion) {
      initializedRef.current = true;
      prevIdxRef.current = activeIndex;
      leftSpring.current = { value: box.left, velocity: 0 };
      rightSpring.current = { value: box.right, velocity: 0 };
      liftSpring.current = { value: 0, velocity: 0 };
      paintDroplet(box.left, box.right, 0);
      return;
    }

    if (prevIdxRef.current !== activeIndex) {
      prevIdxRef.current = activeIndex;
      // Trigger the iconic iOS 26 expand-lift pulse as the glass droplet launches
      pulseUntilRef.current = performance.now() + 145;
      liftSpring.current.velocity = Math.max(liftSpring.current.velocity, 5.5);
      startLoop();
    } else {
      leftSpring.current = { value: box.left, velocity: 0 };
      rightSpring.current = { value: box.right, velocity: 0 };
      paintDroplet(box.left, box.right, liftSpring.current.value);
    }
  }, [activeIndex, options.length, size, fullWidth, readBoxes, updateOverflow, paintDroplet, startLoop]);

  // Keep synced on resize without spurious lift animations
  useLayoutEffect(() => {
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      updateOverflow();
      const boxes = readBoxes();
      const idx = targetIdxRef.current;
      if (idx >= 0 && boxes[idx] && !rafRef.current && !dragRef.current?.dragging) {
        leftSpring.current = { value: boxes[idx]!.left, velocity: 0 };
        rightSpring.current = { value: boxes[idx]!.right, velocity: 0 };
        paintDroplet(boxes[idx]!.left, boxes[idx]!.right, 0);
      }
    });
    if (trackRef.current) ro.observe(trackRef.current);
    for (const btn of tabRefs.current) {
      if (btn) ro.observe(btn);
    }
    return () => ro.disconnect();
  }, [options.length, readBoxes, updateOverflow, paintDroplet]);

  useEffect(() => {
    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, []);

  // Drag-to-scrub pointer handlers on the track
  const onTrackPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || activeIndex < 0) return;
    const boxes = readBoxes();
    const activeBox = boxes[activeIndex];
    const track = trackRef.current;
    if (!activeBox || !track) return;

    const trackRect = track.getBoundingClientRect();
    const localX = e.clientX - trackRect.left + track.scrollLeft;
    // Allow dragging when pressing on the active pill
    if (localX < activeBox.left - 4 || localX > activeBox.right + 4) return;

    dragRef.current = {
      pointerId: e.pointerId,
      startX: e.clientX,
      grabOffset: localX - activeBox.center,
      dragging: false,
      pillWidth: activeBox.width,
      currentCenter: activeBox.center,
    };
  };

  const onTrackPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    const track = trackRef.current;
    if (!drag || !track || drag.pointerId !== e.pointerId) return;

    const dx = Math.abs(e.clientX - drag.startX);
    if (!drag.dragging && dx > 6) {
      drag.dragging = true;
      suppressClickRef.current = true;
      setHoverThumb((p) => (p.visible ? { ...p, visible: false } : p));
      try {
        track.setPointerCapture(e.pointerId);
      } catch {
        /* ignore */
      }
      startLoop();
    }

    if (drag.dragging) {
      const trackRect = track.getBoundingClientRect();
      const localX = e.clientX - trackRect.left + track.scrollLeft;
      drag.currentCenter = localX - drag.grabOffset;
      startLoop();
    }
  };

  const finishDrag = (e: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    const track = trackRef.current;
    if (!drag || drag.pointerId !== e.pointerId) return;
    const wasDragging = drag.dragging;
    const finalCenter = drag.currentCenter;
    dragRef.current = null;

    if (track) {
      try {
        if (track.hasPointerCapture(e.pointerId)) track.releasePointerCapture(e.pointerId);
      } catch {
        /* ignore */
      }
    }

    if (wasDragging) {
      const nearIdx = nearestTabIndex(finalCenter);
      const opt = options[nearIdx];
      if (opt && nearIdx !== activeIndex) {
        onChange(opt.value);
      } else {
        startLoop();
      }
      window.setTimeout(() => {
        suppressClickRef.current = false;
      }, 60);
    }
  };

  const fadeMaskStyle = useMemo<CSSProperties | undefined>(() => {
    if (!overflow.left && !overflow.right) return undefined;
    const gradient =
      overflow.left && overflow.right
        ? "linear-gradient(to right, transparent 0%, #000 26px, #000 calc(100% - 26px), transparent 100%)"
        : overflow.right
          ? "linear-gradient(to right, #000 0%, #000 calc(100% - 26px), transparent 100%)"
          : "linear-gradient(to right, transparent 0%, #000 26px, #000 100%)";
    return {
      maskImage: gradient,
      WebkitMaskImage: gradient,
    };
  }, [overflow.left, overflow.right]);

  const handleKeyDown = (e: KeyboardEvent<HTMLButtonElement>, idx: number) => {
    if (options.length === 0) return;
    let nextIdx: number | null = null;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % options.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + options.length) % options.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = options.length - 1;
    if (nextIdx === null) return;
    e.preventDefault();
    const nextOpt = options[nextIdx];
    if (nextOpt) {
      onChange(nextOpt.value);
      tabRefs.current[nextIdx]?.focus();
    }
  };

  const handleTabHover = (idx: number) => {
    if (dragRef.current?.dragging || idx === activeIndex) {
      setHoverThumb((prev) => (prev.visible ? { ...prev, visible: false } : prev));
      return;
    }
    const btn = tabRefs.current[idx];
    if (!btn) return;
    setHoverThumb({
      x: btn.offsetLeft,
      width: btn.offsetWidth,
      visible: true,
    });
  };

  const pad = size === "sm" ? "py-1.5 px-2.5 sm:px-3" : "py-1.5 px-3 sm:px-4";
  const text = size === "sm" ? "text-xs sm:text-sm" : "text-sm";
  const iconBox = size === "sm" ? "h-3.5 w-3.5" : "h-4 w-4";
  const hasHorizontalOverflow = overflow.left || overflow.right;

  return (
    <div
      className={clsx(
        "glass-island relative items-center rounded-full p-1 overflow-visible",
        fullWidth ? "flex w-full" : "inline-flex max-w-full",
        className
      )}
    >
      {/* Hidden SVG refraction filter (applied to expanding droplet in Chromium) */}
      {canSvgRefract && mapUri ? (
        <svg
          width={0}
          height={0}
          aria-hidden="true"
          className="pointer-events-none absolute"
          style={{ position: "absolute", width: 0, height: 0 }}
        >
          <defs>
            <filter
              id={filterId}
              x="-15%"
              y="-15%"
              width="130%"
              height="130%"
              colorInterpolationFilters="sRGB"
            >
              <feImage
                href={mapUri}
                preserveAspectRatio="none"
                result="lg-map"
              />
              <feDisplacementMap
                ref={feDispRef}
                in="SourceGraphic"
                in2="lg-map"
                scale="0"
                xChannelSelector="R"
                yChannelSelector="G"
              />
            </filter>
          </defs>
        </svg>
      ) : null}

      <div
        ref={trackRef}
        role="tablist"
        aria-label={ariaLabel}
        onScroll={updateOverflow}
        onPointerDown={onTrackPointerDown}
        onPointerMove={onTrackPointerMove}
        onPointerUp={finishDrag}
        onPointerCancel={finishDrag}
        onMouseLeave={() =>
          setHoverThumb((prev) => (prev.visible ? { ...prev, visible: false } : prev))
        }
        style={fadeMaskStyle}
        className={clsx(
          "relative flex w-full min-w-0 items-center gap-0.5 rounded-full select-none touch-pan-y",
          hasHorizontalOverflow
            ? "overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
            : "overflow-visible"
        )}
      >
        {/* Soft hover glass pill on inactive tabs */}
        <span
          aria-hidden
          className="glass-lens-hover pointer-events-none absolute top-0 bottom-0 left-0 rounded-full transition-[transform,width,opacity] duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none"
          style={{
            width: hoverThumb.width,
            opacity: hoverThumb.visible ? 1 : 0,
            transform: `translate3d(${hoverThumb.x}px, 0, 0)`,
          }}
        />

        {/* Apple iOS 26 Expanding Liquid Glass Droplet Lens (z-20 overlays labels slightly with clear optical refraction while lifted, z-0 at rest!) */}
        <span
          ref={dropletRef}
          aria-hidden
          data-lifted="false"
          className="glass-droplet pointer-events-none absolute top-0 bottom-0 left-0 rounded-full"
          style={{
            opacity: 0,
            willChange: "transform, width, top, bottom",
            ...(canSvgRefract && mapUri
              ? { ["--lg-refract-url" as string]: `url(#${filterId})` }
              : {}),
          }}
        />

        {options.map((opt, idx) => {
          const active = value !== null && value === opt.value;
          return (
            <button
              key={opt.value}
              ref={(el) => {
                tabRefs.current[idx] = el;
              }}
              type="button"
              role="tab"
              aria-selected={active}
              aria-haspopup={opt.ariaHasPopup}
              aria-expanded={opt.ariaExpanded}
              title={opt.title}
              onMouseEnter={() => handleTabHover(idx)}
              onDoubleClick={opt.onDoubleClick}
              onClick={(e) => {
                if (suppressClickRef.current) return;
                setHoverThumb((prev) => (prev.visible ? { ...prev, visible: false } : prev));
                onChange(opt.value);
                onTabClick?.(opt.value, e.currentTarget.getBoundingClientRect());
              }}
              onKeyDown={(e) => handleKeyDown(e, idx)}
              className={clsx(
                "relative z-10 flex items-center justify-center gap-1.5 rounded-full font-medium transition-colors duration-200",
                fullWidth
                  ? "flex-1 min-w-0"
                  : size === "sm"
                    ? "shrink-0 min-w-[5.25rem] sm:min-w-[6rem]"
                    : "shrink-0 min-w-[6.5rem] sm:min-w-[7.25rem]",
                pad,
                text,
                active ? "text-fg font-semibold" : "text-fg/70 hover:text-fg"
              )}
            >
              <span
                ref={(el) => {
                  labelRefs.current[idx] = el;
                }}
                className="inline-flex items-center justify-center gap-1.5 min-w-0 transition-transform duration-75 ease-out"
              >
                {opt.icon ? (
                  <span
                    className={clsx(
                      "shrink-0 transition-colors duration-200 [&>svg]:w-full [&>svg]:h-full",
                      active ? "text-brand" : "opacity-80",
                      iconBox
                    )}
                  >
                    {opt.icon}
                  </span>
                ) : null}
                <span className={clsx("whitespace-nowrap", fullWidth && "truncate")}>
                  {opt.label}
                </span>
                {opt.trailing ? (
                  <span className="shrink-0 inline-flex items-center">{opt.trailing}</span>
                ) : null}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
