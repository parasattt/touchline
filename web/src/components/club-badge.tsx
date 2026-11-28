import type { CSSProperties } from "react";
import { clubAccent, clubMonogram, clubSurfaces } from "@/lib/club-brand";
import type { ClubRef } from "@/lib/data/types";
import { cn } from "@/lib/utils";

export function ClubBadge({
  club,
  decorative = false,
  className,
}: {
  club: ClubRef;
  decorative?: boolean;
  className?: string;
}) {
  const style = {
    "--club-accent-dark": clubAccent(club.primary_color, clubSurfaces.dark),
    "--club-accent-light": clubAccent(club.primary_color, clubSurfaces.light),
  } as CSSProperties;
  const monogram = clubMonogram(club.short_name) || clubMonogram(club.name);

  return (
    <span
      aria-hidden={decorative || undefined}
      aria-label={decorative ? undefined : club.name}
      role={decorative ? undefined : "img"}
      className={cn("club-badge", className)}
      style={style}
    >
      {monogram}
    </span>
  );
}
