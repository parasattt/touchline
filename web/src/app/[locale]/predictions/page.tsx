import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import { routing } from "@/i18n/routing";
import { readUpcomingPredictions } from "@/lib/data/predictions";
import { leagueCodes, type LeagueCode } from "@/lib/data/server";
import { PredictionsHub, type PredictionsHubLabels } from "./predictions-hub";

export default async function PredictionsPage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale);

  const [t, league, model, match, fixture] = await Promise.all([
    getTranslations({ locale, namespace: "Predictions" }),
    getTranslations({ locale, namespace: "Leagues" }),
    getTranslations({ locale, namespace: "Model" }),
    getTranslations({ locale, namespace: "Match" }),
    getTranslations({ locale, namespace: "Fixture" }),
  ]);

  const { fixtures, snapshot } = readUpcomingPredictions();
  const compactFixtures = fixtures.map((item) => ({
    ...item,
    venue: null,
    season: "",
    matchweek: 0,
    home: { ...item.home, slug: "" },
    away: { ...item.away, slug: "" },
  }));
  const leagues = Object.fromEntries(
    leagueCodes.map((code) => [code, league(code)]),
  ) as Record<LeagueCode, string>;

  const utcFormat = new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  });

  const labels: PredictionsHubLabels = {
    filterByLeague: t("filterByLeague"),
    allLeagues: t("allLeagues"),
    clubFilterLabel: t("clubFilterLabel"),
    clubFilterPlaceholder: t("clubFilterPlaceholder"),
    clearFilter: t("clearFilter"),
    sortBy: t("sortBy"),
    sortTime: t("sortTime"),
    sortConfidence: t("sortConfidence"),
    today: t("today"),
    tomorrow: t("tomorrow"),
    dateTbd: t("dateTbd"),
    showingCount: String(t.raw("showingCount")),
    predictedSummary: String(t.raw("predictedSummary")),
    emptyNoData: t("emptyNoData"),
    emptyFiltered: t("emptyFiltered"),
    resetFilters: t("resetFilters"),
    confidenceOrderHeading: t("confidenceOrderHeading"),
    showMore: String(t.raw("showMore")),
    card: {
      leagues,
      likelyScore: model("likelyScore"),
      likelyScoreWithChance: String(t.raw("likelyScoreWithChance")),
      notAvailableYet: t("notAvailableYet"),
      postponed: fixture("postponed"),
      kickoffTbd: t("kickoffTbd"),
      template: model("template"),
      probabilitiesAria: match("probabilities"),
      homeShort: t("homeShort"),
      drawShort: t("drawShort"),
      awayShort: t("awayShort"),
      tiers: {
        low: model("tier.low"),
        medium: model("tier.medium"),
        high: model("tier.high"),
      },
      confidenceOnly: String(t.raw("confidenceOnly")),
    },
  };

  return (
    <article className="editorial-page space-y-6">
      <header className="relative overflow-hidden rounded-3xl border border-border bg-card/75 p-5 sm:p-8">
        <svg
          aria-hidden="true"
          viewBox="0 0 640 220"
          fill="none"
          className="pointer-events-none absolute inset-y-0 end-0 hidden h-full w-auto opacity-[0.09] sm:block dark:opacity-[0.14]"
        >
          <rect
            x="24"
            y="14"
            width="592"
            height="192"
            rx="12"
            stroke="currentColor"
            strokeWidth="1.5"
          />
          <line
            x1="320"
            y1="14"
            x2="320"
            y2="206"
            stroke="currentColor"
            strokeWidth="1.5"
          />
          <circle
            cx="320"
            cy="110"
            r="46"
            stroke="currentColor"
            strokeWidth="1.5"
          />
          <rect
            x="512"
            y="52"
            width="104"
            height="116"
            stroke="currentColor"
            strokeWidth="1.5"
          />
        </svg>

        <div className="relative max-w-2xl space-y-2.5">
          <p className="text-xs font-semibold tracking-widest text-primary uppercase">
            {t("eyebrow")}
          </p>
          <h1>{t("title")}</h1>
          <p className="text-sm leading-relaxed text-muted-foreground sm:text-base">
            {t("subtitle")}
          </p>
          {snapshot && (
            <p className="pt-1 text-xs text-muted-foreground">
              {match("snapshot")} ·{" "}
              <time dateTime={snapshot.generated_at}>
                {utcFormat.format(new Date(snapshot.generated_at))} UTC
              </time>
            </p>
          )}
        </div>
      </header>

      <PredictionsHub
        fixtures={compactFixtures}
        snapshotIso={snapshot?.generated_at ?? null}
        locale={locale}
        labels={labels}
      />
    </article>
  );
}
