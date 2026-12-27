/**
 * MaintenancePage
 *
 * Shown when the server reports HTTP 503 (maintenance mode) or is unreachable.
 * Design language: Apple Liquid Glass — frosted translucent modal card,
 * subtle orbit animation, and semantic light/dark theming via CSS tokens.
 */

import { useEffect, useRef, useState } from "react";
import clsx from "clsx";
import { AlphaNeuronLogoMark } from "@/components/AlphaNeuronLogoMark";
import { useServerStatus, type ServerStatus } from "@/lib/serverStatus";

// ── Pulsing orbit icon ─────────────────────────────────────────────────────

function PulsingOrbit({ status }: { status: ServerStatus }) {
  const isWarn = status === "unreachable";
  const ringBorder = isWarn ? "border-warn/45" : "border-brand/45";
  const iconTone = isWarn
    ? "bg-warn/10 text-warn border-warn/25"
    : "bg-brand/10 text-brand border-brand/25";

  return (
    <div className="relative w-[88px] h-[88px] flex items-center justify-center mb-8">
      {/* Outer ring — slow pulse */}
      <span
        aria-hidden="true"
        className={clsx(
          "absolute inset-0 rounded-full border-[1.5px]",
          ringBorder
        )}
        style={{ animation: "an-ring-outer 3s ease-in-out infinite" }}
      />
      {/* Middle ring — offset pulse */}
      <span
        aria-hidden="true"
        className={clsx(
          "absolute inset-[10px] rounded-full border opacity-50",
          ringBorder
        )}
        style={{ animation: "an-ring-outer 3s ease-in-out infinite 0.6s" }}
      />
      {/* Logo container */}
      <div
        className={clsx(
          "w-[52px] h-[52px] rounded-full border flex items-center justify-center shadow-sm",
          iconTone
        )}
      >
        <AlphaNeuronLogoMark size={28} />
      </div>
    </div>
  );
}

// ── Retry countdown ring ───────────────────────────────────────────────────

function CountdownRing({
  retryIn,
  status,
}: {
  retryIn: number;
  status: ServerStatus;
}) {
  const TOTAL = 30;
  const R = 14;
  const CIRC = 2 * Math.PI * R;
  const progress = retryIn > 0 ? retryIn / TOTAL : 0;
  const dash = CIRC * progress;
  const strokeVar = status === "unreachable" ? "var(--warn)" : "var(--brand)";

  return (
    <svg
      width={34}
      height={34}
      viewBox="0 0 34 34"
      className="shrink-0"
      aria-hidden="true"
    >
      {/* Track */}
      <circle
        cx={17}
        cy={17}
        r={R}
        fill="none"
        stroke="var(--border)"
        strokeWidth={2}
      />
      {/* Progress arc */}
      <circle
        cx={17}
        cy={17}
        r={R}
        fill="none"
        stroke={strokeVar}
        strokeWidth={2}
        strokeLinecap="round"
        strokeDasharray={`${dash} ${CIRC}`}
        strokeDashoffset={0}
        transform="rotate(-90 17 17)"
        style={{ transition: "stroke-dasharray 0.9s linear" }}
      />
      {/* Number */}
      <text
        x={17}
        y={17}
        dominantBaseline="central"
        textAnchor="middle"
        fontSize={9}
        fontWeight={600}
        fill="var(--muted)"
        className="tabular-nums"
      >
        {retryIn}
      </text>
    </svg>
  );
}

// ── Copy & icon per status ─────────────────────────────────────────────────

const COPY: Record<
  ServerStatus,
  { title: string; subtitle: string; eyebrow: string }
> = {
  ok: {
    eyebrow: "All Systems Operational",
    title: "You're connected.",
    subtitle: "Everything is running normally.",
  },
  maintenance: {
    eyebrow: "Scheduled Maintenance",
    title: "Back soon.",
    subtitle:
      "We're making improvements to AlphaNeuron. Your data is safe. The system will be back shortly — no action needed on your end.",
  },
  unreachable: {
    eyebrow: "Connection Lost",
    title: "Can't reach the server.",
    subtitle:
      "AlphaNeuron is unable to connect to its backend service. This is usually a temporary network issue. We'll keep trying automatically.",
  },
};

// ── Main component ─────────────────────────────────────────────────────────

export function MaintenancePage() {
  const { status, message, retryIn, checkNow } = useServerStatus();
  const copy = COPY[status] ?? COPY.maintenance;
  const isWarn = status === "unreachable";

  const [checking, setChecking] = useState(false);
  const checkingTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const handleRetry = async () => {
    if (checking) return;
    setChecking(true);
    await checkNow();
    checkingTimer.current = setTimeout(() => setChecking(false), 2000);
  };

  useEffect(
    () => () => {
      if (checkingTimer.current) clearTimeout(checkingTimer.current);
    },
    []
  );

  return (
    <>
      <style>{`
        @keyframes an-ring-outer {
          0%   { opacity: 0.7; transform: scale(1); }
          50%  { opacity: 0.15; transform: scale(1.06); }
          100% { opacity: 0.7; transform: scale(1); }
        }
        @keyframes an-spin {
          to { transform: rotate(360deg); }
        }
      `}</style>

      {/* Full-screen backdrop */}
      <div className="min-h-[100dvh] flex flex-col items-center justify-center bg-bg text-fg px-4 py-6 relative overflow-hidden">
        {/* Ambient top glow */}
        <div
          aria-hidden="true"
          className="absolute inset-0 pointer-events-none"
          style={{
            background: isWarn
              ? "radial-gradient(ellipse 70% 50% at 50% -10%, rgb(var(--warn-rgb) / 0.14) 0%, transparent 70%)"
              : "radial-gradient(ellipse 70% 50% at 50% -10%, rgb(var(--brand-rgb) / 0.15) 0%, transparent 70%)",
          }}
        />

        {/* Card */}
        <div
          role="main"
          aria-live="polite"
          className="glass-modal modal-enter relative w-full max-w-[460px] rounded-[28px] px-7 py-11 sm:px-10 sm:py-12 flex flex-col items-center text-center"
        >
          {/* Animated logo orbit */}
          <PulsingOrbit status={status} />

          {/* Eyebrow */}
          <p
            className={clsx(
              "text-[11.5px] font-semibold uppercase tracking-[0.09em] mb-3",
              isWarn ? "text-warn" : "text-brand"
            )}
          >
            {copy.eyebrow}
          </p>

          {/* Headline */}
          <h1 className="text-3xl sm:text-[36px] font-bold tracking-tight leading-[1.1] text-fg mb-4">
            {copy.title}
          </h1>

          {/* Body copy — show server message if present, else default subtitle */}
          <p className="text-[15.5px] leading-[1.65] text-muted mb-9 max-w-[360px]">
            {message || copy.subtitle}
          </p>

          {/* CTA row */}
          <div className="flex flex-col gap-3 w-full">
            <button
              type="button"
              onClick={handleRetry}
              disabled={checking}
              className="btn-primary w-full py-3.5 rounded-2xl text-[15px] font-semibold tracking-tight"
            >
              {checking ? (
                <span
                  aria-hidden="true"
                  className="inline-block w-4 h-4 rounded-full border-2 border-on-brand/35 border-t-on-brand"
                  style={{ animation: "an-spin 0.7s linear infinite" }}
                />
              ) : null}
              {checking ? "Checking…" : "Try connecting now"}
            </button>

            {/* Auto-retry row */}
            {retryIn > 0 && (
              <div className="flex items-center justify-center gap-2 text-muted text-[13px] pt-1 border-t border-line">
                <CountdownRing retryIn={retryIn} status={status} />
                <span>Checking again in {retryIn}s</span>
              </div>
            )}
          </div>
        </div>

        {/* Footer */}
        <p className="mt-7 text-xs text-muted/70 tracking-wide">
          AlphaNeuron · Personal Portfolio Intelligence
        </p>
      </div>
    </>
  );
}
