/**
 * OrbTracker — module-level singleton.
 *
 * Tracks the cursor with spring-lag physics, creating the "cinematic orb"
 * feel seen on DeerFlow's "What's New" section.  All SpotlightCard instances
 * subscribe here; updates happen via requestAnimationFrame without any
 * React re-renders.
 *
 * Spring coefficient (LERP) = 0.085  ≈  ~11-frame half-life at 60 fps.
 * This matches the heavy, luxurious lag in the reference video.
 */

type Listener = (x: number, y: number) => void;

let orbX = -9999;
let orbY = -9999;
let targetX = -9999;
let targetY = -9999;
let animating = false;
let initialized = false;

const listeners = new Set<Listener>();

/** One rAF tick: advance the spring then notify. */
function tick() {
  const LERP = 0.085;
  orbX += (targetX - orbX) * LERP;
  orbY += (targetY - orbY) * LERP;

  if (listeners.size > 0) {
    listeners.forEach((fn) => fn(orbX, orbY));
  }

  // Keep animating while noticeably moving
  const still =
    Math.abs(orbX - targetX) < 0.15 && Math.abs(orbY - targetY) < 0.15;

  if (!still) {
    requestAnimationFrame(tick);
  } else {
    // Snap to target and do one final notification
    orbX = targetX;
    orbY = targetY;
    if (listeners.size > 0) listeners.forEach((fn) => fn(orbX, orbY));
    animating = false;
  }
}

function onMouseMove(e: MouseEvent) {
  targetX = e.clientX;
  targetY = e.clientY;
  if (!animating) {
    animating = true;
    requestAnimationFrame(tick);
  }
}

/** Lazily attaches the document mousemove listener on first subscriber. */
function ensureInit() {
  if (initialized || typeof window === "undefined") return;
  initialized = true;
  document.addEventListener("mousemove", onMouseMove, { passive: true });
}

/**
 * Subscribe a SpotlightCard to orb position updates.
 * Returns an unsubscribe function — call it on unmount.
 */
export function subscribeOrb(fn: Listener): () => void {
  ensureInit();
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

/** Current spring-position (useful for initial render). */
export function getOrb(): { x: number; y: number } {
  return { x: orbX, y: orbY };
}
