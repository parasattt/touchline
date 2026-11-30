import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { createExportStore, readAvailableExport } from "@/lib/data/server";
import { pageMetadata } from "@/lib/seo";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const t = await getTranslations({ locale, namespace: "Accuracy" });
  return pageMetadata(locale, "/accuracy", t("title"), t("description"));
}

export default async function AccuracyPage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale);

  const store = createExportStore();
  const accuracy = readAvailableExport(() => store.root("accuracy"));
  const [t, f, match, league] = await Promise.all([
    getTranslations({ locale, namespace: "Accuracy" }),
    getTranslations({ locale, namespace: "Fixture" }),
    getTranslations({ locale, namespace: "Match" }),
    getTranslations({ locale, namespace: "Leagues" }),
  ]);
  const number = new Intl.NumberFormat(locale, { maximumFractionDigits: 3 });
  const percent = new Intl.NumberFormat(locale, {
    style: "percent",
    maximumFractionDigits: 1,
  });
  const utc = new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  });
  const missing = f("unavailable");

  function score(value: { home: number; away: number }) {
    return `${number.format(value.home)}–${number.format(value.away)}`;
  }

  return (
    <article className="editorial-page">
      <h1>{t("title")}</h1>
      <p className="mt-3 max-w-[60ch] text-muted-foreground">
        {t("description")}
      </p>
      {accuracy && (
        <p className="mt-2 text-sm text-muted-foreground">
          {match("snapshot")} ·{" "}
          <time dateTime={accuracy.generated_at}>
            {utc.format(new Date(accuracy.generated_at))} UTC
          </time>
        </p>
      )}
      {!accuracy ? (
        <p className="score-panel mt-5">{t("unavailable")}</p>
      ) : accuracy.evaluated_count === 0 ? (
        <p className="score-panel mt-5">{t("empty")}</p>
      ) : (
        <>
          <dl className="accuracy-summary">
            {[
              [t("evaluatedCount"), number.format(accuracy.evaluated_count)],
              [
                t("hitRate"),
                accuracy.outcome_hit_rate === null
                  ? missing
                  : percent.format(accuracy.outcome_hit_rate),
              ],
              [t("exactHits"), number.format(accuracy.exact_score_hits)],
              [
                t("rps"),
                accuracy.rps === null ? missing : number.format(accuracy.rps),
              ],
              [
                t("brier"),
                accuracy.brier === null
                  ? missing
                  : number.format(accuracy.brier),
              ],
            ].map(([label, value]) => (
              <div className="score-panel" key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          <section className="detail-section" aria-labelledby="accuracy-ledger">
            <h2 id="accuracy-ledger">{t("ledger")}</h2>
            <ol className="grid gap-3">
              {accuracy.evaluated_predictions.map((record) => {
                const detail = readAvailableExport(() =>
                  store.match(record.match_id),
                );
                return (
                  <li key={record.match_id} className="score-panel">
                    <h3 className="font-semibold">
                      {detail ? (
                        <Link
                          href={`/matches/${record.match_id}`}
                          className="text-primary hover:underline"
                        >
                          {match("title", {
                            home: detail.home.name,
                            away: detail.away.name,
                          })}
                        </Link>
                      ) : (
                        record.match_id
                      )}
                    </h3>
                    <p className="mt-1 text-sm text-muted-foreground">
                      {league(record.competition_id)} ·{" "}
                      {record.season.replace("-", "/")}
                    </p>
                    <dl className="accuracy-record">
                      {[
                        [
                          match("predictedScore"),
                          score(record.predicted_score),
                        ],
                        [match("finalScore"), score(record.actual_score)],
                        [
                          match("outcome"),
                          match(record.outcome_hit ? "hit" : "miss"),
                        ],
                        [
                          match("exactScore"),
                          match(record.exact_score_hit ? "hit" : "miss"),
                        ],
                        [
                          t("homeWin"),
                          percent.format(record.probabilities.home_win),
                        ],
                        [
                          match("draw"),
                          percent.format(record.probabilities.draw),
                        ],
                        [
                          t("awayWin"),
                          percent.format(record.probabilities.away_win),
                        ],
                        [t("rps"), number.format(record.rps)],
                        [t("brier"), number.format(record.brier)],
                      ].map(([label, value]) => (
                        <div key={label}>
                          <dt>{label}</dt>
                          <dd>{value}</dd>
                        </div>
                      ))}
                      {[
                        [
                          match("predictionTimestamp"),
                          record.prediction_generated_at,
                        ],
                        [t("evaluatedAt"), record.evaluated_at],
                      ].map(([label, value]) => (
                        <div key={label}>
                          <dt>{label}</dt>
                          <dd>
                            <time dateTime={value}>
                              {utc.format(new Date(value))} UTC
                            </time>
                          </dd>
                        </div>
                      ))}
                    </dl>
                  </li>
                );
              })}
            </ol>
          </section>
        </>
      )}
    </article>
  );
}
