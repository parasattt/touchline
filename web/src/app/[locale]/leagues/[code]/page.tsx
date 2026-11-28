import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import { ClubBadge } from "@/components/club-badge";
import { LocalKickoff } from "@/components/local-kickoff";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { archiveHref, type ArchiveQuery } from "@/lib/data/archive";
import { readLeagueCalendar } from "@/lib/data/league-calendar";
import { isLeagueCode, parseMatchweek } from "@/lib/data/paths";
import { createExportStore, leagueCodes } from "@/lib/data/server";
import { calculateStandings } from "@/lib/league-standings";

export default async function LeaguePage({
  params,
  searchParams,
}: {
  params: Promise<{ locale: string; code: string }>;
  searchParams: Promise<ArchiveQuery>;
}) {
  const [{ locale, code }, query] = await Promise.all([params, searchParams]);
  if (!hasLocale(routing.locales, locale) || !isLeagueCode(code)) notFound();
  setRequestLocale(locale);

  const [t, f, league, status] = await Promise.all([
    getTranslations({ locale, namespace: "History" }),
    getTranslations({ locale, namespace: "Fixture" }),
    getTranslations({ locale, namespace: "Leagues" }),
    getTranslations({ locale, namespace: "Match" }),
  ]);
  const { seasons, season, weeks } = readLeagueCalendar(
    createExportStore(),
    code,
    query.season,
  );
  const requestedWeek =
    typeof query.week === "string" ? parseMatchweek(query.week) : null;
  const selected =
    weeks.find((week) => week.matchweek === requestedWeek) ??
    weeks.findLast((week) =>
      week.matches.some(
        (match) => match.status === "finished" || match.status === "live",
      ),
    ) ??
    weeks[0];
  const standings = selected
    ? calculateStandings(
        weeks
          .filter((week) => week.matchweek <= selected.matchweek)
          .flatMap((week) => week.matches),
      )
    : [];
  const number = new Intl.NumberFormat(locale);

  return (
    <article className="editorial-page">
      <nav aria-label={t("browse")} className="league-nav">
        {leagueCodes.map((item) => (
          <Link
            href={`/leagues/${item}`}
            aria-current={item === code ? "page" : undefined}
            key={item}
          >
            {league(item)}
          </Link>
        ))}
      </nav>
      <h1>{league(code)}</h1>
      {seasons.length > 0 && (
        <form method="get" className="league-filters">
          <label>
            {t("season")}
            <select name="season" defaultValue={season}>
              {seasons.map((item) => (
                <option value={item} key={item}>
                  {item.replace("-", "/")}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("week")}
            <select
              name="week"
              defaultValue={selected?.matchweek}
              disabled={!weeks.length}
            >
              {weeks.map((item) => (
                <option value={item.matchweek} key={item.matchweek}>
                  {f("week", { week: item.matchweek })}
                </option>
              ))}
            </select>
          </label>
          <button type="submit">{t("show")}</button>
        </form>
      )}

      <section className="detail-section" aria-labelledby="league-results">
        <h2 id="league-results">{t("fixtures")}</h2>
        {selected?.matches.length ? (
          <ul className="club-results">
            {selected.matches.map((match) => (
              <li key={match.id} className="league-result">
                <div className="league-result-teams">
                  {[match.home, match.away].map((club) => (
                    <Link
                      key={club.id}
                      href={archiveHref(`/clubs/${club.slug}`, selected)}
                    >
                      <ClubBadge club={club} decorative />
                      <span>{club.name}</span>
                    </Link>
                  ))}
                </div>
                <div className="league-result-details">
                  <Link
                    className="league-result-link"
                    href={archiveHref(`/matches/${match.id}`, selected)}
                  >
                    {match.result ? (
                      <span>
                        {number.format(match.result.home)}–
                        {number.format(match.result.away)}
                      </span>
                    ) : (
                      status(match.status)
                    )}
                    <span className="sr-only">
                      {t("matchBetween", {
                        home: match.home.name,
                        away: match.away.name,
                      })}
                    </span>
                  </Link>
                  <div className="text-xs text-muted-foreground">
                    {match.kickoff_utc ? (
                      <LocalKickoff value={match.kickoff_utc} locale={locale} />
                    ) : (
                      f("unavailable")
                    )}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="empty-detail">{t("noFixtures")}</p>
        )}
      </section>
      <section className="detail-section" aria-labelledby="league-standings">
        <h2 id="league-standings">{t("standings")}</h2>
        {standings.length && selected ? (
          <>
            <p
              id="standings-note"
              className="mb-3 text-sm text-muted-foreground"
            >
              {t("standingsNote", { week: selected.matchweek })}
            </p>
            <table
              className="league-standings"
              aria-labelledby="league-standings"
              aria-describedby="standings-note"
            >
              <thead>
                <tr>
                  {(
                    ["rank", "club", "played", "difference", "points"] as const
                  ).map((label) => (
                    <th key={label} scope="col">
                      {t(label)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {standings.map((row) => (
                  <tr key={row.club.id}>
                    <td>{number.format(row.rank)}</td>
                    <th scope="row">{row.club.name}</th>
                    <td>{number.format(row.played)}</td>
                    <td>{number.format(row.goalDifference)}</td>
                    <td className="font-semibold">
                      {number.format(row.points)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        ) : (
          <p className="empty-detail">{f("unavailable")}</p>
        )}
      </section>
    </article>
  );
}
