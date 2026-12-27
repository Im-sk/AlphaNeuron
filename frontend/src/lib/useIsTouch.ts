import { useEffect, useState } from "react";

const TOUCH_Q = "(hover: none)";
const NARROW_Q = "(max-width: 639px)";

function match(q: string): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia(q).matches
    : false;
}

/** True on devices without hover (phones/tablets). Evaluate at event time. */
export function isTouchNow(): boolean {
  return match(TOUCH_Q);
}

/** True when large popovers should render as a bottom sheet (touch or <640px). */
export function shouldUseSheetNow(): boolean {
  return match(TOUCH_Q) || match(NARROW_Q);
}

function useMedia(q: string): boolean {
  const [v, setV] = useState(() => match(q));
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia(q);
    const on = () => setV(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [q]);
  return v;
}

/** Reactive `(hover: none)` flag. */
export function useIsTouch(): boolean {
  return useMedia(TOUCH_Q);
}

/** Reactive: touch OR narrow viewport. */
export function useUseSheet(): boolean {
  const t = useMedia(TOUCH_Q);
  const n = useMedia(NARROW_Q);
  return t || n;
}
