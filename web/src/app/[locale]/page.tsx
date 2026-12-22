import {
  ArrowRight,
  ArrowUpRight,
  BarChart3,
  CalendarRange,
  Database,
  Scale,
} from "lucide-react";
import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { CSSProperties } from "react";
import { ClubSearch } from "@/components/club-search";
import { Card, FadeIn, MatchCard } from "@/components/design-system";
import { LeagueLogo } from "@/components/league-logo";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { readHomeData } from "@/lib/data/home";
import {
  domesticLeagueCodes,
  europeanCupCodes,
  leagueCodes,
  type LeagueCode,
} from "@/lib/data/server";
import { leagueStyleVars, leagueThemes } from "@/lib/league-theme";
import { getMatchCardLabels } from "@/lib/match-card-labels";
import { pageMetadata } from "@/lib/seo";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const t = await getTranslations({ locale, namespace: "Shell" });
  return {
    ...pageMetadata(locale, "", "Touchline", t("description")),
    title: { absolute: "Touchline" },
  };
}

export default async function LocalePage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();

  setRequestLocale(locale);
  const [shell, t, league, model, cardLabels] = await Promise.all([
    getTranslations({ locale, namespace: "Shell" }),
    getTranslations({ locale, namespace: "Home" }),
    getTranslations({ locale, namespace: "Leagues" }),
    getTranslations({ locale, namespace: "Model" }),
    getMatchCardLabels(locale),
  ]);

  const leagues = Object.fromEntries(
    leagueCodes.map((code) => [code, league(code)]),
  ) as Record<LeagueCode, string>;

  const { clubs, nextUp, leagueCounts, totalUpcoming, modelCard } =
    readHomeData();
  const compactNextUp = nextUp.map((item) => ({
    ...item,
    venue: null,
    season: "",
    matchweek: 0,
    searchText: "",
    home: { ...item.home, slug: "" },
    away: { ...item.away, slug: "" },
  }));

  const percent = new Intl.NumberFormat(locale, {
    style: "percent",
    maximumFractionDigits: 1,
  });
  const integer = new Intl.NumberFormat(locale);

  const outcomeOneIn =
    modelCard && modelCard.headline_metrics.outcome_accuracy > 0
      ? Math.round(1 / modelCard.headline_metrics.outcome_accuracy)
      : null;
  const exactOneIn =
    modelCard && modelCard.headline_metrics.exact_score_top1_hit_rate > 0
      ? Math.round(1 / modelCard.headline_metrics.exact_score_top1_hit_rate)
      : null;

  const howSteps = [
    {
      number: "01",
      icon: Database,
      title: t("howStep1Title"),
      body: t("howStep1Body"),
    },
    {
      number: "02",
      icon: BarChart3,
      title: t("howStep2Title"),
      body: t("howStep2Body"),
    },
    {
      number: "03",
      icon: Scale,
      title: t("howStep3Title"),
      body: t("howStep3Body"),
    },
  ];

  return (
    <div className="home space-y-10 pt-5 sm:space-y-14 sm:pt-8">
      <section className="home-hero">
        <div className="home-hero-art" aria-hidden="true">
          <div className="home-hero-glow" />
          <svg
            viewBox="0 0 1120 420"
            fill="none"
            preserveAspectRatio="xMidYMid slice"
            className="home-hero-pitch"
          >
            <rect
              x="28"
              y="24"
              width="1064"
              height="372"
              rx="18"
              stroke="currentColor"
              strokeWidth="1.25"
            />
            <line
              x1="560"
              y1="24"
              x2="560"
              y2="396"
              stroke="currentColor"
              strokeWidth="1.25"
            />
            <circle
              cx="560"
              cy="210"
              r="76"
              stroke="currentColor"
              strokeWidth="1.25"
            />
            <circle cx="560" cy="210" r="4" fill="currentColor" />
            <rect
              x="28"
              y="108"
              width="148"
              height="204"
              stroke="currentColor"
              strokeWidth="1.25"
            />
            <rect
              x="944"
              y="108"
              width="148"
              height="204"
              stroke="currentColor"
              strokeWidth="1.25"
            />
            <path
              d="M176 154 A68 68 0 0 1 176 266"
              stroke="currentColor"
              strokeWidth="1.25"
            />
            <path
              d="M944 154 A68 68 0 0 0 944 266"
              stroke="currentColor"
              strokeWidth="1.25"
            />
          </svg>
        </div>

        <div className="relative z-10 mx-auto max-w-3xl text-center">
          <p className="inline-flex items-center gap-2 rounded-full border border-primary/35 bg-primary/12 px-3.5 py-1 text-xs font-semibold tracking-wide text-primary">
            <CalendarRange size={14} aria-hidden="true" />
            <span>{t("heroEyebrow")}</span>
          </p>

          <h1 className="mt-4">{shell("title")}</h1>
          <p className="home-hero-subtitle">{shell("description")}</p>

          {clubs.length ? (
            <ClubSearch
              leagues={leagues}
              label={t("search")}
              placeholder={t("searchPlaceholder")}
              resultStatus={t("searchResults")}
              empty={t("searchEmpty")}
            />
          ) : (
            <p className="mt-6 text-sm text-muted-foreground">
              {t("searchUnavailable")}
            </p>
          )}

          <div className="home-cta-row">
            <Link
              href="/predictions"
              className="home-cta-button btn-3d-primary group"
            >
              <CalendarRange size={18} aria-hidden="true" />
              <span>{t("browsePredictions")}</span>
              {totalUpcoming > 0 && (
                <span className="rounded-full bg-primary-foreground/15 px-2.5 py-0.5 text-xs font-bold">
                  {integer.format(totalUpcoming)}
                </span>
              )}
              <ArrowRight
                size={17}
                aria-hidden="true"
                className="transition-transform group-hover:translate-x-1"
              />
            </Link>
          </div>
        </div>
      </section>

      <section className="home-section" aria-labelledby="home-next-up">
        <div className="mb-4 flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 id="home-next-up" className="!mb-1">
              {t("nextUp")}
            </h2>
            <p className="text-sm text-muted-foreground">
              {t("nextUpSubtitle")}
            </p>
          </div>
        </div>

        {compactNextUp.length ? (
          <ul className="home-rail">
            {compactNextUp.map((item, index) => (
              <li key={item.id} className="home-rail-item">
                <MatchCard
                  item={item}
                  locale={locale}
                  labels={cardLabels}
                  immediate={index < 3}
                  kickoffMode="datetime"
                />
              </li>
            ))}
          </ul>
        ) : (
          <Card className="p-6">
            <p className="text-sm text-muted-foreground">
              {t("featuredEmpty")}
            </p>
          </Card>
        )}
      </section>

      <section className="home-section" aria-labelledby="home-leagues">
        <div className="mb-4">
          <h2 id="home-leagues" className="!mb-1">
            {t("leagues")}
          </h2>
          <p className="text-sm text-muted-foreground">
            {t("leaguesSubtitle")}
          </p>
        </div>

        <ul className="league-tiles">
          {domesticLeagueCodes.map((code) => {
            const count = leagueCounts[code];
            const theme = leagueThemes[code];
            return (
              <li key={code}>
                <Link
                  href={`/leagues/${code}`}
                  className="league-tile-card league-themed group"
                  style={leagueStyleVars(code) as CSSProperties}
                >
                  <span className="league-tile-strip" aria-hidden="true" />
                  <span className="league-tile-glow" aria-hidden="true" />
                  <span className="relative flex items-center justify-between gap-2">
                    <span className="flex items-center gap-2">
                      <LeagueLogo
                        code={code}
                        className="size-9 rounded-xl p-1.5 transition-transform duration-200 group-hover:scale-105"
                      />
                      <span className="league-code-chip">
                        {theme.shortLabel}
                      </span>
                    </span>
                    <ArrowUpRight
                      size={16}
                      aria-hidden="true"
                      className="text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-foreground"
                    />
                  </span>
                  <span className="relative mt-4 block font-display text-base font-bold tracking-tight text-foreground sm:text-lg">
                    {leagues[code]}
                  </span>
                  {count > 0 && (
                    <span className="relative mt-1 block text-xs text-muted-foreground">
                      {t("leagueUpcoming", { count })}
                    </span>
                  )}
                </Link>
              </li>
            );
          })}
        </ul>
      </section>

      <section className="home-section" aria-labelledby="home-european-cups">
        <div className="mb-4">
          <h2 id="home-european-cups" className="!mb-1">
            {t("europeanCups")}
          </h2>
          <p className="text-sm text-muted-foreground">
            {t("europeanCupsSubtitle")}
          </p>
        </div>

        <ul className="grid gap-3.5 sm:grid-cols-3">
          {europeanCupCodes.map((code) => {
            const count = leagueCounts[code];
            const theme = leagueThemes[code];
            return (
              <li key={code}>
                <Link
                  href={`/leagues/${code}`}
                  className="league-tile-card league-themed group !min-h-36"
                  style={leagueStyleVars(code) as CSSProperties}
                >
                  <span className="league-tile-strip" aria-hidden="true" />
                  <span className="league-tile-glow" aria-hidden="true" />
                  <span className="relative flex items-center justify-between gap-2">
                    <span className="flex items-center gap-2.5">
                      <LeagueLogo
                        code={code}
                        className="size-11 rounded-xl p-1.5 transition-transform duration-200 group-hover:scale-105"
                      />
                      <span className="league-code-chip">
                        {theme.shortLabel}
                      </span>
                    </span>
                    <ArrowUpRight
                      size={18}
                      aria-hidden="true"
                      className="text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-foreground"
                    />
                  </span>
                  <span className="relative mt-4 block font-display text-lg font-extrabold tracking-tight text-foreground sm:text-xl">
                    {leagues[code]}
                  </span>
                  {count > 0 && (
                    <span className="relative mt-1 block text-xs font-medium text-muted-foreground">
                      {t("leagueUpcoming", { count })}
                    </span>
                  )}
                </Link>
              </li>
            );
          })}
        </ul>
      </section>

      <FadeIn>
        <section className="home-section" aria-labelledby="home-trust">
          <Card className="overflow-hidden p-5 sm:p-8">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
              <div className="max-w-2xl space-y-1.5">
                <p className="text-xs font-semibold tracking-widest text-primary uppercase">
                  {t("trustEyebrow")}
                </p>
                <h2 id="home-trust" className="!mb-0">
                  {t("trustTitle")}
                </h2>
                <p className="text-sm leading-relaxed text-muted-foreground">
                  {t("trustSubtitle")}
                </p>
              </div>
              <Link
                href="/about-the-model"
                className="btn-3d-surface group inline-flex min-h-11 shrink-0 items-center gap-2 self-start rounded-full px-5 text-sm font-semibold text-primary sm:self-auto"
              >
                <span>{t("trustCta")}</span>
                <ArrowRight
                  size={15}
                  aria-hidden="true"
                  className="transition-transform group-hover:translate-x-0.5"
                />
              </Link>
            </div>

            {modelCard ? (
              <dl className="mt-6 grid gap-3.5 sm:grid-cols-3">
                <div className="trust-stat-card">
                  <dt className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                    {model("outcomeAccuracy")}
                  </dt>
                  <dd className="mt-2 font-display text-3xl font-bold text-primary sm:text-4xl">
                    {percent.format(
                      modelCard.headline_metrics.outcome_accuracy,
                    )}
                  </dd>
                  <dd className="mt-1.5 text-xs leading-relaxed text-muted-foreground">
                    {outcomeOneIn
                      ? t("trustOutcomeRatio", {
                          ratio: outcomeOneIn,
                          baseline: percent.format(
                            modelCard.headline_metrics.always_home_win_accuracy,
                          ),
                        })
                      : model("baselineContext", {
                          percent: percent.format(
                            modelCard.headline_metrics.always_home_win_accuracy,
                          ),
                        })}
                  </dd>
                </div>

                <div className="trust-stat-card">
                  <dt className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                    {model("exactScoreAccuracy")}
                  </dt>
                  <dd className="mt-2 font-display text-3xl font-bold text-foreground sm:text-4xl">
                    {percent.format(
                      modelCard.headline_metrics.exact_score_top1_hit_rate,
                    )}
                  </dd>
                  <dd className="mt-1.5 text-xs leading-relaxed text-muted-foreground">
                    {exactOneIn
                      ? t("trustExactRatio", {
                          ratio: exactOneIn,
                          topThree: percent.format(
                            modelCard.headline_metrics
                              .exact_score_top3_hit_rate,
                          ),
                        })
                      : model("topThreeAccuracy")}
                  </dd>
                </div>

                <div className="trust-stat-card">
                  <dt className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                    {t("trustTestedLabel")}
                  </dt>
                  <dd className="mt-2 font-display text-3xl font-bold text-foreground sm:text-4xl">
                    {integer.format(
                      modelCard.backtest_window.matches_evaluated,
                    )}
                  </dd>
                  <dd className="mt-1.5 text-xs leading-relaxed text-muted-foreground">
                    {t("trustTestedDetail", {
                      seasons: modelCard.backtest_window.seasons
                        .map((s) => s.replace("-", "/"))
                        .join(" · "),
                    })}
                  </dd>
                </div>
              </dl>
            ) : (
              <p className="mt-5 text-sm text-muted-foreground">
                {model("unavailable")}
              </p>
            )}
          </Card>
        </section>
      </FadeIn>

      <FadeIn>
        <section className="home-section" aria-labelledby="home-how">
          <div className="mb-5">
            <h2 id="home-how" className="!mb-1">
              {t("howTitle")}
            </h2>
            <p className="text-sm text-muted-foreground">{t("howSubtitle")}</p>
          </div>
          <ol className="grid gap-3.5 md:grid-cols-3">
            {howSteps.map(({ number, icon: Icon, title, body }) => (
              <li key={number}>
                <Card className="flex h-full flex-col gap-3 p-5">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex size-10 items-center justify-center rounded-xl border border-primary/35 bg-primary/12 text-primary">
                      <Icon size={18} aria-hidden="true" />
                    </span>
                    <span className="font-display text-sm font-bold tracking-widest text-muted-foreground">
                      {number}
                    </span>
                  </div>
                  <h3 className="font-display text-lg font-bold tracking-tight text-foreground">
                    {title}
                  </h3>
                  <p className="text-sm leading-relaxed text-muted-foreground">
                    {body}
                  </p>
                </Card>
              </li>
            ))}
          </ol>
        </section>
      </FadeIn>
    </div>
  );
}
