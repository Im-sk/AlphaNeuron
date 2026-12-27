import React from "react";
import { AlphaNeuronLogoMark } from "@/components/AlphaNeuronLogoMark";

type Props = { children: React.ReactNode };
type State = { error: Error | null };

/**
 * Catches uncaught render errors so a runtime bug never leaves #root blank.
 *
 * Uses the unified Apple Liquid Glass `.glass-modal` + semantic CSS tokens
 * (the inline boot script in `index.html` applies `.dark` on `<html>` before
 * React mounts, so light/dark tokens work even above ThemeProvider).
 */
export class RootErrorBoundary extends React.Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error(
      "[AlphaNeuron] Uncaught render error",
      error,
      info.componentStack
    );
  }

  render() {
    if (!this.state.error) return this.props.children;

    const msg = this.state.error.message;

    return (
      <div className="min-h-[100dvh] flex flex-col items-center justify-center bg-bg text-fg px-4 py-6 relative overflow-hidden">
        {/* Ambient top glow */}
        <div
          aria-hidden="true"
          className="absolute inset-0 pointer-events-none"
          style={{
            background:
              "radial-gradient(ellipse 70% 50% at 50% -10%, rgb(var(--neg-rgb) / 0.12) 0%, transparent 70%)",
          }}
        />

        {/* Card */}
        <div
          role="alert"
          className="glass-modal modal-enter relative w-full max-w-[480px] rounded-[28px] px-7 py-11 sm:px-10 sm:py-12 flex flex-col items-center text-center"
        >
          {/* Error icon */}
          <div className="relative w-16 h-16 rounded-full bg-neg/10 border border-neg/25 text-neg flex items-center justify-center mb-7">
            <AlphaNeuronLogoMark size={30} />
            <span
              aria-hidden="true"
              className="absolute top-1 right-1 w-2.5 h-2.5 rounded-full bg-neg ring-2 ring-card"
            />
          </div>

          {/* Eyebrow */}
          <p className="text-[11.5px] font-semibold uppercase tracking-[0.09em] text-neg mb-2.5">
            Unexpected Error
          </p>

          {/* Headline */}
          <h1 className="text-[30px] font-bold tracking-tight leading-[1.1] text-fg mb-3">
            Something went wrong.
          </h1>

          {/* Body */}
          <p className="text-[15px] leading-[1.65] text-muted mb-5">
            An unexpected error occurred in the interface. Reloading usually
            fixes it. Your data is safe.
          </p>

          {/* Error message detail */}
          {msg ? (
            <pre className="glass-well w-full text-left text-xs text-muted whitespace-pre-wrap break-words px-3.5 py-2.5 mb-7 max-h-[96px] overflow-auto font-mono">
              {msg}
            </pre>
          ) : null}

          {/* Button */}
          <button
            type="button"
            className="btn-primary w-full py-3.5 rounded-2xl text-[15px] font-semibold tracking-tight"
            onClick={() => window.location.reload()}
          >
            Reload AlphaNeuron
          </button>
        </div>

        {/* Footer */}
        <p className="mt-6 text-xs text-muted/70 tracking-wide">
          AlphaNeuron · Personal Portfolio Intelligence
        </p>
      </div>
    );
  }
}
