/**
 * Apple iOS 26 / macOS Tahoe Liquid Glass Lens — Physics & Optics Engine.
 *
 * - Dual-edge damped spring solver (leading edge snaps faster than trailing edge
 *   so the glass droplet stretches and pours organically like liquid across tabs).
 * - Cached spherical-dome / squircle bezel displacement map for SVG
 *   `feDisplacementMap` rim refraction (generated once per session on an
 *   offscreen canvas — zero per-frame CPU rebuild).
 */

export interface SpringState {
  value: number;
  velocity: number;
}

/**
 * Semi-implicit Euler spring integration in fixed 2ms substeps.
 * Stable at 60Hz, 120Hz ProMotion, and 240Hz displays.
 */
export function stepSpring(
  state: SpringState,
  target: number,
  stiffness: number,
  damping: number,
  dt: number
): void {
  const clampedDt = Math.min(0.045, Math.max(0.001, dt));
  let left = clampedDt;
  while (left > 0) {
    const h = Math.min(0.002, left);
    const force = stiffness * (target - state.value) - damping * state.velocity;
    state.velocity += force * h;
    state.value += state.velocity * h;
    left -= h;
  }
}

/** Smooth iOS rubber-band resistance past the left/right edges during drag. */
export function rubberBand(value: number, min: number, max: number): number {
  if (value < min) {
    const over = min - value;
    return min - over / (1 + over * 0.045);
  }
  if (value > max) {
    const over = value - max;
    return max + over / (1 + over * 0.045);
  }
  return value;
}

let cachedMapUri: string | null = null;

/**
 * Build a cached 128×48 pill-bezel displacement map PNG data URI.
 * - Center of the droplet = (128, 128) → 0 displacement (text stays sharp)
 * - Outer curved rim = smooth Snell-like radial normal offset → bends &
 *   magnifies pixels along the glass bezel just like Apple Liquid Glass.
 */
export function getLensDisplacementDataUri(): string | null {
  if (cachedMapUri) return cachedMapUri;
  if (typeof document === "undefined") return null;

  try {
    const w = 128;
    const h = 48;
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;

    const img = ctx.createImageData(w, h);
    const data = img.data;
    const r = h / 2; // capsule corner radius
    const bezel = 11; // rim thickness in map px

    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        // Signed distance inside a horizontal capsule centered in (w, h)
        const cx = Math.max(r, Math.min(w - r, x));
        const dx = x - cx;
        const dy = y - r;
        const distFromSpine = Math.hypot(dx, dy);
        const distFromEdge = r - distFromSpine;

        let nx = 0;
        let ny = 0;
        if (distFromEdge >= 0 && distFromEdge < bezel && distFromSpine > 0.001) {
          // Smooth cubic profile: 0 in flat center, rises steeply toward curved rim
          const u = 1 - distFromEdge / bezel;
          const strength = u * u * (3 - 2 * u);
          nx = (dx / distFromSpine) * strength;
          ny = (dy / distFromSpine) * strength;
        }

        const idx = (y * w + x) * 4;
        data[idx] = Math.round(128 + nx * 115);     // R = horizontal displacement
        data[idx + 1] = Math.round(128 + ny * 115); // G = vertical displacement
        data[idx + 2] = 128;
        data[idx + 3] = 255;
      }
    }

    ctx.putImageData(img, 0, 0);
    cachedMapUri = canvas.toDataURL("image/png");
    return cachedMapUri;
  } catch {
    return null;
  }
}

/** Detect Chromium where `backdrop-filter: url(#svg)` is hardware-composited. */
export function supportsSvgBackdropRefraction(): boolean {
  if (typeof navigator === "undefined") return false;
  const ua = navigator.userAgent;
  return /Chrome|Chromium|Edg\//.test(ua) && !/Firefox/.test(ua);
}
