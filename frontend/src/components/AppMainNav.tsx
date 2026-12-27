import { useMemo } from "react";
import { BarChart3, LayoutDashboard, ListTree } from "lucide-react";
import { SegmentedControl } from "@/components/SegmentedControl";

export type MainNavPath = "/" | "/portfolio" | "/analyze";

type Props = {
  currentPath: string;
  onNavigate: (path: string) => void;
};

export function activeMainNavPath(path: string): MainNavPath {
  if (path.startsWith("/portfolio")) return "/portfolio";
  if (path.startsWith("/analyze")) return "/analyze";
  return "/";
}

export function AppMainNav({ currentPath, onNavigate }: Props) {
  const value = useMemo(() => activeMainNavPath(currentPath), [currentPath]);

  return (
    <SegmentedControl<MainNavPath>
      aria-label="Main pages"
      value={value}
      onChange={(p) => onNavigate(p)}
      size="md"
      className="w-full max-w-[min(100%,30rem)] lg:w-auto"
      options={[
        {
          value: "/",
          label: "Summary",
          icon: <LayoutDashboard className="h-4 w-4" strokeWidth={2} />,
        },
        {
          value: "/portfolio",
          label: "Portfolio",
          icon: <ListTree className="h-4 w-4" strokeWidth={2} />,
        },
        {
          value: "/analyze",
          label: "Analyze",
          icon: <BarChart3 className="h-4 w-4" strokeWidth={2} />,
        },
      ]}
    />
  );
}
