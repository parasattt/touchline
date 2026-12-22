"use client";

import { useState, type CSSProperties } from "react";
import { clubAccent, clubMonogram, clubSurfaces } from "@/lib/club-brand";
import { getClubCrestPath } from "@/lib/club-crests";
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
  const [failed, setFailed] = useState(false);
  const style = {
    "--club-accent-dark": clubAccent(club.primary_color, clubSurfaces.dark),
    "--club-accent-light": clubAccent(club.primary_color, clubSurfaces.light),
  } as CSSProperties;

  const crestPath = failed ? null : getClubCrestPath(club.id, club.slug);

  if (crestPath) {
    return (
      <span
        aria-hidden={decorative || undefined}
        className={cn("club-badge club-badge-crest", className)}
        style={style}
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={crestPath}
          alt={decorative ? "" : club.name}
          decoding="async"
          draggable={false}
          className="club-badge-img"
          onError={() => setFailed(true)}
        />
      </span>
    );
  }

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
