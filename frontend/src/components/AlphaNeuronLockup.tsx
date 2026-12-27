import { AlphaNeuronLogoMark } from "@/components/AlphaNeuronLogoMark";
import { APP_DISPLAY_NAME, getAppWordmarkLockup } from "@/lib/appName";

type Props = {
  /** Mark size in CSS px. */
  markSize?: number;
  className?: string;
  /** Renders a heading (default on login). Set false when wrapping your own. */
  asTitle?: boolean;
};

export function AlphaNeuronLockup({
  markSize = 56,
  className = "",
  asTitle = true,
}: Props) {
  const { bold, light } = getAppWordmarkLockup(APP_DISPLAY_NAME);
  const word = (
    <>
      <span className="font-bold tracking-tight text-fg">{bold}</span>
      {light ? (
        <span className="font-light tracking-tight text-fg/80">{light}</span>
      ) : null}
    </>
  );

  return (
    <div className={`flex flex-col items-center text-center ${className}`.trim()}>
      <div
        className="w-16 h-16 rounded-2xl bg-brand/15
          flex items-center justify-center mb-5
          ring-1 ring-inset ring-line-strong/50 shadow-inner
          text-fg"
      >
        <AlphaNeuronLogoMark size={markSize} className="max-w-full max-h-full" />
      </div>
      {asTitle ? (
        <h1 className="text-xl font-normal tracking-tight m-0">{word}</h1>
      ) : (
        <div className="text-xl font-normal tracking-tight flex flex-wrap items-baseline justify-center gap-0.5">
          {word}
        </div>
      )}
    </div>
  );
}
