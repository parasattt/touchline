import {
  ArrowRight,
  CalendarRange,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FileText,
  MapPin,
  Scale,
  XCircle,
} from "lucide-react";
import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { CSSProperties } from "react";
import { ClubBadge } from "@/components/club-badge";
import {
  AnimatedScore,
  Card,
  ConfidencePill,
  MatchCard,
  Pill,
} from "@/components/design-system";
import { LocalKickoff } from "@/components/local-kickoff";
import { MatchLineups } from "@/components/match/lineup";
import { MatchMetrics } from "@/components/match/metrics";
import { ProbabilityRing } from "@/components/match/probability-ring";
import { StickyScoreboard } from "@/components/match/sticky-scoreboard";
import { MatchTimeline } from "@/components/match/timeline";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { clubAccent, clubSurfaces } from "@/lib/club-brand";
import {
  archiveHref,
  readArchiveWeek,
  type ArchiveQuery,
} from "@/lib/data/archive";
import { isMatchId } from "@/lib/data/paths";
import {
  createExportStore,
  readAvailableExport,
  type Match,
} from "@/lib/data/server";
import { formatLocalizedDay } from "@/lib/date-groups";
import { leagueStyleVars, leagueThemes } from "@/lib/league-theme";
import { getMatchCardLabels } from "@/lib/match-card-labels";
import { getMatchFraming } from "@/lib/match-framing";
import { buildMatchweekContext } from "@/lib/matchweek-context";

function formatUtcTimestamp(iso: string, locale: string): string {
  const date = new Date(iso);
  if (locale === "kk") {
    const time = new Intl.DateTimeFormat("ru-RU", {
      hour: "2-digit",
      minute: "2-digit",
      timeZone: "UTC",
    }).format(date);
    return `${formatLocalizedDay(date, "kk", "UTC", false)}, ${time} UTC`;
  }
  const formatted = new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  }).format(date);
  return `${formatted} UTC`;
}

export default async function MatchPage({
  params,
  searchParams,
}: {
  params: Promise<{ locale: string; id: string }>;
  searchParams: Promise<ArchiveQuery>;
}) {
  const [{ locale, id }, query] = await Promise.all([params, searchParams]);
  if (!hasLocale(routing.locales, locale) || !isMatchId(id)) notFound();
  setRequestLocale(locale);

  const store = createExportStore();
  const detail = readAvailableExport(() => store.match(id));
  const archive = detail ? null : readArchiveWeek(store, query);
  const fixture = archive?.matches.find((entry) => entry.id === id);
  const unavailable = { availability: "unavailable", values: null } as const;
  const match: Match | null =
    detail ??
    (fixture
      ? {
          ...fixture,
          schema_version: 1,
          events: unavailable,
          observations: {
            shot_xg: unavailable,
            player_xg: unavailable,
            player_xa: unavailable,
            injuries: unavailable,
            suspensions: unavailable,
          },
          prediction: null,
          prediction_vs_actual: null,
        }
      : null);
  if (!match) notFound();

  const meta = readAvailableExport(() => store.root("meta"));
  const weekData =
    archive ??
    readAvailableExport(() =>
      store.matchweek(match.competition_id, match.season, match.matchweek),
    );
  const weekContext = buildMatchweekContext(
    match.id,
    weekData,
    (otherId) => readAvailableExport(() => store.match(otherId)),
    { includeDetails: !archive, maxRailItems: 6 },
  );

  const [t, f, league, framingCopy, nav, predictionsCopy, cardLabels] =
    await Promise.all([
      getTranslations({ locale, namespace: "Match" }),
      getTranslations({ locale, namespace: "Fixture" }),
      getTranslations({ locale, namespace: "Leagues" }),
      getTranslations({ locale, namespace: "Model" }),
      getTranslations({ locale, namespace: "Nav" }),
      getTranslations({ locale, namespace: "Predictions" }),
      getMatchCardLabels(locale),
    ]);

  const prediction = match.prediction;
  const card = prediction
    ? readAvailableExport(() => store.root("model-card"))
    : null;
  const framing = getMatchFraming(prediction, card, locale);
  const score = match.result ?? prediction?.predicted_score;
  const percentages = new Intl.NumberFormat(locale, {
    style: "percent",
    maximumFractionDigits: 1,
  });
  const compactPercent = new Intl.NumberFormat(locale, {
    style: "percent",
    maximumFractionDigits: 0,
  });
  const number = new Intl.NumberFormat(locale, { maximumFractionDigits: 3 });

  const outcome = prediction
    ? [
        {
          key: "home" as const,
          name: t("homeWin", { club: match.home.short_name }),
          value: prediction.probabilities.home_win,
          formatted: percentages.format(prediction.probabilities.home_win),
        },
        {
          key: "draw" as const,
          name: t("draw"),
          value: prediction.probabilities.draw,
          formatted: percentages.format(prediction.probabilities.draw),
        },
        {
          key: "away" as const,
          name: t("awayWin", { club: match.away.short_name }),
          value: prediction.probabilities.away_win,
          formatted: percentages.format(prediction.probabilities.away_win),
        },
      ]
    : [];

  const comparison = match.prediction_vs_actual;
  const why = prediction?.why[locale];
  const leagueTheme = leagueThemes[match.competition_id];

  const heroStyle = {
    ...leagueStyleVars(match.competition_id),
    "--home-accent-dark": clubAccent(
      match.home.primary_color,
      clubSurfaces.dark,
    ),
    "--home-accent-light": clubAccent(
      match.home.primary_color,
      clubSurfaces.light,
    ),
    "--away-accent-dark": clubAccent(
      match.away.primary_color,
      clubSurfaces.dark,
    ),
    "--away-accent-light": clubAccent(
      match.away.primary_color,
      clubSurfaces.light,
    ),
  } as CSSProperties;

  const scoreText = score
    ? `${number.format(score.home)}–${number.format(score.away)}`
    : "–";
  const scoreLabel = match.result
    ? t("finalScore")
    : prediction
      ? t("predictedScore")
      : f("unavailable");

  const prevNav = weekContext.prev
    ? {
        href: archive
          ? archiveHref(`/matches/${weekContext.prev.id}`, archive)
          : `/matches/${weekContext.prev.id}`,
        shortLabel: `${weekContext.prev.home.short_name} – ${weekContext.prev.away.short_name}`,
        ariaLabel: t("prevMatchAria", {
          home: weekContext.prev.home.name,
          away: weekContext.prev.away.name,
        }),
      }
    : null;

  const nextNav = weekContext.next
    ? {
        href: archive
          ? archiveHref(`/matches/${weekContext.next.id}`, archive)
          : `/matches/${weekContext.next.id}`,
        shortLabel: `${weekContext.next.home.short_name} – ${weekContext.next.away.short_name}`,
        ariaLabel: t("nextMatchAria", {
          home: weekContext.next.home.name,
          away: weekContext.next.away.name,
        }),
      }
    : null;

  const confidenceBadgeLabel = prediction
    ? framing.tier
      ? `${framingCopy(`tier.${framing.tier}`)} · ${compactPercent.format(prediction.confidence)}`
      : t("confidence", { value: compactPercent.format(prediction.confidence) })
    : null;

  const topScorelines = (prediction?.top_scorelines ?? []).slice(0, 3);

  return (
    <article className="editorial-page space-y-7">
      <StickyScoreboard
        sentinelId="match-hero-sentinel"
        home={match.home}
        away={match.away}
        scoreText={scoreText}
        scoreLabel={scoreLabel}
        regionLabel={t("miniScoreboard")}
        prev={
          prevNav ? { href: prevNav.href, ariaLabel: prevNav.ariaLabel } : null
        }
        next={
          nextNav ? { href: nextNav.href, ariaLabel: nextNav.ariaLabel } : null
        }
      />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <nav aria-label={t("breadcrumb")} className="min-w-0">
          <ol className="flex flex-wrap items-center gap-1.5 text-xs font-medium text-muted-foreground sm:text-sm">
            <li>
              <Link
                href="/predictions"
                className="inline-flex items-center gap-1 hover:text-primary"
              >
                <CalendarRange size={13} aria-hidden="true" />
                <span>{nav("predictions")}</span>
              </Link>
            </li>
            <li aria-hidden="true">
              <ChevronRight size={13} />
            </li>
            <li>
              <Link
                href={
                  archive
                    ? archiveHref(`/leagues/${match.competition_id}`, archive)
                    : `/leagues/${match.competition_id}`
                }
                className="text-foreground hover:text-primary"
              >
                {league(match.competition_id)}
              </Link>
            </li>
            <li aria-hidden="true">
              <ChevronRight size={13} />
            </li>
            <li>
              <Link
                href={`/leagues/${match.competition_id}?season=${match.season}&week=${match.matchweek}`}
                className="hover:text-primary"
              >
                {f("week", { week: match.matchweek })}
              </Link>
            </li>
          </ol>
        </nav>

        {(prevNav || nextNav) && (
          <nav
            aria-label={t("matchweekNav")}
            className="flex flex-wrap items-center gap-2"
          >
            {prevNav && (
              <Link
                href={prevNav.href}
                aria-label={prevNav.ariaLabel}
                className="match-prevnext-link"
              >
                <ChevronLeft size={15} aria-hidden="true" />
                <span className="max-w-36 truncate">{prevNav.shortLabel}</span>
              </Link>
            )}
            {nextNav && (
              <Link
                href={nextNav.href}
                aria-label={nextNav.ariaLabel}
                className="match-prevnext-link"
              >
                <span className="max-w-36 truncate">{nextNav.shortLabel}</span>
                <ChevronRight size={15} aria-hidden="true" />
              </Link>
            )}
          </nav>
        )}
      </div>

      <header
        id="match-hero-sentinel"
        className="match-hero-card league-themed"
        style={heroStyle}
      >
        <div className="match-hero-strip" aria-hidden="true" />
        <div className="match-hero-glow-home" aria-hidden="true" />
        <div className="match-hero-glow-away" aria-hidden="true" />

        <div className="relative space-y-6">
          <div className="flex flex-wrap items-center justify-center gap-2">
            <Pill tone="league" league={match.competition_id}>
              {leagueTheme.shortLabel}
            </Pill>
            <Pill tone="neutral">{f("week", { week: match.matchweek })}</Pill>
            <Pill tone={match.status === "finished" ? "neutral" : "primary"}>
              {t(match.status)}
            </Pill>
            {confidenceBadgeLabel && (
              <ConfidencePill
                tier={framing.tier ?? null}
                label={confidenceBadgeLabel}
              />
            )}
          </div>

          <h1 className="sr-only">
            {t("title", { home: match.home.name, away: match.away.name })}
          </h1>

          <div className="match-hero-teams">
            <Link
              className="match-team"
              href={
                archive
                  ? archiveHref(`/clubs/${match.home.slug}`, archive)
                  : `/clubs/${match.home.slug}`
              }
            >
              <ClubBadge club={match.home} decorative />
              <span>{match.home.name}</span>
            </Link>

            <div className="match-score">
              <span>
                {score ? (
                  match.result ? (
                    `${number.format(score.home)}–${number.format(score.away)}`
                  ) : (
                    <>
                      <AnimatedScore value={score.home} />
                      <span aria-hidden="true">–</span>
                      <AnimatedScore value={score.away} />
                    </>
                  )
                ) : (
                  "–"
                )}
              </span>
              <small>{scoreLabel}</small>
            </div>

            <Link
              className="match-team"
              href={
                archive
                  ? archiveHref(`/clubs/${match.away.slug}`, archive)
                  : `/clubs/${match.away.slug}`
              }
            >
              <ClubBadge club={match.away} decorative />
              <span>{match.away.name}</span>
            </Link>
          </div>

          {!match.result &&
            prediction &&
            framing.exactScoreProbability !== undefined && (
              <div className="flex justify-center">
                <p className="rounded-full border border-border/80 bg-surface/85 px-3 py-1 text-center text-xs font-medium text-muted-foreground">
                  {framingCopy("likelyScore")} ·{" "}
                  {framingCopy("chance", {
                    percent: compactPercent.format(
                      framing.exactScoreProbability,
                    ),
                  })}
                </p>
              </div>
            )}

          <div className="match-hero-context">
            {match.kickoff_utc ? (
              <LocalKickoff value={match.kickoff_utc} locale={locale} />
            ) : (
              <span>
                {f("kickoff")} · {f("unavailable")}
              </span>
            )}
            <span className="inline-flex items-center gap-1.5">
              <MapPin size={14} aria-hidden="true" className="shrink-0" />
              <span>
                {match.venue ?? `${f("venue")} · ${f("unavailable")}`}
              </span>
            </span>
          </div>

          <dl className="match-freshness">
            <div>
              <dt>{t("snapshot")}</dt>
              <dd>
                {meta ? (
                  <time dateTime={meta.generated_at}>
                    {formatUtcTimestamp(meta.generated_at, locale)}
                  </time>
                ) : (
                  f("unavailable")
                )}
              </dd>
            </div>
            <div>
              <dt>{t("predictionTimestamp")}</dt>
              <dd>
                {prediction ? (
                  <time dateTime={prediction.generated_at}>
                    {formatUtcTimestamp(prediction.generated_at, locale)}
                  </time>
                ) : (
                  f("unavailable")
                )}
              </dd>
            </div>
          </dl>
        </div>
      </header>

      <div className="grid items-start gap-5 lg:grid-cols-12">
        {prediction && (
          <section
            className="lg:col-span-5"
            aria-labelledby="match-reliability"
          >
            <Card className="match-reliability-card h-full space-y-4 p-5">
              <div className="flex items-center justify-between gap-2">
                <h2
                  id="match-reliability"
                  className="flex items-center gap-2 font-display text-xl font-bold tracking-tight text-foreground"
                >
                  <Scale
                    size={18}
                    aria-hidden="true"
                    className="shrink-0 text-primary"
                  />
                  <span>{framingCopy("reliability")}</span>
                </h2>
              </div>

              <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
                <div className="rounded-xl border border-border/80 bg-surface/75 p-3">
                  <dt className="text-xs text-muted-foreground">
                    {framingCopy("confidenceTier")}
                  </dt>
                  <dd className="mt-1.5">
                    {framing.tier ? (
                      <ConfidencePill
                        tier={framing.tier}
                        label={framingCopy(`tier.${framing.tier}`)}
                      />
                    ) : (
                      <span className="text-sm font-semibold">
                        {f("unavailable")}
                      </span>
                    )}
                  </dd>
                </div>

                <div className="rounded-xl border border-border/80 bg-surface/75 p-3">
                  <dt className="text-xs text-muted-foreground">
                    {framingCopy("likelyScore")}
                  </dt>
                  <dd className="mt-1 font-display text-lg font-bold text-foreground">
                    {number.format(prediction.predicted_score.home)}–
                    {number.format(prediction.predicted_score.away)}
                    <span className="ms-1.5 font-sans text-xs font-medium text-muted-foreground">
                      ·{" "}
                      {framing.exactScoreProbability === undefined
                        ? f("unavailable")
                        : framingCopy("chance", {
                            percent: percentages.format(
                              framing.exactScoreProbability,
                            ),
                          })}
                    </span>
                  </dd>
                </div>
              </dl>

              <p className="text-sm leading-relaxed text-muted-foreground">
                {framing.backtest
                  ? framingCopy("reliabilityRate", {
                      percent: percentages.format(framing.backtest.rate),
                      count: framing.backtest.n,
                    })
                  : framingCopy("reliabilityUnavailable")}
              </p>

              {topScorelines.length > 1 && (
                <div className="space-y-1.5 border-t border-border/70 pt-3">
                  <p className="text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
                    {t("topScorelines")}
                  </p>
                  <ul className="flex flex-wrap gap-1.5">
                    {topScorelines.map((entry, idx) => (
                      <li key={idx}>
                        <Pill tone={idx === 0 ? "primary" : "neutral"}>
                          {number.format(entry.score.home)}–
                          {number.format(entry.score.away)} ·{" "}
                          {compactPercent.format(entry.probability)}
                        </Pill>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <Link
                href="/about-the-model"
                className="btn-3d-surface group inline-flex min-h-10 items-center gap-1.5 rounded-full px-4 text-sm font-semibold text-primary"
              >
                <span>{framingCopy("title")}</span>
                <ArrowRight
                  size={14}
                  aria-hidden="true"
                  className="transition-transform group-hover:translate-x-0.5"
                />
              </Link>
            </Card>
          </section>
        )}

        <section
          className={prediction ? "lg:col-span-7" : "lg:col-span-12"}
          aria-labelledby="match-probabilities"
        >
          <Card className="h-full space-y-4 p-5">
            <h2
              id="match-probabilities"
              className="font-display text-xl font-bold tracking-tight text-foreground"
            >
              {t("probabilities")}
            </h2>
            {outcome.length > 0 ? (
              <ProbabilityRing
                outcomes={outcome}
                homeShort={predictionsCopy("homeShort")}
                drawShort={predictionsCopy("drawShort")}
                awayShort={predictionsCopy("awayShort")}
                ariaLabel={t("probabilities")}
              />
            ) : (
              <p className="empty-detail">{f("unavailable")}</p>
            )}
          </Card>
        </section>
      </div>

      {match.status === "finished" && (
        <section
          className="detail-section !mt-0"
          aria-labelledby="match-comparison"
        >
          <h2 id="match-comparison">{t("comparison")}</h2>
          <Card className="p-5">
            <dl className="grid grid-cols-2 gap-3.5 sm:grid-cols-3 md:grid-cols-6">
              <div>
                <dt className="text-xs text-muted-foreground">
                  {t("finalScore")}
                </dt>
                <dd className="mt-1 font-display text-2xl font-bold text-foreground">
                  {number.format(match.result.home)}–
                  {number.format(match.result.away)}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">
                  {t("predictedScore")}
                </dt>
                <dd className="mt-1 font-display text-2xl font-bold text-primary">
                  {prediction
                    ? `${number.format(prediction.predicted_score.home)}–${number.format(prediction.predicted_score.away)}`
                    : f("unavailable")}
                </dd>
              </div>
              {comparison && (
                <>
                  <div>
                    <dt className="text-xs text-muted-foreground">
                      {t("outcome")}
                    </dt>
                    <dd className="mt-1.5">
                      <Pill
                        tone={comparison.outcome_hit ? "high" : "low"}
                        icon={
                          comparison.outcome_hit ? (
                            <CheckCircle2 size={13} />
                          ) : (
                            <XCircle size={13} />
                          )
                        }
                      >
                        {t(comparison.outcome_hit ? "hit" : "miss")}
                      </Pill>
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">
                      {t("exactScore")}
                    </dt>
                    <dd className="mt-1.5">
                      <Pill
                        tone={comparison.exact_score_hit ? "high" : "neutral"}
                        icon={
                          comparison.exact_score_hit ? (
                            <CheckCircle2 size={13} />
                          ) : (
                            <XCircle size={13} />
                          )
                        }
                      >
                        {t(comparison.exact_score_hit ? "hit" : "miss")}
                      </Pill>
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">RPS</dt>
                    <dd className="mt-1 font-display text-xl font-bold">
                      {number.format(comparison.rps)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Brier</dt>
                    <dd className="mt-1 font-display text-xl font-bold">
                      {number.format(comparison.brier)}
                    </dd>
                  </div>
                </>
              )}
            </dl>
          </Card>
        </section>
      )}

      <section className="detail-section !mt-0" aria-labelledby="match-why">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h2 id="match-why" className="!mb-0">
            {t("why")}
          </h2>
          {framing.usesTemplate && (
            <Pill tone="template" icon={<FileText size={12} />}>
              {framingCopy("template")}
            </Pill>
          )}
        </div>
        <Card className="p-5 sm:p-6">
          <p
            className={
              why
                ? "match-why text-base leading-relaxed text-foreground"
                : "empty-detail"
            }
          >
            {why ?? f("unavailable")}
          </p>
          {prediction?.key_factors.length ? (
            <ul className="mt-4 flex flex-wrap gap-2 border-t border-border/70 pt-4">
              {prediction.key_factors.map(({ id: factor, label }) => (
                <li key={factor}>
                  <Pill tone="neutral">{label[locale]}</Pill>
                </li>
              ))}
            </ul>
          ) : null}
        </Card>
      </section>

      <MatchLineups match={match} locale={locale} />
      <MatchTimeline
        match={match}
        locale={locale}
        showUnvalidatedScorers={framing.showUnvalidatedScorers}
      />
      <MatchMetrics match={match} locale={locale} />

      {weekContext.morePredictions.length > 0 && (
        <section className="detail-section" aria-labelledby="match-more-week">
          <div className="mb-4 flex flex-wrap items-end justify-between gap-2">
            <div>
              <h2 id="match-more-week" className="!mb-1">
                {t("moreThisMatchweek")}
              </h2>
              <p className="text-sm text-muted-foreground">
                {league(match.competition_id)} ·{" "}
                {f("week", { week: match.matchweek })}
              </p>
            </div>
            <Link
              href="/predictions"
              className="btn-3d-surface group inline-flex min-h-10 items-center gap-1.5 rounded-full px-4 text-sm font-semibold text-primary"
            >
              <span>{t("allPredictions")}</span>
              <ArrowRight
                size={14}
                aria-hidden="true"
                className="transition-transform group-hover:translate-x-0.5"
              />
            </Link>
          </div>
          <ul className="home-rail">
            {weekContext.morePredictions.map((item) => (
              <li key={item.id} className="home-rail-item">
                <MatchCard
                  item={item}
                  locale={locale}
                  labels={cardLabels}
                  kickoffMode="datetime"
                />
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
