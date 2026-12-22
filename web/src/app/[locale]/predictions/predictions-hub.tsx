"use client";

import { m } from "framer-motion";
import {
  ArrowUpDown,
  CalendarDays,
  RotateCcw,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useId, useMemo, useState, useSyncExternalStore } from "react";
import {
  Card,
  FilterChips,
  MatchCard,
  motionTokens,
  StaggerItem,
  StaggerList,
  type FilterChipOption,
  type MatchCardLabels,
} from "@/components/design-system";
import { leagueCodes, type LeagueCode } from "@/lib/data/types";
import { groupFixturesByLocalDate } from "@/lib/date-groups";
import {
  filterUpcomingPredictions,
  sortUpcomingPredictions,
  type LocaleCode,
  type UpcomingPredictionItem,
} from "@/lib/predictions-core";

export type PredictionsHubLabels = {
  filterByLeague: string;
  allLeagues: string;
  clubFilterLabel: string;
  clubFilterPlaceholder: string;
  clearFilter: string;
  sortBy: string;
  sortTime: string;
  sortConfidence: string;
  today: string;
  tomorrow: string;
  dateTbd: string;
  showingCount: string; // "{count} matches"
  predictedSummary: string; // "{count} with predictions"
  emptyNoData: string;
  emptyFiltered: string;
  resetFilters: string;
  confidenceOrderHeading: string;
  showMore: string;
  card: MatchCardLabels;
};

const initialVisibleCount = 18;
const visiblePageStep = 36;

const subscribe = () => () => {};
const getClientTimezone = () =>
  Intl.DateTimeFormat().resolvedOptions().timeZone;
const getServerTimezone = () => "UTC";
const getClientReady = () => true;
const getServerReady = () => false;

export function PredictionsHub({
  fixtures,
  snapshotIso,
  locale,
  labels,
}: {
  fixtures: UpcomingPredictionItem[];
  snapshotIso: string | null;
  locale: LocaleCode;
  labels: PredictionsHubLabels;
}) {
  const clubInputId = useId();
  const [selectedLeague, setSelectedLeague] = useState<LeagueCode | "ALL">(
    "ALL",
  );
  const [clubQuery, setClubQuery] = useState("");
  const [sortBy, setSortBy] = useState<"time" | "confidence">("time");
  const [visibleLimit, setVisibleLimit] = useState(initialVisibleCount);

  const timeZone = useSyncExternalStore(
    subscribe,
    getClientTimezone,
    getServerTimezone,
  );
  const clientHydrated = useSyncExternalStore(
    subscribe,
    getClientReady,
    getServerReady,
  );

  const leagueCounts = useMemo(() => {
    const counts: Record<LeagueCode, number> = {
      PL: 0,
      PD: 0,
      BL1: 0,
      SA: 0,
      FL1: 0,
    };
    for (const item of fixtures) {
      counts[item.competition_id] += 1;
    }
    return counts;
  }, [fixtures]);

  const chipOptions = useMemo<FilterChipOption<LeagueCode | "ALL">[]>(
    () => [
      {
        value: "ALL",
        label: labels.allLeagues,
        count: fixtures.length,
      },
      ...leagueCodes.map((code) => ({
        value: code,
        label: labels.card.leagues[code],
        count: leagueCounts[code],
        league: code,
      })),
    ],
    [fixtures.length, labels.allLeagues, labels.card.leagues, leagueCounts],
  );

  const filtered = useMemo(() => {
    const matching = filterUpcomingPredictions(
      fixtures,
      selectedLeague,
      clubQuery,
    );
    return sortUpcomingPredictions(matching, sortBy);
  }, [fixtures, selectedLeague, clubQuery, sortBy]);

  const predictedCount = useMemo(
    () => filtered.filter((item) => item.prediction !== null).length,
    [filtered],
  );

  const visibleItems = useMemo(
    () => filtered.slice(0, visibleLimit),
    [filtered, visibleLimit],
  );
  const remainingCount = Math.max(0, filtered.length - visibleItems.length);

  const dateGroups = useMemo(() => {
    const referenceNow = clientHydrated
      ? new Date()
      : snapshotIso
        ? new Date(snapshotIso)
        : new Date("2026-01-01T00:00:00Z");

    return groupFixturesByLocalDate(visibleItems, {
      locale,
      timeZone,
      now: referenceNow,
      todayLabel: labels.today,
      tomorrowLabel: labels.tomorrow,
      tbdLabel: labels.dateTbd,
    });
  }, [
    clientHydrated,
    labels.dateTbd,
    labels.today,
    labels.tomorrow,
    locale,
    snapshotIso,
    timeZone,
    visibleItems,
  ]);

  const hasActiveFilters = selectedLeague !== "ALL" || clubQuery.trim() !== "";

  function resetFilters() {
    setSelectedLeague("ALL");
    setClubQuery("");
    setVisibleLimit(initialVisibleCount);
  }

  return (
    <div className="space-y-6">
      <Card className="p-4 sm:p-5">
        <div className="space-y-4">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <FilterChips
              options={chipOptions}
              selected={selectedLeague}
              onSelect={(league) => {
                setSelectedLeague(league);
                setVisibleLimit(initialVisibleCount);
              }}
              ariaLabel={labels.filterByLeague}
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
            <div className="relative">
              <label htmlFor={clubInputId} className="sr-only">
                {labels.clubFilterLabel}
              </label>
              <Search
                size={16}
                aria-hidden="true"
                className="pointer-events-none absolute start-3.5 top-1/2 -translate-y-1/2 text-muted-foreground"
              />
              <input
                id={clubInputId}
                type="search"
                value={clubQuery}
                onChange={(event) => {
                  setClubQuery(event.target.value);
                  setVisibleLimit(initialVisibleCount);
                }}
                placeholder={labels.clubFilterPlaceholder}
                autoComplete="off"
                spellCheck={false}
                className="min-h-11 w-full rounded-xl border border-border bg-surface/90 py-2 ps-10 pe-10 text-sm text-foreground placeholder:text-muted-foreground focus:border-primary focus:outline-none"
              />
              {clubQuery && (
                <button
                  type="button"
                  onClick={() => setClubQuery("")}
                  aria-label={labels.clearFilter}
                  className="absolute end-1.5 top-1/2 inline-flex size-8 -translate-y-1/2 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground"
                >
                  <X size={15} aria-hidden="true" />
                </button>
              )}
            </div>

            <div
              role="group"
              aria-label={labels.sortBy}
              className="tactile-segmented inline-flex min-h-11 items-center gap-1 rounded-xl p-1"
            >
              <m.button
                type="button"
                aria-pressed={sortBy === "time"}
                onClick={() => setSortBy("time")}
                whileTap={{ y: 1.5, scale: 0.96 }}
                transition={motionTokens.springButton}
                className={`tactile-segment-btn inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-lg px-3.5 text-xs font-semibold sm:flex-initial sm:text-sm ${
                  sortBy === "time"
                    ? "tactile-segment-active"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                <CalendarDays size={14} aria-hidden="true" />
                <span>{labels.sortTime}</span>
              </m.button>
              <m.button
                type="button"
                aria-pressed={sortBy === "confidence"}
                onClick={() => setSortBy("confidence")}
                whileTap={{ y: 1.5, scale: 0.96 }}
                transition={motionTokens.springButton}
                className={`tactile-segment-btn inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-lg px-3.5 text-xs font-semibold sm:flex-initial sm:text-sm ${
                  sortBy === "confidence"
                    ? "tactile-segment-active"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                <ArrowUpDown size={14} aria-hidden="true" />
                <span>{labels.sortConfidence}</span>
              </m.button>
            </div>
          </div>

          <div
            role="status"
            aria-live="polite"
            className="flex flex-wrap items-center justify-between gap-2 border-t border-border/70 pt-3 text-xs text-muted-foreground"
          >
            <span className="inline-flex items-center gap-2">
              <SlidersHorizontal size={13} aria-hidden="true" />
              <span>
                {labels.showingCount.replace(
                  "{count}",
                  String(filtered.length),
                )}
              </span>
              <span aria-hidden="true">·</span>
              <span>
                {labels.predictedSummary.replace(
                  "{count}",
                  String(predictedCount),
                )}
              </span>
            </span>
            {hasActiveFilters && (
              <button
                type="button"
                onClick={resetFilters}
                className="inline-flex items-center gap-1 font-semibold text-primary hover:underline"
              >
                <RotateCcw size={12} aria-hidden="true" />
                <span>{labels.resetFilters}</span>
              </button>
            )}
          </div>
        </div>
      </Card>

      {fixtures.length === 0 ? (
        <Card className="p-8 text-center">
          <p className="text-base font-medium text-foreground">
            {labels.emptyNoData}
          </p>
        </Card>
      ) : filtered.length === 0 ? (
        <Card className="p-8 text-center">
          <p className="text-base font-medium text-foreground">
            {labels.emptyFiltered}
          </p>
          <m.button
            type="button"
            onClick={resetFilters}
            whileHover={{ y: -2 }}
            whileTap={{ y: 2, scale: 0.96 }}
            transition={motionTokens.springButton}
            className="btn-3d-primary mt-4 inline-flex min-h-11 items-center gap-2 rounded-full px-6 text-sm font-bold"
          >
            <RotateCcw size={15} aria-hidden="true" />
            <span>{labels.resetFilters}</span>
          </m.button>
        </Card>
      ) : sortBy === "confidence" ? (
        <section aria-labelledby="predictions-confidence-heading">
          <h2
            id="predictions-confidence-heading"
            className="mb-4 font-display text-xl font-bold tracking-tight text-foreground sm:text-2xl"
          >
            {labels.confidenceOrderHeading}
          </h2>
          <StaggerList
            immediate
            className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-3"
          >
            {visibleItems.map((item, idx) => (
              <StaggerItem key={item.id} immediate={idx < 6}>
                <MatchCard
                  item={item}
                  locale={locale}
                  labels={labels.card}
                  immediate={idx < 6}
                  kickoffMode="datetime"
                />
              </StaggerItem>
            ))}
          </StaggerList>
          {remainingCount > 0 && (
            <div className="mt-6 flex justify-center">
              <m.button
                type="button"
                onClick={() =>
                  setVisibleLimit((current) => current + visiblePageStep)
                }
                whileHover={{ y: -2 }}
                whileTap={{ y: 2, scale: 0.96 }}
                transition={motionTokens.springButton}
                className="btn-3d-surface inline-flex min-h-11 items-center justify-center rounded-full px-7 text-sm font-bold text-foreground"
              >
                {labels.showMore.replace("{count}", String(remainingCount))}
              </m.button>
            </div>
          )}
        </section>
      ) : (
        <div className="space-y-8">
          {dateGroups.map((group, groupIndex) => (
            <section
              key={group.key}
              aria-labelledby={`date-group-${group.key}`}
              className={groupIndex > 0 ? "predictions-group" : undefined}
            >
              <div className="mb-3.5 flex items-baseline justify-between gap-3 border-b border-border/80 pb-2">
                <div className="flex items-baseline gap-2.5">
                  <h2
                    id={`date-group-${group.key}`}
                    className="font-display text-xl font-bold tracking-tight text-foreground sm:text-2xl"
                  >
                    {group.label}
                  </h2>
                  {group.sublabel && (
                    <span className="text-xs font-medium text-muted-foreground">
                      {group.sublabel}
                    </span>
                  )}
                </div>
                <span className="text-xs font-semibold text-muted-foreground">
                  {labels.showingCount.replace(
                    "{count}",
                    String(group.items.length),
                  )}
                </span>
              </div>
              <StaggerList
                immediate={groupIndex === 0}
                className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-3"
              >
                {group.items.map((item, itemIndex) => {
                  const aboveTheFold = groupIndex === 0 && itemIndex < 6;
                  return (
                    <StaggerItem key={item.id} immediate={aboveTheFold}>
                      <MatchCard
                        item={item}
                        locale={locale}
                        labels={labels.card}
                        immediate={aboveTheFold}
                      />
                    </StaggerItem>
                  );
                })}
              </StaggerList>
            </section>
          ))}
          {remainingCount > 0 && (
            <div className="flex justify-center pt-2">
              <m.button
                type="button"
                onClick={() =>
                  setVisibleLimit((current) => current + visiblePageStep)
                }
                whileHover={{ y: -2 }}
                whileTap={{ y: 2, scale: 0.96 }}
                transition={motionTokens.springButton}
                className="btn-3d-surface inline-flex min-h-11 items-center justify-center rounded-full px-7 text-sm font-bold text-foreground"
              >
                {labels.showMore.replace("{count}", String(remainingCount))}
              </m.button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
