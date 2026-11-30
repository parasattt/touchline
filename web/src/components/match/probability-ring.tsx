"use client";

import { m } from "framer-motion";
import { motionTokens, ProbabilityBar } from "@/components/design-system";

type OutcomeEntry = {
  key: "home" | "draw" | "away";
  name: string;
  value: number;
  formatted: string;
};

export function ProbabilityRing({
  outcomes,
  homeShort,
  drawShort,
  awayShort,
  ariaLabel,
}: {
  outcomes: OutcomeEntry[];
  homeShort: string;
  drawShort: string;
  awayShort: string;
  ariaLabel: string;
}) {
  const home = outcomes.find((o) => o.key === "home");
  const draw = outcomes.find((o) => o.key === "draw");
  const away = outcomes.find((o) => o.key === "away");

  const homeVal = home?.value ?? 0;
  const drawVal = draw?.value ?? 0;
  const awayVal = away?.value ?? 0;
  const total = homeVal + drawVal + awayVal || 1;

  const radius = 46;
  const circumference = 2 * Math.PI * radius;
  const homeLen = (homeVal / total) * circumference;
  const drawLen = (drawVal / total) * circumference;
  const awayLen = (awayVal / total) * circumference;

  const leading = outcomes.reduce(
    (best, item) => (item.value > best.value ? item : best),
    outcomes[0],
  );

  return (
    <div className="grid items-center gap-5 sm:grid-cols-[auto_minmax(0,1fr)]">
      <m.div
        initial={{ opacity: 0, scale: 0.92 }}
        whileInView={{ opacity: 1, scale: 1 }}
        viewport={{ once: true, amount: "some" }}
        transition={{ duration: motionTokens.slow, ease: motionTokens.easeOut }}
        className="relative mx-auto size-32 shrink-0 sm:mx-0"
        aria-hidden="true"
      >
        <svg viewBox="0 0 120 120" className="size-full -rotate-90">
          <circle
            cx="60"
            cy="60"
            r={radius}
            fill="none"
            stroke="var(--muted)"
            strokeWidth="12"
          />
          <circle
            cx="60"
            cy="60"
            r={radius}
            fill="none"
            stroke="var(--prob-home)"
            strokeWidth="12"
            strokeDasharray={`${homeLen} ${circumference}`}
            strokeDashoffset={0}
          />
          <circle
            cx="60"
            cy="60"
            r={radius}
            fill="none"
            stroke="var(--prob-draw)"
            strokeWidth="12"
            strokeDasharray={`${drawLen} ${circumference}`}
            strokeDashoffset={-homeLen}
          />
          <circle
            cx="60"
            cy="60"
            r={radius}
            fill="none"
            stroke="var(--prob-away)"
            strokeWidth="12"
            strokeDasharray={`${awayLen} ${circumference}`}
            strokeDashoffset={-(homeLen + drawLen)}
          />
        </svg>
        {leading && (
          <div className="absolute inset-0 flex flex-col items-center justify-center px-3 text-center">
            <span className="font-display text-xl leading-none font-bold text-foreground">
              {leading.formatted}
            </span>
            <span className="mt-1 line-clamp-1 max-w-20 text-[10px] font-semibold text-muted-foreground">
              {leading.key === "home"
                ? homeShort
                : leading.key === "draw"
                  ? drawShort
                  : awayShort}
            </span>
          </div>
        )}
      </m.div>

      <div className="min-w-0 space-y-4">
        <ProbabilityBar
          homeWin={homeVal}
          draw={drawVal}
          awayWin={awayVal}
          homeLabel={homeShort}
          drawLabel={drawShort}
          awayLabel={awayShort}
          ariaLabel={ariaLabel}
        />
        <dl className="match-outcomes">
          {outcomes.map(({ key, name, formatted }) => (
            <div
              key={key}
              className="rounded-xl border border-border/80 bg-surface/75 px-3 py-2.5"
            >
              <dt className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <span
                  aria-hidden="true"
                  className={
                    key === "draw"
                      ? "ds-prob-draw size-2 shrink-0 rounded-xs border border-border"
                      : "size-2 shrink-0 rounded-full"
                  }
                  style={
                    key === "home"
                      ? { background: "var(--prob-home)" }
                      : key === "away"
                        ? { background: "var(--prob-away)" }
                        : undefined
                  }
                />
                <span className="truncate">{name}</span>
              </dt>
              <dd className="mt-1 font-display text-xl font-bold text-foreground">
                {formatted}
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </div>
  );
}
