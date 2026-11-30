"use client";

import { Clock, FileText } from "lucide-react";
import { ClubBadge } from "@/components/club-badge";
import { Link } from "@/i18n/navigation";
import type { ConfidenceTier, LeagueCode } from "@/lib/data/types";
import type {
  LocaleCode,
  UpcomingPredictionItem,
} from "@/lib/predictions-core";
import { Card } from "./card";
import { LocalTimeLabel } from "./local-time-label";
import { AnimatedScore, MotionCardFrame } from "./motion";
import { ConfidencePill, Pill } from "./pill";
import { ProbabilityBar } from "./probability-bar";

export type MatchCardLabels = {
  leagues: Record<LeagueCode, string>;
  likelyScore: string;
  likelyScoreWithChance: string; // e.g. "Most likely score · {percent} chance"
  notAvailableYet: string;
  postponed: string;
  kickoffTbd: string;
  template: string;
  probabilitiesAria: string;
  homeShort: string;
  drawShort: string;
  awayShort: string;
  tiers: Record<ConfidenceTier, string>;
  confidenceOnly: string; // e.g. "{percent} confidence"
};

const percentFormatters = new Map<LocaleCode, Intl.NumberFormat>();

function formatPercent(locale: LocaleCode, value: number) {
  let formatter = percentFormatters.get(locale);
  if (!formatter) {
    formatter = new Intl.NumberFormat(locale, {
      style: "percent",
      maximumFractionDigits: 0,
    });
    percentFormatters.set(locale, formatter);
  }
  return formatter.format(value);
}

export function MatchCard({
  item,
  locale,
  labels,
  immediate = false,
  kickoffMode = "time",
}: {
  item: UpcomingPredictionItem;
  locale: LocaleCode;
  labels: MatchCardLabels;
  immediate?: boolean;
  kickoffMode?: "time" | "datetime";
}) {
  const { prediction } = item;

  const scoreCaption = prediction
    ? prediction.predicted_score_probability !== null
      ? labels.likelyScoreWithChance.replace(
          "{percent}",
          formatPercent(locale, prediction.predicted_score_probability),
        )
      : labels.likelyScore
    : labels.notAvailableYet;

  const confidenceLabel = prediction
    ? prediction.confidence_tier
      ? `${labels.tiers[prediction.confidence_tier]} · ${formatPercent(locale, prediction.confidence)}`
      : labels.confidenceOnly.replace(
          "{percent}",
          formatPercent(locale, prediction.confidence),
        )
    : null;

  const usesTemplate = Boolean(prediction?.uses_template[locale]);

  return (
    <MotionCardFrame className="h-full">
      <Link href={`/matches/${item.id}`} className="match-card-link group">
        <Card
          interactive
          league={item.competition_id}
          className="flex h-full flex-col overflow-hidden"
        >
          <div className="flex flex-1 flex-col gap-3.5 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <Pill tone="league" league={item.competition_id}>
                {labels.leagues[item.competition_id]}
              </Pill>
              <div className="flex min-w-0 flex-wrap items-center gap-2">
                {item.status === "postponed" && (
                  <Pill tone="low">{labels.postponed}</Pill>
                )}
                {item.kickoff_utc ? (
                  <LocalTimeLabel
                    value={item.kickoff_utc}
                    locale={locale}
                    mode={kickoffMode}
                  />
                ) : (
                  <span className="text-xs text-muted-foreground">
                    {labels.kickoffTbd}
                  </span>
                )}
              </div>
            </div>

            <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-3">
              <div className="min-w-0 space-y-2.5">
                {[item.home, item.away].map((club) => (
                  <div
                    key={club.id}
                    className="flex min-w-0 items-center gap-2.5"
                  >
                    <ClubBadge club={club} decorative className="size-9" />
                    <span className="truncate text-sm font-semibold text-foreground transition-colors group-hover:text-primary">
                      {club.name}
                    </span>
                  </div>
                ))}
              </div>

              {prediction ? (
                <div className="flex flex-col items-end justify-center gap-1 rounded-xl border border-border/80 bg-surface/80 px-3 py-2 text-end">
                  <div className="match-card-score flex items-center gap-1">
                    <AnimatedScore
                      value={prediction.predicted_score.home}
                      animateOnView={!immediate}
                    />
                    <span className="text-muted-foreground" aria-hidden="true">
                      –
                    </span>
                    <AnimatedScore
                      value={prediction.predicted_score.away}
                      animateOnView={!immediate}
                    />
                  </div>
                </div>
              ) : (
                <div className="flex items-center gap-1.5 rounded-xl border border-dashed border-border bg-muted/40 px-2.5 py-2 text-xs font-medium text-muted-foreground">
                  <Clock size={14} aria-hidden="true" />
                  <span>—</span>
                </div>
              )}
            </div>

            {prediction ? (
              <>
                <p className="text-xs font-medium text-muted-foreground">
                  {scoreCaption}
                </p>
                <ProbabilityBar
                  homeWin={prediction.probabilities.home_win}
                  draw={prediction.probabilities.draw}
                  awayWin={prediction.probabilities.away_win}
                  homeLabel={labels.homeShort}
                  drawLabel={labels.drawShort}
                  awayLabel={labels.awayShort}
                  ariaLabel={labels.probabilitiesAria}
                  immediate={immediate}
                />
                <div className="mt-auto flex flex-wrap items-center gap-1.5 border-t border-border/70 pt-2.5">
                  {confidenceLabel && (
                    <ConfidencePill
                      tier={prediction.confidence_tier}
                      label={confidenceLabel}
                    />
                  )}
                  {usesTemplate && (
                    <Pill tone="template" icon={<FileText size={12} />}>
                      {labels.template}
                    </Pill>
                  )}
                </div>
              </>
            ) : (
              <div className="mt-auto rounded-xl border border-dashed border-border bg-muted/35 px-3 py-2.5 text-xs text-muted-foreground">
                {labels.notAvailableYet}
              </div>
            )}
          </div>
        </Card>
      </Link>
    </MotionCardFrame>
  );
}
