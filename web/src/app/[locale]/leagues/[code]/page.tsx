import {
  ArrowRight,
  CalendarRange,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { CSSProperties } from "react";
import { ClubBadge } from "@/components/club-badge";
import { Card, LocalTimeLabel } from "@/components/design-system";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { archiveHref, type ArchiveQuery } from "@/lib/data/archive";
import { readLeagueCalendar } from "@/lib/data/league-calendar";
import { isLeagueCode, parseMatchweek } from "@/lib/data/paths";
import {
  createExportStore,
  leagueCodes,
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

  const standings = selected
    ? calculateStandings(
        weeks
          .filter((week) => week.matchweek <= selected.matchweek)
          .flatMap((week) => week.matches),
      )
    : [];
  const number = new Intl.NumberFormat(locale);
  const signed = new Intl.NumberFormat(locale, { signDisplay: "exceptZero" });
  const theme = leagueThemes[code];

  return (
    <article className="editorial-page space-y-7">
      <nav aria-label={t("browse")} className="league-nav">
        {leagueCodes.map((item) => (
          <Link
            href={`/leagues/${item}`}
            aria-current={item === code ? "page" : undefined}
            key={item}
            className="league-nav-chip league-themed"
            style={leagueStyleVars(item) as CSSProperties}
          >
            <span
              aria-hidden="true"
              className="size-2 shrink-0 rounded-full"
              style={{
                background:
                  "linear-gradient(135deg, var(--league-from), var(--league-to))",
              }}
            />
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
          <div className="space-y-2">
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

          <Link
            href="/predictions"
            className="inline-flex min-h-11 shrink-0 items-center gap-2 self-start rounded-full border border-primary/40 bg-primary/12 px-4 text-sm font-semibold text-primary transition-colors hover:bg-primary/20 sm:self-auto"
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

            {(prevWeek || nextWeek) && season && (
              <div className="flex items-center gap-2">
                {prevWeek ? (
                  <Link
                    href={`/leagues/${code}?season=${season}&week=${prevWeek.matchweek}`}
                    className="inline-flex min-h-11 items-center gap-1 rounded-xl border border-border bg-surface/80 px-3 text-xs font-semibold text-foreground transition-colors hover:border-primary hover:text-primary"
                  >
                    <ChevronLeft size={15} aria-hidden="true" />
                    <span>{f("week", { week: prevWeek.matchweek })}</span>
                  </Link>
                ) : (
                  <button
                    type="button"
                    disabled
                    className="inline-flex min-h-11 cursor-not-allowed items-center gap-1 rounded-xl border border-dashed border-border bg-surface/50 px-3 text-xs text-muted-foreground"
                  >
                    <ChevronLeft size={15} aria-hidden="true" />
                    <span>{t("prevWeek")}</span>
                  </button>
                )}
                {nextWeek ? (
                  <Link
                    href={`/leagues/${code}?season=${season}&week=${nextWeek.matchweek}`}
                    className="inline-flex min-h-11 items-center gap-1 rounded-xl border border-border bg-surface/80 px-3 text-xs font-semibold text-foreground transition-colors hover:border-primary hover:text-primary"
                  >
                    <span>{f("week", { week: nextWeek.matchweek })}</span>
                    <ChevronRight size={15} aria-hidden="true" />
                  </Link>
                ) : (
                  <button
                    type="button"
                    disabled
                    className="inline-flex min-h-11 cursor-not-allowed items-center gap-1 rounded-xl border border-dashed border-border bg-surface/50 px-3 text-xs text-muted-foreground"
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
                            <ClubBadge club={club} decorative />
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
