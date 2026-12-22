import { ArrowUpRight, ChevronRight } from "lucide-react";
import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { CSSProperties } from "react";
import { ClubBadge } from "@/components/club-badge";
import { Card, MatchCard } from "@/components/design-system";
import { LeagueLogo } from "@/components/league-logo";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { clubAccent, clubSurfaces } from "@/lib/club-brand";
import {
  archiveHref,
  readArchiveWeek,
  type ArchiveQuery,
} from "@/lib/data/archive";
import { isClubSlug } from "@/lib/data/paths";
import { createExportStore, readAvailableExport } from "@/lib/data/server";
import { leagueStyleVars } from "@/lib/league-theme";
import { getMatchCardLabels } from "@/lib/match-card-labels";
import { buildUpcomingPredictionItem } from "@/lib/predictions-core";
import { pageMetadata } from "@/lib/seo";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string; slug: string }>;
}) {
  const { locale, slug } = await params;
  if (!hasLocale(routing.locales, locale) || !isClubSlug(slug)) return {};
  const store = createExportStore();
  const profile =
    store.root("clubs-index").clubs.find((club) => club.slug === slug) ??
    readAvailableExport(() => store.club(slug))?.profile;
  if (!profile) return { openGraph: { images: [] } };

  const league = await getTranslations({ locale, namespace: "Leagues" });
  return pageMetadata(
    locale,
    `/clubs/${slug}`,
    profile.name,
    league(profile.league),
    true,
  );
}

export default async function ClubPage({
  params,
  searchParams,
}: {
  params: Promise<{ locale: string; slug: string }>;
  searchParams: Promise<ArchiveQuery>;
}) {
  const [{ locale, slug }, query] = await Promise.all([params, searchParams]);
  if (!hasLocale(routing.locales, locale) || !isClubSlug(slug)) notFound();
  setRequestLocale(locale);

  const store = createExportStore();
  const club = readAvailableExport(() => store.club(slug));
  const indexedProfile =
    club?.profile ??
    readAvailableExport(() => store.root("clubs-index"))?.clubs.find(
      (entry) => entry.slug === slug,
    );
  const archive = indexedProfile ? null : readArchiveWeek(store, query);
  const reference = archive?.matches
    .flatMap(({ home, away }) => [home, away])
    .find((entry) => entry.slug === slug);
  const profile =
    indexedProfile ??
    (archive && reference
      ? { ...reference, league: archive.competition_id }
      : null);
  if (!profile) notFound();

  const [t, league, fixtureLabel, cardLabels] = await Promise.all([
    getTranslations({ locale, namespace: "Club" }),
    getTranslations({ locale, namespace: "Leagues" }),
    getTranslations({ locale, namespace: "Fixture" }),
    getMatchCardLabels(locale),
  ]);
  const number = new Intl.NumberFormat(locale);
  const signed = new Intl.NumberFormat(locale, { signDisplay: "exceptZero" });

  const clubHeroStyle = {
    "--club-accent-dark": clubAccent(profile.primary_color, clubSurfaces.dark),
    "--club-accent-light": clubAccent(
      profile.primary_color,
      clubSurfaces.light,
    ),
  } as CSSProperties;

  const upcomingCards = (club?.next_fixtures ?? []).slice(0, 3).map((entry) => {
    const detail = readAvailableExport(() => store.match(entry.fixture.id));
    return buildUpcomingPredictionItem(entry, detail);
  });

  return (
    <article className="editorial-page space-y-8">
      <header className="club-hero" style={clubHeroStyle}>
        <div className="club-hero-strip" aria-hidden="true" />
        <div className="club-hero-glow" aria-hidden="true" />
        <div className="relative flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-4 sm:gap-5">
            <ClubBadge
              club={profile}
              decorative
              className="club-heading-badge"
            />
            <div className="min-w-0">
              <div className="mb-1.5 flex flex-wrap items-center gap-2">
                <Link
                  href={
                    archive
                      ? archiveHref(`/leagues/${profile.league}`, archive)
                      : `/leagues/${profile.league}`
                  }
                  className="btn-3d-surface ds-pill ds-pill-league league-themed !py-1"
                  style={leagueStyleVars(profile.league) as CSSProperties}
                >
                  <LeagueLogo
                    code={profile.league}
                    className="size-4 rounded-full p-[2px]"
                  />
                  <span>{league(profile.league)}</span>
                  <ArrowUpRight size={12} aria-hidden="true" />
                </Link>
                {club && (
                  <span className="ds-pill ds-pill-neutral">
                    {club.season.replace("-", "/")}
                  </span>
                )}
              </div>
              <h1 className="truncate">{profile.name}</h1>
            </div>
          </div>

          {club?.standing && (
            <div className="flex flex-wrap items-center gap-4 border-t border-border/70 pt-3 sm:border-t-0 sm:pt-0">
              <div className="text-start sm:text-end">
                <span className="block text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
                  {t("position")}
                </span>
                <span className="font-display text-2xl font-bold text-primary sm:text-3xl">
                  #{number.format(club.standing.rank)}
                </span>
              </div>
              <div className="h-8 w-px bg-border/80" aria-hidden="true" />
              <div className="text-start sm:text-end">
                <span className="block text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
                  {t("points")}
                </span>
                <span className="font-display text-2xl font-bold text-foreground sm:text-3xl">
                  {number.format(club.standing.points)}
                </span>
              </div>
            </div>
          )}
        </div>
      </header>

      <div className="club-summary">
        <section className="ds-card p-5" aria-labelledby="club-standing">
          <h2
            id="club-standing"
            className="mb-3.5 text-xs font-semibold tracking-wider text-muted-foreground uppercase"
          >
            {t("standing")}
          </h2>
          {club?.standing ? (
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div>
                <dt className="text-xs text-muted-foreground">
                  {t("position")}
                </dt>
                <dd className="mt-1 font-display text-2xl font-bold text-primary">
                  {number.format(club.standing.rank)}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">{t("points")}</dt>
                <dd className="mt-1 font-display text-2xl font-bold text-foreground">
                  {number.format(club.standing.points)}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">{t("record")}</dt>
                <dd className="mt-1 font-display text-lg font-bold text-foreground">
                  {number.format(club.standing.wins)}–
                  {number.format(club.standing.draws)}–
                  {number.format(club.standing.losses)}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">
                  {t("goalDiff")}
                </dt>
                <dd className="mt-1 font-display text-lg font-bold text-foreground">
                  {signed.format(
                    club.standing.goals_for - club.standing.goals_against,
                  )}
                </dd>
              </div>
            </dl>
          ) : (
            <p className="text-sm text-muted-foreground">
              {fixtureLabel("unavailable")}
            </p>
          )}
        </section>

        <section className="ds-card p-5" aria-labelledby="club-form">
          <h2
            id="club-form"
            className="mb-3.5 text-xs font-semibold tracking-wider text-muted-foreground uppercase"
          >
            {t("form")}
          </h2>
          {club?.last_5_form.length ? (
            <div className="space-y-3">
              <ol className="club-form">
                {club.last_5_form.slice(0, 5).map((form, index) => (
                  <li key={index} className="form-dot" data-result={form}>
                    <abbr title={t(`form${form}`)} aria-hidden="true">
                      {t(`formShort${form}`)}
                    </abbr>
                    <span className="sr-only">{t(`form${form}`)}</span>
                  </li>
                ))}
              </ol>
              <div
                aria-hidden="true"
                className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted-foreground"
              >
                <span className="inline-flex items-center gap-1.5">
                  <span className="form-legend-dot" data-result="W" />
                  {t("formW")}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="form-legend-dot" data-result="D" />
                  {t("formD")}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="form-legend-dot" data-result="L" />
                  {t("formL")}
                </span>
              </div>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">
              {fixtureLabel("unavailable")}
            </p>
          )}
        </section>
      </div>

      <section className="detail-section !mt-0" aria-labelledby="club-upcoming">
        <h2 id="club-upcoming">{t("upcoming")}</h2>
        {upcomingCards.length ? (
          <ul className="club-fixtures">
            {upcomingCards.map((item) => (
              <li key={item.id}>
                <MatchCard
                  item={item}
                  locale={locale}
                  labels={cardLabels}
                  immediate
                  kickoffMode="datetime"
                />
              </li>
            ))}
          </ul>
        ) : (
          <Card className="p-6">
            <p className="empty-detail">{t("noUpcoming")}</p>
          </Card>
        )}
      </section>

      <section className="detail-section !mt-0" aria-labelledby="club-results">
        <h2 id="club-results">{t("results")}</h2>
        {club?.recent_results.length ? (
          <Card className="overflow-hidden">
            <ul className="divide-y divide-border/80">
              {club.recent_results.map((match) => {
                const isHome = match.home.id === profile.id;
                const opponent = isHome ? match.away : match.home;
                const goalsFor = isHome ? match.result.home : match.result.away;
                const goalsAgainst = isHome
                  ? match.result.away
                  : match.result.home;
                const outcome: "W" | "D" | "L" =
                  goalsFor > goalsAgainst
                    ? "W"
                    : goalsFor < goalsAgainst
                      ? "L"
                      : "D";
                const score = `${number.format(match.result.home)}–${number.format(match.result.away)}`;
                return (
                  <li key={match.id}>
                    <Link
                      href={`/matches/${match.id}`}
                      className="club-result-row group"
                    >
                      <span
                        className="form-dot form-dot-sm"
                        data-result={outcome}
                        aria-hidden="true"
                      >
                        {t(`formShort${outcome}`)}
                      </span>
                      <span className="sr-only">{t(`form${outcome}`)}</span>
                      <ClubBadge
                        club={opponent}
                        decorative
                        className="size-9"
                      />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm font-semibold text-foreground transition-colors group-hover:text-primary">
                          {opponent.name}
                        </span>
                        <small className="block text-xs font-normal text-muted-foreground">
                          {fixtureLabel(isHome ? "home" : "away")} ·{" "}
                          {fixtureLabel("week", { week: match.matchweek })}
                        </small>
                      </span>
                      <span
                        className="font-display text-lg font-bold text-foreground"
                        aria-hidden="true"
                      >
                        {score}
                      </span>
                      <span className="sr-only">
                        {fixtureLabel("resultScore", {
                          home: match.result.home,
                          away: match.result.away,
                        })}
                      </span>
                      <ChevronRight
                        size={16}
                        aria-hidden="true"
                        className="shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:text-primary"
                      />
                    </Link>
                  </li>
                );
              })}
            </ul>
          </Card>
        ) : (
          <Card className="p-6">
            <p className="empty-detail">{t("noResults")}</p>
          </Card>
        )}
      </section>
    </article>
  );
}
