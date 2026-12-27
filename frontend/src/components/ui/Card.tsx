import { forwardRef, type HTMLAttributes } from "react";
import clsx from "clsx";

export type CardVariant = "default" | "glass" | "chrome" | "data" | "subtle" | "ghost";

const VARIANT_CLASS: Record<CardVariant, string> = {
  default: "glass-card",
  glass: "glass-card",
  chrome: "glass-chrome rounded-2xl",
  data: "card-data",
  subtle: "glass-well",
  ghost: "rounded-2xl border border-transparent bg-transparent",
};

export type CardProps = HTMLAttributes<HTMLElement> & {
  /**
   * Surface material:
   * - `default` / `glass`: frosted translucent Liquid Glass card (`.glass-card`)
   * - `chrome`: translucent navigation/toolbar glass (`.glass-chrome`)
   * - `data`: dense table container with glass frame and semi-opaque body (`.card-data`)
   * - `subtle`: nested inner glass tile with no backdrop-filter (`.glass-well`)
   * - `ghost`: borderless transparent container
   */
  variant?: CardVariant;
  /** Semantic root element. */
  as?: "div" | "section" | "article" | "aside";
  /** Apply the standard `.card-pad` padding. */
  padded?: boolean;
};

/**
 * Surface container.
 *
 * @example
 * <Card as="section" padded aria-labelledby="alloc-title">
 *   <SectionHeader id="alloc-title" title="Allocation" subtitle="By sector" />
 *   …
 * </Card>
 *
 * @example
 * <Card variant="data">Dense table content</Card>
 */
export const Card = forwardRef<HTMLElement, CardProps>(function Card(
  { variant = "default", as: Tag = "div", padded = false, className, ...rest },
  ref,
) {
  return (
    <Tag
      ref={ref as never}
      className={clsx(VARIANT_CLASS[variant], padded && "card-pad", className)}
      {...rest}
    />
  );
});
