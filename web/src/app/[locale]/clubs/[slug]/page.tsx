import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import { ClubBadge } from "@/components/club-badge";
import { LocalKickoff } from "@/components/local-kickoff";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import {
  archiveHref,
  readArchiveWeek,
  type ArchiveQuery,
} from "@/lib/data/archive";
import { isClubSlug } from "@/lib/data/paths";
import { createExportStore, readAvailableExport } from "@/lib/data/server";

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

  const [t, league, fixtureLabel] = await Promise.all([
    getTranslations({ locale, namespace: "Club" }),
    getTranslations({ locale, namespace: "Leagues" }),
    getTranslations({ locale, namespace: "Fixture" }),
  ]);
  const number = new Intl.NumberFormat(locale);

  return (
    <article className="editorial-page">
      <header className="club-heading">
        <ClubBadge club={profile} decorative className="club-heading-badge" />
        <div>
          <Link
            href={
              archive
                ? archiveHref(`/leagues/${profile.league}`, archive)
                : `/leagues/${profile.league}`
            }
            className="text-sm text-primary hover:underline"
          >
            {league(profile.league)}
          </Link>
          {club && (
            <span className="ms-2 text-sm text-muted-foreground">
              {club.season.replace("-", "/")}
            </span>
          )}
          <h1>{profile.name}</h1>
        </div>
      </header>
      <div className="club-summary">
        <section className="score-panel" aria-labelledby="club-standing">
          <h2 id="club-standing">{t("standing")}</h2>
          {club?.standing ? (
            <dl className="flex flex-wrap items-baseline gap-x-5 gap-y-2">
              <div className="flex items-baseline gap-2">
                <dt className="text-sm text-muted-foreground">
                  {t("position")}
                </dt>
                <dd className="text-3xl font-semibold text-primary">
                  {number.format(club.standing.rank)}
                </dd>
              </div>
              <div className="flex items-baseline gap-2">
                <dt className="text-sm text-muted-foreground">{t("points")}</dt>
                <dd className="text-lg font-semibold">
                  {number.format(club.standing.points)}
                </dd>
              </div>
            </dl>
          ) : (
            <p>{fixtureLabel("unavailable")}</p>
          )}
        </section>
        <section className="score-panel" aria-labelledby="club-form">
          <h2 id="club-form">{t("form")}</h2>
          {club?.last_5_form.length ? (
            <ol className="club-form">
              {club.last_5_form.slice(0, 5).map((form, index) => (
                <li key={index} className="form-chip" data-result={form}>
                  <abbr title={t(`form${form}`)} aria-hidden="true">
                    {t(`formShort${form}`)}
                  </abbr>
                  <span className="sr-only">{t(`form${form}`)}</span>
                </li>
              ))}
            </ol>
          ) : (
            <p>{fixtureLabel("unavailable")}</p>
          )}
        </section>
      </div>
      <section className="detail-section" aria-labelledby="club-upcoming">
        <h2 id="club-upcoming">{t("upcoming")}</h2>
        {club?.next_fixtures.length ? (
          <ul className="club-fixtures">
            {club.next_fixtures
              .slice(0, 3)
              .map(({ fixture, prediction_preview: preview }) => {
                const isHome = fixture.home.id === profile.id;
                const opponent = isHome ? fixture.away : fixture.home;
                return (
                  <li key={fixture.id} className="score-panel">
                    <p className="text-sm text-muted-foreground">
                      {fixtureLabel("week", { week: fixture.matchweek })} ·{" "}
                      {fixtureLabel(isHome ? "home" : "away")}
                      {fixture.status === "postponed" &&
                        ` · ${fixtureLabel("postponed")}`}
                    </p>
                    <Link
                      href={`/matches/${fixture.id}`}
                      className="club-opponent"
                    >
                      <ClubBadge club={opponent} decorative />
                      <span>{opponent.name}</span>
                    </Link>
                    <dl className="fixture-details">
                      <dt>{fixtureLabel("kickoff")}</dt>
                      <dd>
                        {fixture.kickoff_utc ? (
                          <LocalKickoff
                            value={fixture.kickoff_utc}
                            locale={locale}
                          />
                        ) : (
                          fixtureLabel("unavailable")
                        )}
                      </dd>
                      <dt>{fixtureLabel("venue")}</dt>
                      <dd>{fixture.venue ?? fixtureLabel("unavailable")}</dd>
                      <dt>{fixtureLabel("prediction")}</dt>
                      <dd>
                        {preview
                          ? fixtureLabel("predictionPreview", {
                              home: preview.predicted_score.home,
                              away: preview.predicted_score.away,
                              confidence: preview.confidence,
                            })
                          : fixtureLabel("unavailable")}
                      </dd>
                    </dl>
                  </li>
                );
              })}
          </ul>
        ) : (
          <p className="empty-detail">{t("noUpcoming")}</p>
        )}
      </section>
      <section className="detail-section" aria-labelledby="club-results">
        <h2 id="club-results">{t("results")}</h2>
        {club?.recent_results.length ? (
          <ul className="club-results">
            {club.recent_results.map((match) => {
              const isHome = match.home.id === profile.id;
              const opponent = isHome ? match.away : match.home;
              const score =
                number.format(match.result.home) +
                "–" +
                number.format(match.result.away);
              return (
                <li key={match.id}>
                  <Link href={`/matches/${match.id}`} className="club-result">
                    <ClubBadge club={opponent} decorative />
                    <span>
                      {opponent.name}
                      <small>
                        {fixtureLabel(isHome ? "home" : "away")} ·{" "}
                        {fixtureLabel("week", { week: match.matchweek })}
                      </small>
                    </span>
                    <span className="club-result-score" aria-hidden="true">
                      {score}
                    </span>
                    <span className="sr-only">
                      {fixtureLabel("resultScore", {
                        home: match.result.home,
                        away: match.result.away,
                      })}
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="empty-detail">{t("noResults")}</p>
        )}
      </section>
    </article>
  );
}
