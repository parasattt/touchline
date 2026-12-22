import {
  ArrowRight,
  CalendarRange,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { CSSProperties } from "react";
import { ClubBadge } from "@/components/club-badge";
import { Card, LocalTimeLabel } from "@/components/design-system";
import { LeagueLogo } from "@/components/league-logo";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { archiveHref, type ArchiveQuery } from "@/lib/data/archive";
import { readLeagueCalendar } from "@/lib/data/league-calendar";
import { isLeagueCode, parseMatchweek } from "@/lib/data/paths";
import {
  createExportStore,
  domesticLeagueCodes,
  europeanCupCodes,
  readAvailableExport,
} from "@/lib/data/server";
import { calculateStandings } from "@/lib/league-standings";
import { leagueStyleVars, leagueThemes } from "@/lib/league-theme";
import { pageMetadata } from "@/lib/seo";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string; code: string }>;
}) {
  const { locale, code } = await params;
  if (!hasLocale(routing.locales, locale) || !isLeagueCode(code)) notFound();
  const t = await getTranslations({ locale, namespace: "Leagues" });
  return pageMetadata(locale, `/leagues/${code}`, t(code));
}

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

  const [t, f, league, status, model] = await Promise.all([
    getTranslations({ locale, namespace: "History" }),
    getTranslations({ locale, namespace: "Fixture" }),
    getTranslations({ locale, namespace: "Leagues" }),
    getTranslations({ locale, namespace: "Match" }),
    getTranslations({ locale, namespace: "Model" }),
  ]);
  const store = createExportStore();
  const { seasons, season, weeks } = readLeagueCalendar(
    store,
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
  const selectedIndex = selected
    ? weeks.findIndex((week) => week.matchweek === selected.matchweek)
    : -1;
  const prevWeek = selectedIndex > 0 ? weeks[selectedIndex - 1] : null;
  const nextWeek =
    selectedIndex >= 0 && selectedIndex < weeks.length - 1
      ? weeks[selectedIndex + 1]
      : null;

  const isLatestSeason = Boolean(season && seasons[0] === season);

  const leaguePhaseCap =
    code === "CL" || code === "EL" ? 8 : code === "ECL" ? 6 : null;
  const standings = selected
    ? calculateStandings(
        weeks
          .filter(
            (week) =>
              week.matchweek <= selected.matchweek &&
              (leaguePhaseCap === null || week.matchweek <= leaguePhaseCap),
          )
          .flatMap((week) => week.matches),
      )
    : [];
  const number = new Intl.NumberFormat(locale);
  const signed = new Intl.NumberFormat(locale, { signDisplay: "exceptZero" });
  const theme = leagueThemes[code];

  return (
    <article className="editorial-page space-y-7">
      <nav aria-label={t("browse")} className="league-nav">
        {domesticLeagueCodes.map((item) => (
          <Link
            href={`/leagues/${item}`}
            aria-current={item === code ? "page" : undefined}
            key={item}
            className="league-nav-chip league-themed"
            style={leagueStyleVars(item) as CSSProperties}
          >
            <LeagueLogo code={item} className="size-5 rounded-full p-0.5" />
            <span>{league(item)}</span>
          </Link>
        ))}
        <span
          aria-hidden="true"
          className="hidden h-7 w-px self-center bg-border/80 sm:inline-block"
        />
        {europeanCupCodes.map((item) => (
          <Link
            href={`/leagues/${item}`}
            aria-current={item === code ? "page" : undefined}
            key={item}
            className="league-nav-chip league-themed"
            style={leagueStyleVars(item) as CSSProperties}
          >
            <LeagueLogo code={item} className="size-5 rounded-full p-0.5" />
            <span>{league(item)}</span>
          </Link>
        ))}
      </nav>

      <header
        className="league-hero league-themed"
        style={leagueStyleVars(code) as CSSProperties}
      >
        <div className="league-hero-strip" aria-hidden="true" />
        <div className="league-hero-glow" aria-hidden="true" />
        <svg
          aria-hidden="true"
          viewBox="0 0 420 200"
          fill="none"
          className="pointer-events-none absolute inset-y-0 end-0 hidden h-full w-auto opacity-[0.09] sm:block dark:opacity-[0.14]"
        >
          <rect
            x="24"
            y="14"
            width="380"
            height="172"
            rx="12"
            stroke="currentColor"
            strokeWidth="1.4"
          />
          <circle
            cx="150"
            cy="100"
            r="46"
            stroke="currentColor"
            strokeWidth="1.4"
          />
          <rect
            x="310"
            y="48"
            width="94"
            height="104"
            stroke="currentColor"
            strokeWidth="1.4"
          />
        </svg>

        <div className="relative flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div className="flex items-center gap-4">
            <LeagueLogo
              code={code}
              className="league-hero-logo size-14 shrink-0 rounded-2xl p-2 sm:size-16"
            />
            <div className="min-w-0 space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="ds-pill ds-pill-league league-themed">
                  {theme.shortLabel}
                </span>
                {season && (
                  <span className="ds-pill ds-pill-neutral">
                    {season.replace("-", "/")}
                  </span>
                )}
                {selected && (
                  <span className="ds-pill ds-pill-neutral">
                    {f("week", { week: selected.matchweek })}
                  </span>
                )}
              </div>
              <h1>{league(code)}</h1>
            </div>
          </div>

          <Link
            href="/predictions"
            className="btn-3d-primary inline-flex min-h-11 shrink-0 items-center gap-2 self-start rounded-full px-5 text-sm font-bold sm:self-auto"
          >
            <CalendarRange size={15} aria-hidden="true" />
            <span>{t("viewPredictions")}</span>
            <ArrowRight size={14} aria-hidden="true" />
          </Link>
        </div>
      </header>

      {seasons.length > 0 && (
        <Card className="p-4 sm:p-5">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
            <form method="get" className="league-filters !mt-0">
              <label>
                <span>{t("season")}</span>
                <span className="tactile-select-wrap">
                  <select
                    key={season ?? "none"}
                    name="season"
                    defaultValue={season}
                    className="tactile-select appearance-none"
                  >
                    {seasons.map((item) => (
                      <option value={item} key={item}>
                        {item.replace("-", "/")}
                      </option>
                    ))}
                  </select>
                  <span className="tactile-select-chevron" aria-hidden="true">
                    <ChevronDown size={15} />
                  </span>
                </span>
              </label>
              <label>
                <span>{t("week")}</span>
                <span className="tactile-select-wrap">
                  <select
                    key={`${season ?? "none"}-${selected?.matchweek ?? "none"}`}
                    name="week"
                    defaultValue={selected?.matchweek}
                    disabled={!weeks.length}
                    className="tactile-select appearance-none"
                  >
                    {weeks.map((item) => (
                      <option value={item.matchweek} key={item.matchweek}>
                        {f("week", { week: item.matchweek })}
                      </option>
                    ))}
                  </select>
                  <span className="tactile-select-chevron" aria-hidden="true">
                    <ChevronDown size={15} />
                  </span>
                </span>
              </label>
              <button type="submit" className="btn-3d-primary">
                {t("show")}
              </button>
            </form>

            {(prevWeek || nextWeek) && season && (
              <div className="flex items-center gap-2.5">
                {prevWeek ? (
                  <Link
                    href={`/leagues/${code}?season=${season}&week=${prevWeek.matchweek}`}
                    className="btn-3d-surface group inline-flex min-h-11 items-center gap-1.5 rounded-xl px-3.5 text-xs font-semibold text-foreground"
                  >
                    <ChevronLeft
                      size={15}
                      aria-hidden="true"
                      className="transition-transform group-hover:-translate-x-0.5"
                    />
                    <span>{f("week", { week: prevWeek.matchweek })}</span>
                  </Link>
                ) : (
                  <button
                    type="button"
                    disabled
                    className="inline-flex min-h-11 cursor-not-allowed items-center gap-1.5 rounded-xl border border-dashed border-border bg-surface/50 px-3.5 text-xs text-muted-foreground opacity-65"
                  >
                    <ChevronLeft size={15} aria-hidden="true" />
                    <span>{t("prevWeek")}</span>
                  </button>
                )}
                {nextWeek ? (
                  <Link
                    href={`/leagues/${code}?season=${season}&week=${nextWeek.matchweek}`}
                    className="btn-3d-surface group inline-flex min-h-11 items-center gap-1.5 rounded-xl px-3.5 text-xs font-semibold text-foreground"
                  >
                    <span>{f("week", { week: nextWeek.matchweek })}</span>
                    <ChevronRight
                      size={15}
                      aria-hidden="true"
                      className="transition-transform group-hover:translate-x-0.5"
                    />
                  </Link>
                ) : (
                  <button
                    type="button"
                    disabled
                    className="inline-flex min-h-11 cursor-not-allowed items-center gap-1.5 rounded-xl border border-dashed border-border bg-surface/50 px-3.5 text-xs text-muted-foreground opacity-65"
                  >
                    <span>{t("nextWeek")}</span>
                    <ChevronRight size={15} aria-hidden="true" />
                  </button>
                )}
              </div>
            )}
          </div>
        </Card>
      )}

      <section
        className="detail-section !mt-0"
        aria-labelledby="league-results"
      >
        <h2 id="league-results">{t("fixtures")}</h2>
        {selected?.matches.length ? (
          <Card className="overflow-hidden">
            <ul className="divide-y divide-border/80">
              {selected.matches.map((match) => {
                const detail =
                  isLatestSeason && match.status === "scheduled"
                    ? readAvailableExport(() => store.match(match.id))
                    : null;
                const forecast = detail?.prediction ?? null;
                return (
                  <li key={match.id}>
                    <Link
                      href={archiveHref(`/matches/${match.id}`, selected)}
                      className="league-result group"
                    >
                      <span className="sr-only">
                        {t("matchBetween", {
                          home: match.home.name,
                          away: match.away.name,
                        })}
                      </span>
                      <div className="league-result-teams">
                        {[match.home, match.away].map((club) => (
                          <span key={club.id} className="league-result-team">
                            <ClubBadge
                              club={club}
                              decorative
                              className="size-9"
                            />
                            <span className="truncate">{club.name}</span>
                          </span>
                        ))}
                      </div>
                      <div className="league-result-details">
                        <span className="league-result-pill">
                          {match.result ? (
                            <span className="font-display text-base font-bold text-foreground">
                              {number.format(match.result.home)}–
                              {number.format(match.result.away)}
                            </span>
                          ) : (
                            <span className="flex items-center gap-1.5">
                              <span className="text-xs font-semibold text-primary">
                                {status(match.status)}
                              </span>
                              {forecast && (
                                <span
                                  className="rounded-md bg-primary/15 px-1.5 py-0.5 font-display text-xs font-bold text-primary"
                                  title={model("likelyScore")}
                                >
                                  {number.format(forecast.predicted_score.home)}
                                  –
                                  {number.format(forecast.predicted_score.away)}
                                </span>
                              )}
                            </span>
                          )}
                          <ChevronRight
                            size={14}
                            aria-hidden="true"
                            className="shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:text-primary"
                          />
                        </span>
                        <div className="mt-1 text-xs text-muted-foreground">
                          {match.kickoff_utc ? (
                            <LocalTimeLabel
                              value={match.kickoff_utc}
                              locale={locale}
                              mode="datetime"
                            />
                          ) : (
                            f("unavailable")
                          )}
                        </div>
                      </div>
                    </Link>
                  </li>
                );
              })}
            </ul>
          </Card>
        ) : (
          <Card className="p-6">
            <p className="empty-detail">{t("noFixtures")}</p>
          </Card>
        )}
      </section>

      <section
        className="detail-section !mt-0"
        aria-labelledby="league-standings"
      >
        <h2 id="league-standings">{t("standings")}</h2>
        {standings.length && selected ? (
          <Card className="overflow-hidden">
            <p
              id="standings-note"
              className="border-b border-border/80 bg-surface/60 px-4 py-3 text-xs text-muted-foreground sm:px-5 sm:text-sm"
            >
              {t("standingsNote", { week: selected.matchweek })}
            </p>
            <div className="overflow-x-auto">
              <table
                className="league-standings"
                aria-labelledby="league-standings"
                aria-describedby="standings-note"
              >
                <thead>
                  <tr>
                    {(
                      [
                        "rank",
                        "club",
                        "played",
                        "difference",
                        "points",
                      ] as const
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
                      <td className="font-display font-bold text-muted-foreground">
                        {number.format(row.rank)}
                      </td>
                      <th scope="row" className="font-semibold">
                        <Link
                          href={archiveHref(
                            `/clubs/${row.club.slug}`,
                            selected,
                          )}
                          className="inline-flex items-center gap-2.5 text-foreground hover:text-primary"
                        >
                          <ClubBadge
                            club={row.club}
                            decorative
                            className="size-7 rounded-lg text-[10px]"
                          />
                          <span>{row.club.name}</span>
                        </Link>
                      </th>
                      <td>{number.format(row.played)}</td>
                      <td>{signed.format(row.goalDifference)}</td>
                      <td className="font-display text-base font-bold text-primary">
                        {number.format(row.points)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        ) : (
          <Card className="p-6">
            <p className="empty-detail">{f("unavailable")}</p>
          </Card>
        )}
      </section>
    </article>
  );
}
