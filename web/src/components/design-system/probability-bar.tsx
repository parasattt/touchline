"use client";

import { AnimatedBarSegment } from "./motion";

export function ProbabilityBar({
  homeWin,
  draw,
  awayWin,
  homeLabel,
  drawLabel,
  awayLabel,
  ariaLabel,
  immediate = false,
}: {
  homeWin: number;
  draw: number;
  awayWin: number;
  homeLabel: string;
  drawLabel: string;
  awayLabel: string;
  ariaLabel: string;
  immediate?: boolean;
}) {
  const total = homeWin + draw + awayWin || 1;
  const homePct = Math.round((homeWin / total) * 100);
  const drawPct = Math.round((draw / total) * 100);
  const awayPct = Math.max(0, 100 - homePct - drawPct);

  return (
    <div className="space-y-1.5" role="group" aria-label={ariaLabel}>
      <div className="ds-prob-track">
        <AnimatedBarSegment
          share={homePct}
          className="ds-prob-seg ds-prob-home"
          immediate={immediate}
        />
        <AnimatedBarSegment
          share={drawPct}
          className="ds-prob-seg ds-prob-draw"
          immediate={immediate}
        />
        <AnimatedBarSegment
          share={awayPct}
          className="ds-prob-seg ds-prob-away"
          immediate={immediate}
        />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 text-[11px] font-medium text-muted-foreground">
        <span className="inline-flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className="size-2 shrink-0 rounded-full bg-[var(--prob-home)]"
          />
          <span>
            {homeLabel} <strong className="text-foreground">{homePct}%</strong>
          </span>
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className="ds-prob-draw size-2 shrink-0 rounded-xs border border-border"
          />
          <span>
            {drawLabel} <strong className="text-foreground">{drawPct}%</strong>
          </span>
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className="size-2 shrink-0 rounded-full bg-[var(--prob-away)]"
          />
          <span>
            {awayLabel} <strong className="text-foreground">{awayPct}%</strong>
          </span>
        </span>
      </div>
    </div>
  );
}
