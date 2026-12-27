import { useId } from "react";

type Props = {
  className?: string;
  /** Default for login hero; use ~18–22 in the header. */
  size?: number;
  title?: string;
};

/**
 * Stylized Greek alpha (α) with a green up-right stroke for growth / alpha in finance.
 */
export function AlphaNeuronLogoMark({
  className = "",
  size = 40,
  title = "AlphaNeuron",
}: Props) {
  const id = useId();
  const mid = `an-mid-${id.replace(/:/g, "")}`;

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 56 56"
      className={className}
      role="img"
      aria-label={title}
    >
      <title>{title}</title>
      <defs>
        <marker
          id={mid}
          markerWidth="5.5"
          markerHeight="5.5"
          refX="4.2"
          refY="2.75"
          orient="auto"
          markerUnits="userSpaceOnUse"
        >
          <path
            d="M0,0 L5.5,2.75 L0,5.5 z"
            className="fill-pos"
            fill="currentColor"
          />
        </marker>
      </defs>
      {/* α: bowl + lower curve; last point hands off to the growth stroke */}
      <path
        d="M 10.5 41
           C 5.5 20, 9.5 4.5, 24.5 3.5
           C 36.5 2.8, 45.5 8.2, 46.5 19.5
           C 47.4 28.2, 40.5 33.4, 32.5 33.5"
        fill="none"
        className="text-fg stroke-fg"
        stroke="currentColor"
        strokeWidth="3.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <line
        x1="32.2"
        y1="33.2"
        x2="50.2"
        y2="3.2"
        className="text-pos stroke-pos"
        stroke="currentColor"
        strokeWidth="3.2"
        strokeLinecap="round"
        markerEnd={`url(#${mid})`}
      />
    </svg>
  );
}
