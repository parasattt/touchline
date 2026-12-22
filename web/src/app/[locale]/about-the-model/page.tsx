import { ChartColumn, Info } from "lucide-react";
import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import { ReportHeader } from "@/components/design-system/report-header";
import { routing } from "@/i18n/routing";
import {
  createExportStore,
  domesticLeagueCodes,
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
      <ReportHeader
        title={t("title")}
        description={t("intro")}
        icon={<ChartColumn size={22} />}
      >
        {card && (
          <p className="text-sm text-muted-foreground">
            {t("window", {
              count: card.backtest_window.matches_evaluated,
              start: date.format(new Date(card.backtest_window.start_date)),
              end: date.format(new Date(card.backtest_window.end_date)),
            })}
          </p>
        )}
      </ReportHeader>
      {card ? (
        <>
          <section className="detail-section" aria-labelledby="model-headline">
            <h2 id="model-headline">{t("headline")}</h2>
            <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {metrics.map(([key, label]) => (
                <div className="report-metric ds-card" key={key}>
                  <dt>{t(label)}</dt>
                  <dd>{percent.format(card.headline_metrics[key])}</dd>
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
            <dl className="mt-4 flex flex-wrap gap-x-6 gap-y-3 text-sm">
              <div className="min-w-0">
                <dt className="text-muted-foreground">{t("logLoss")}</dt>
                <dd className="mt-1 font-semibold">
                  {number.format(card.headline_metrics.log_loss)}
                </dd>
              </div>
              <div className="min-w-0">
                <dt className="text-muted-foreground">{t("rps")}</dt>
                <dd className="mt-1 font-semibold">
                  {number.format(card.headline_metrics.rps)}
                </dd>
              </div>
            </dl>
          </section>
          <section className="detail-section" aria-labelledby="model-leagues">
            <h2 id="model-leagues">{t("byLeague")}</h2>
            <div
              className="ds-card max-w-full overflow-x-auto"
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
                  {domesticLeagueCodes.map((code) => {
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
              className="ds-card max-w-full overflow-x-auto"
              tabIndex={0}
              role="region"
              aria-label={t("calibration")}
            >
              <table className="league-standings model-table model-calibration">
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
                  <div className="ds-card min-w-0 p-4 sm:p-5" key={tier}>
                    <dt className="font-display text-lg font-bold">
                      {t(`tier.${tier}`)}
                    </dt>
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
              <div className="ds-card flex items-start gap-3 p-4 sm:p-5">
                <Info
                  aria-hidden="true"
                  size={18}
                  className="mt-0.5 shrink-0 text-primary"
                />
                <p className="text-sm leading-relaxed text-muted-foreground">
                  {t("illustrativeDetail")}
                </p>
              </div>
            </section>
          )}
        </>
      ) : (
        <p className="ds-card mt-5 p-5 text-muted-foreground">
          {t("unavailable")}
        </p>
      )}
    </article>
  );
}
