import type { CSSProperties, ReactNode } from "react";
import type { LeagueCode } from "@/lib/data/types";
import { leagueStyleVars } from "@/lib/league-theme";
import { cn } from "@/lib/utils";

export function Card({
  children,
  className,
  interactive = false,
  league,
  style,
}: {
  children: ReactNode;
  className?: string;
  interactive?: boolean;
  league?: LeagueCode;
  style?: CSSProperties;
}) {
  const mergedStyle = league
    ? ({ ...leagueStyleVars(league), ...style } as CSSProperties)
    : style;

  return (
    <div
      className={cn(
        "ds-card",
        interactive && "ds-card-interactive",
        league && "league-themed",
        className,
      )}
      style={mergedStyle}
    >
      {league && <div className="match-card-strip" aria-hidden="true" />}
      {children}
    </div>
  );
}
