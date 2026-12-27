import { useCallback, useEffect, useRef, type ReactNode } from "react";
import clsx from "clsx";
import { subscribeOrb } from "@/lib/orbTracker";

interface Props {
  children: ReactNode;
  className?: string;
}

const prefersReducedMotion = () =>
  typeof window !== "undefined" &&
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Max cursor-driven shift (px) — subtle magnetic pull toward pointer. */
const MAGNET_MAX = 8;
/** Combined target cap (idle + magnetic). */
const TOTAL_MAX = 10;
/** Idle float amplitude (px). */
const IDLE_AMP = 2.5;
/** Spring follow — lower = heavier lag / more inertia. */
const SPRING = 0.088;

/**
 * DeerFlow-style tile: proximity border glow + floating magnetic motion.
 *
 * Motion (no 3D tilt):
 *   • Idle: tiny organic drift (2–3 px)
 *   • Hover: translateX/Y toward cursor, spring-lagged, max ~8 px
 *   • Leave: glides back via spring (no CSS snap)
 */
export function SpotlightCard({ children, className }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const motionState = useRef({
    hovering: false,
    normX: 0.5,
    normY: 0.5,
    currentX: 0,
    currentY: 0,
    targetX: 0,
    targetY: 0,
    raf: null as number | null,
    start: 0,
  });

  const onMove = useCallback((e: React.MouseEvent<HTMLDivElement>) => {
    const el = ref.current;
    if (!el || prefersReducedMotion()) return;
    const r = el.getBoundingClientRect();
    const m = motionState.current;
    m.hovering = true;
    m.normX = (e.clientX - r.left) / Math.max(r.width, 1);
    m.normY = (e.clientY - r.top) / Math.max(r.height, 1);
  }, []);

  const onLeave = useCallback(() => {
    motionState.current.hovering = false;
  }, []);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    const reduced = prefersReducedMotion();
    if (reduced) {
      el.style.transform = "";
      return;
    }

    const m = motionState.current;
    m.start = performance.now();

    const unsubOrb = subscribeOrb((orbX: number, orbY: number) => {
      const r = el.getBoundingClientRect();
      const relX = orbX - r.left;
      const relY = orbY - r.top;

      const clampedX = Math.max(0, Math.min(r.width, relX));
      const clampedY = Math.max(0, Math.min(r.height, relY));
      const edgeDx = relX - clampedX;
      const edgeDy = relY - clampedY;
      const edgeDist = Math.sqrt(edgeDx * edgeDx + edgeDy * edgeDy);

      const MAX_RANGE = 380;
      const t = Math.max(0, 1 - edgeDist / MAX_RANGE);
      const alpha = t * t * (3 - 2 * t);

      el.style.setProperty("--glow-x", `${relX}px`);
      el.style.setProperty("--glow-y", `${relY}px`);
      el.style.setProperty("--glow-alpha", alpha.toFixed(4));
    });

    const tick = (now: number) => {
      const t = (now - m.start) / 1000;
      const idleX = Math.sin(t * 0.72) * IDLE_AMP;
      const idleY = Math.cos(t * 0.58) * (IDLE_AMP * 0.88);

      let tx = idleX;
      let ty = idleY;

      if (m.hovering) {
        const nx = m.normX * 2 - 1;
        const ny = m.normY * 2 - 1;
        tx += nx * MAGNET_MAX;
        ty += ny * MAGNET_MAX;
      }

      const mag = Math.hypot(tx, ty);
      if (mag > TOTAL_MAX) {
        const s = TOTAL_MAX / mag;
        tx *= s;
        ty *= s;
      }

      m.targetX = tx;
      m.targetY = ty;

      m.currentX += (m.targetX - m.currentX) * SPRING;
      m.currentY += (m.targetY - m.currentY) * SPRING;

      el.style.transform = `translate3d(${m.currentX.toFixed(2)}px, ${m.currentY.toFixed(2)}px, 0)`;

      m.raf = requestAnimationFrame(tick);
    };

    m.raf = requestAnimationFrame(tick);

    return () => {
      unsubOrb();
      if (m.raf != null) cancelAnimationFrame(m.raf);
      m.raf = null;
      el.style.transform = "";
    };
  }, []);

  return (
    <div
      ref={ref}
      onMouseMove={onMove}
      onMouseLeave={onLeave}
      className={clsx(
        "spotlight-card rounded-xl overflow-hidden",
        !prefersReducedMotion() && "spotlight-card--float",
        className
      )}
    >
      {children}
    </div>
  );
}
