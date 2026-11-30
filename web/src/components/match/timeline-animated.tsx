"use client";

import { m } from "framer-motion";
import { ArrowLeftRight, CircleDot, Square } from "lucide-react";
import { motionTokens } from "@/components/design-system";

export type TimelineMarker = {
  minute: number;
  added_time: number | null;
  kind: string;
  label: string;
  team: string;
  minuteText: string;
};

export function AnimatedTimelineTrack({
  markers,
  zeroLabel,
  halfLabel,
  fullLabel,
}: {
  markers: TimelineMarker[];
  zeroLabel: string;
  halfLabel: string;
  fullLabel: string;
}) {
  return (
    <>
      <div className="match-axis" aria-hidden="true">
        <div className="match-axis-track">
          {markers.map((marker, index) => {
            const clampedPct = Math.max(
              2,
              Math.min(98, (marker.minute / 90) * 100),
            );
            return (
              <m.i
                key={`${marker.minute}-${marker.kind}-${index}`}
                data-kind={marker.kind}
                style={{ left: `${clampedPct}%` }}
                initial={{ opacity: 0, scale: 0.45, x: "-50%", y: "-50%" }}
                whileInView={{ opacity: 1, scale: 1, x: "-50%", y: "-50%" }}
                viewport={{ once: true, amount: "some" }}
                transition={{
                  duration: motionTokens.base,
                  delay: Math.min(index * 0.045, 0.4),
                  ease: motionTokens.easeOut,
                }}
              />
            );
          })}
        </div>
        <div className="flex justify-between text-xs text-muted-foreground">
          <span>{zeroLabel}</span>
          <span>{halfLabel}</span>
          <span>{fullLabel}</span>
        </div>
      </div>

      <ol className="match-events">
        {markers.map((marker, index) => (
          <m.li
            key={`${marker.minute}-${marker.label}-${index}`}
            initial={{ opacity: 0, y: 6 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: "some" }}
            transition={{
              duration: motionTokens.base,
              delay: Math.min(index * 0.035, 0.35),
              ease: motionTokens.easeOut,
            }}
          >
            <span className="inline-flex h-6 w-12 items-center justify-center rounded-md bg-muted font-display text-xs font-bold text-primary">
              {marker.minuteText}
            </span>
            <span className="flex min-w-0 items-start gap-2">
              <span
                aria-hidden="true"
                className="mt-0.5 inline-flex shrink-0 text-muted-foreground"
              >
                {marker.kind === "goal" ? (
                  <CircleDot size={14} className="text-primary" />
                ) : marker.kind === "card" ? (
                  <Square size={13} className="text-[var(--accent-amber)]" />
                ) : (
                  <ArrowLeftRight size={14} />
                )}
              </span>
              <span className="min-w-0">
                <span className="block font-medium text-foreground">
                  {marker.label}
                </span>
                <small>{marker.team}</small>
              </span>
            </span>
          </m.li>
        ))}
      </ol>
    </>
  );
}
