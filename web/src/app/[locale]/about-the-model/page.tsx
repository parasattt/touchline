import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import { routing } from "@/i18n/routing";
import {
  createExportStore,
  leagueCodes,
  readAvailableExport,
} from "@/lib/data/server";
import { pageMetadata } from "@/lib/seo";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const t = await getTranslations({ locale, namespace: "Model" });
  return pageMetadata(locale, "/about-the-model", t("title"), t("intro"));
}

export default async function AboutTheModelPage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale);

  const store = createExportStore();
  const card = readAvailableExport(() => store.root("model-card"));
  const [t, league, fixture] = await Promise.all([
    getTranslations({ locale, namespace: "Model" }),
    getTranslations({ locale, namespace: "Leagues" }),
    getTranslations({ locale, namespace: "Fixture" }),
  ]);
  const percent = new Intl.NumberFormat(locale, {
    style: "percent",
    maximumFractionDigits: 1,
  });
  const number = new Intl.NumberFormat(locale, { maximumFractionDigits: 3 });
  const date = new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeZone: "UTC",
  });
  const formatPercent = (value: number | null) =>
    value === null ? fixture("unavailable") : percent.format(value);
  const metrics = [
    ["outcome_accuracy", "outcomeAccuracy"],
    ["exact_score_top1_hit_rate", "exactScoreAccuracy"],
    ["exact_score_top3_hit_rate", "topThreeAccuracy"],
    ["always_home_win_accuracy", "homeWinBaseline"],
  ] as const;

  return (
    <article className="editorial-page">
      <h1>{t("title")}</h1>
      <p className="mt-3 max-w-[60ch] text-muted-foreground">{t("intro")}</p>
      {card ? (
        <>
          <p className="mt-2 text-sm text-muted-foreground">
            {t("window", {
              count: card.backtest_window.matches_evaluated,
              start: date.format(new Date(card.backtest_window.start_date)),
              end: date.format(new Date(card.backtest_window.end_date)),
            })}
          </p>
          <section className="detail-section" aria-labelledby="model-headline">
            <h2 id="model-headline">{t("headline")}</h2>
            <dl className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
              {metrics.map(([key, label]) => (
                <div className="score-panel" key={key}>
                  <dt className="text-sm text-muted-foreground">{t(label)}</dt>
                  <dd className="mt-1 text-2xl font-semibold text-primary">
                    {percent.format(card.headline_metrics[key])}
                  </dd>
                </div>
              ))}
            </dl>
            <p className="mt-3 text-sm text-muted-foreground">
              {t("baselineContext", {
                percent: percent.format(
                  card.headline_metrics.always_home_win_accuracy,
                ),
              })}
            </p>
            <dl className="mt-3 flex flex-wrap gap-6 text-sm">
              <div>
                <dt>{t("logLoss")}</dt>
                <dd>{number.format(card.headline_metrics.log_loss)}</dd>
              </div>
              <div>
                <dt>{t("rps")}</dt>
                <dd>{number.format(card.headline_metrics.rps)}</dd>
              </div>
            </dl>
          </section>
          <section className="detail-section" aria-labelledby="model-leagues">
            <h2 id="model-leagues">{t("byLeague")}</h2>
            <div
              className="overflow-x-auto"
              tabIndex={0}
              role="region"
              aria-label={t("byLeague")}
            >
              <table className="league-standings model-table min-w-[44rem]">
                <thead>
                  <tr>
                    <th scope="col">{t("league")}</th>
                    <th scope="col">{t("matches")}</th>
                    {metrics.map(([key, label]) => (
                      <th scope="col" key={key}>
                        {t(label)}
                      </th>
                    ))}
                    <th scope="col">{t("logLoss")}</th>
                    <th scope="col">{t("rps")}</th>
                  </tr>
                </thead>
                <tbody>
                  {leagueCodes.map((code) => {
                    const row = card.per_league[code];
                    return (
                      <tr key={code}>
                        <th scope="row">{league(code)}</th>
                        <td>{number.format(row.n)}</td>
                        {metrics.map(([key]) => (
                          <td key={key}>{percent.format(row[key])}</td>
                        ))}
                        <td>{number.format(row.log_loss)}</td>
                        <td>{number.format(row.rps)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
          <section
            className="detail-section"
            aria-labelledby="model-calibration"
          >
            <h2 id="model-calibration">{t("calibration")}</h2>
            <p className="mb-3 text-sm text-muted-foreground">
              {t("calibrationIntro")}
            </p>
            <div
              className="overflow-x-auto"
              tabIndex={0}
              role="region"
              aria-label={t("calibration")}
            >
              <table className="league-standings model-table min-w-[26rem]">
                <thead>
                  <tr>
                    <th scope="col">{t("range")}</th>
                    <th scope="col">{t("matches")}</th>
                    <th scope="col">{t("meanPrediction")}</th>
                    <th scope="col">{t("observed")}</th>
                  </tr>
                </thead>
                <tbody>
                  {card.calibration_buckets.map((row) => (
                    <tr key={row.bucket_label}>
                      <th scope="row">{t(`bucket.${row.bucket_label}`)}</th>
                      <td>{number.format(row.n)}</td>
                      <td>{formatPercent(row.mean_predicted_probability)}</td>
                      <td>{formatPercent(row.observed_hit_rate)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <section className="detail-section" aria-labelledby="model-tiers">
            <h2 id="model-tiers">{t("confidenceTier")}</h2>
            <dl className="grid gap-2 sm:grid-cols-3">
              {(["low", "medium", "high"] as const).map((tier) => {
                const row = card.confidence_tiers[tier];
                return (
                  <div className="score-panel" key={tier}>
                    <dt>{t(`tier.${tier}`)}</dt>
                    <dd className="mt-1 text-sm text-muted-foreground">
                      {row.observed_hit_rate === null
                        ? t("reliabilityUnavailable")
                        : t("reliabilityRate", {
                            percent: percent.format(row.observed_hit_rate),
                            count: row.n,
                          })}
                    </dd>
                  </div>
                );
              })}
            </dl>
          </section>
          {!card.scorer_minute_validated && (
            <section className="detail-section" aria-labelledby="model-scorers">
              <h2 id="model-scorers">{t("scorers")}</h2>
              <p className="text-sm text-muted-foreground">
                {t("illustrativeDetail")}
              </p>
            </section>
          )}
        </>
      ) : (
        <p className="score-panel mt-5">{t("unavailable")}</p>
      )}
    </article>
  );
}
