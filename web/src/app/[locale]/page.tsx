import { ArrowRight, ArrowUpRight, CalendarRange } from "lucide-react";
import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import { ClubBadge } from "@/components/club-badge";
import { ClubSearch } from "@/components/club-search";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { readHomeData } from "@/lib/data/home";
import { leagueCodes, type LeagueCode } from "@/lib/data/server";

export default async function LocalePage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();

  setRequestLocale(locale);
  const [shell, t, league] = await Promise.all([
    getTranslations({ locale, namespace: "Shell" }),
    getTranslations({ locale, namespace: "Home" }),
    getTranslations({ locale, namespace: "Leagues" }),
  ]);
  const leagues = Object.fromEntries(
    leagueCodes.map((code) => [code, league(code)]),
  ) as Record<LeagueCode, string>;
  const { clubs, featured } = readHomeData();
  const kickoffFormat = new Intl.DateTimeFormat(locale, {
    timeZone: "UTC",
    weekday: "short",
    month: "short",
    day: "numeric",
  });

  return (
    <div className="home">
      <section className="home-intro">
        <h1>{shell("title")}</h1>
        <p>{shell("description")}</p>
        <div className="home-cta-row">
          <Link href="/predictions" className="home-cta-button">
            <CalendarRange size={18} aria-hidden="true" />
            <span>{t("browsePredictions")}</span>
            <ArrowRight size={17} aria-hidden="true" />
          </Link>
        </div>
        {clubs.length ? (
          <ClubSearch
            clubs={clubs}
            leagues={leagues}
            label={t("search")}
            placeholder={t("searchPlaceholder")}
            resultStatus={t("searchResults")}
            empty={t("searchEmpty")}
          />
        ) : (
          <p>{t("searchUnavailable")}</p>
        )}
      </section>
      <section className="home-section" aria-labelledby="home-leagues">
        <h2 id="home-leagues">{t("leagues")}</h2>
        <ul className="league-tiles">
          {leagueCodes.map((code) => (
            <li key={code}>
              <Link href={`/leagues/${code}`} className="league-tile">
                <span>{leagues[code]}</span>
                <ArrowUpRight size={16} aria-hidden="true" />
              </Link>
            </li>
          ))}
        </ul>
      </section>
      <section className="home-section" aria-labelledby="home-featured">
        <h2 id="home-featured">{t("featured")}</h2>
        {featured.length ? (
          <ul className="home-fixtures">
            {featured.map((item) => (
              <li key={item.id}>
                <Link href={`/matches/${item.id}`} className="home-fixture">
                  <div className="home-fixture-meta">
                    <span>{leagues[item.competition_id]}</span>
                    {item.kickoff_utc && (
                      <time dateTime={item.kickoff_utc}>
                        {kickoffFormat.format(new Date(item.kickoff_utc))}
                      </time>
                    )}
                  </div>
                  {[item.home, item.away].map((club, index) => (
                    <div key={club.id} className="home-fixture-team">
                      <ClubBadge club={club} decorative />
                      <span>{club.short_name}</span>
                      {item.prediction && (
                        <span className="home-fixture-score">
                          {index === 0
                            ? item.prediction.predicted_score.home
                            : item.prediction.predicted_score.away}
                        </span>
                      )}
                    </div>
                  ))}
                  <span className="home-fixture-caption">
                    {item.prediction
                      ? t("predictedScore")
                      : t("predictionUnavailable")}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">{t("featuredEmpty")}</p>
        )}
      </section>
    </div>
  );
}
