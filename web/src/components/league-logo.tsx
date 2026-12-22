import type { LeagueCode } from "@/lib/data/types";
import { getLeagueLogoPath } from "@/lib/league-logos";
import { cn } from "@/lib/utils";

export function LeagueLogo({
  code,
  className,
}: {
  code: LeagueCode;
  className?: string;
}) {
  return (
    <span aria-hidden="true" className={cn("league-logo-badge", className)}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={getLeagueLogoPath(code)}
        alt=""
        decoding="async"
        draggable={false}
        className="league-logo-img"
      />
    </span>
  );
}
