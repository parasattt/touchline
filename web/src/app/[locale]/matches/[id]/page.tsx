import { hasLocale } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import { ClubBadge } from "@/components/club-badge";
import { LocalKickoff } from "@/components/local-kickoff";
import { MatchLineups } from "@/components/match/lineup";
import { MatchMetrics } from "@/components/match/metrics";
import { MatchTimeline } from "@/components/match/timeline";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import {
  archiveHref,
  readArchiveWeek,
  type ArchiveQuery,
} from "@/lib/data/archive";
import { isMatchId } from "@/lib/data/paths";
import {
  createExportStore,
  readAvailableExport,
  type Match,
} from "@/lib/data/server";
import { getMatchFraming } from "@/lib/match-framing";

export default async function MatchPage({
  params,
  searchParams,
}: {
  params: Promise<{ locale: string; id: string }>;
  searchParams: Promise<ArchiveQuery>;
}) {
  const [{ locale, id }, query] = await Promise.all([params, searchParams]);
  if (!hasLocale(routing.locales, locale) || !isMatchId(id)) notFound();
  setRequestLocale(locale);

  const store = createExportStore();
  const detail = readAvailableExport(() => store.match(id));
  const archive = detail ? null : readArchiveWeek(store, query);
  const fixture = archive?.matches.find((entry) => entry.id === id);
  const unavailable = { availability: "unavailable", values: null } as const;
  const match: Match | null =
    detail ??
    (fixture
      ? {
          ...fixture,
          schema_version: 1,
          events: unavailable,
          observations: {
            shot_xg: unavailable,
            player_xg: unavailable,
            player_xa: unavailable,
            injuries: unavailable,
            suspensions: unavailable,
          },
          prediction: null,
          prediction_vs_actual: null,
        }
      : null);
  if (!match) notFound();
  const meta = readAvailableExport(() => store.root("meta"));
  const [t, f, league, framingCopy] = await Promise.all([
    getTranslations({ locale, namespace: "Match" }),
    getTranslations({ locale, namespace: "Fixture" }),
    getTranslations({ locale, namespace: "Leagues" }),
    getTranslations({ locale, namespace: "Model" }),
  ]);
  const prediction = match.prediction;
  const card = prediction
    ? readAvailableExport(() => store.root("model-card"))
    : null;
  const framing = getMatchFraming(prediction, card, locale);
  const score = match.result ?? prediction?.predicted_score;
  const percentages = new Intl.NumberFormat(locale, {
    style: "percent",
    maximumFractionDigits: 1,
  });
  const number = new Intl.NumberFormat(locale, { maximumFractionDigits: 3 });
  const outcome = prediction
    ? [
        {
          key: "home",
          name: t("homeWin", { club: match.home.short_name }),
          value: prediction.probabilities.home_win,
        },
        { key: "draw", name: t("draw"), value: prediction.probabilities.draw },
        {
          key: "away",
          name: t("awayWin", { club: match.away.short_name }),
          value: prediction.probabilities.away_win,
        },
      ]
    : [];
  const comparison = match.prediction_vs_actual;
  const why = prediction?.why[locale];
  const utc = new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  });

  return (
    <article className="editorial-page">
      <header className="score-panel match-hero">
        <p className="match-hero-context">
          <Link
            href={
              archive
                ? archiveHref(`/leagues/${match.competition_id}`, archive)
                : `/leagues/${match.competition_id}`
            }
            className="text-primary hover:underline"
          >
            {league(match.competition_id)}
          </Link>
          <span>{f("week", { week: match.matchweek })}</span>
          <span>{t(match.status)}</span>
        </p>
        <h1 className="sr-only">
          {t("title", { home: match.home.name, away: match.away.name })}
        </h1>
        <div className="match-hero-teams">
          <Link
            className="match-team"
            href={
              archive
                ? archiveHref(`/clubs/${match.home.slug}`, archive)
                : `/clubs/${match.home.slug}`
            }
          >
            <ClubBadge club={match.home} decorative />
            <span>{match.home.name}</span>
          </Link>
          <div className="match-score">
            <span>
              {score
                ? `${number.format(score.home)}–${number.format(score.away)}`
                : "–"}
            </span>
            <small>
              {match.result
                ? t("finalScore")
                : prediction
                  ? t("predictedScore")
                  : f("unavailable")}
            </small>
          </div>
          <Link
            className="match-team"
            href={
              archive
                ? archiveHref(`/clubs/${match.away.slug}`, archive)
                : `/clubs/${match.away.slug}`
            }
          >
            <ClubBadge club={match.away} decorative />
            <span>{match.away.name}</span>
          </Link>
        </div>
        <div className="match-hero-context">
          {match.kickoff_utc ? (
            <LocalKickoff value={match.kickoff_utc} locale={locale} />
          ) : (
            <span>
              {f("kickoff")} · {f("unavailable")}
            </span>
          )}
          <span>{match.venue ?? `${f("venue")} · ${f("unavailable")}`}</span>
        </div>
        <dl className="match-freshness">
          <div>
            <dt>{t("snapshot")}</dt>
            <dd>
              {meta ? (
                <time dateTime={meta.generated_at}>
                  {utc.format(new Date(meta.generated_at))} UTC
                </time>
              ) : (
                f("unavailable")
              )}
            </dd>
          </div>
          <div>
            <dt>{t("predictionTimestamp")}</dt>
            <dd>
              {prediction ? (
                <time dateTime={prediction.generated_at}>
                  {utc.format(new Date(prediction.generated_at))} UTC
                </time>
              ) : (
                f("unavailable")
              )}
            </dd>
          </div>
        </dl>
      </header>

      {prediction && (
        <section className="detail-section" aria-labelledby="match-reliability">
          <h2 id="match-reliability">{framingCopy("reliability")}</h2>
          <div className="score-panel space-y-3">
            <dl className="match-outcomes">
              <div>
                <dt>{framingCopy("confidenceTier")}</dt>
                <dd className="match-chip">
                  {framing.tier
                    ? framingCopy(`tier.${framing.tier}`)
                    : f("unavailable")}
                </dd>
              </div>
              <div>
                <dt>{framingCopy("likelyScore")}</dt>
                <dd>
                  {number.format(prediction.predicted_score.home)}–
                  {number.format(prediction.predicted_score.away)}
                  {" · "}
                  {framing.exactScoreProbability === undefined
                    ? f("unavailable")
                    : framingCopy("chance", {
                        percent: percentages.format(
                          framing.exactScoreProbability,
                        ),
                      })}
                </dd>
              </div>
            </dl>
            <p className="text-sm text-muted-foreground">
              {framing.backtest
                ? framingCopy("reliabilityRate", {
                    percent: percentages.format(framing.backtest.rate),
                    count: framing.backtest.n,
                  })
                : framingCopy("reliabilityUnavailable")}
            </p>
            <Link
              href="/about-the-model"
              className="text-sm text-primary hover:underline"
            >
              {framingCopy("title")}
            </Link>
          </div>
        </section>
      )}

      <section className="detail-section" aria-labelledby="match-probabilities">
        <h2 id="match-probabilities">{t("probabilities")}</h2>
        {outcome.length > 0 ? (
          <div className="score-panel">
            <div className="match-probability-bar" aria-hidden="true">
              {outcome.map(({ key, value }) => (
                <span
                  key={key}
                  data-outcome={key}
                  style={{ flexGrow: value }}
                />
              ))}
            </div>
            <dl className="match-outcomes">
              {outcome.map(({ key, name, value }) => (
                <div key={key}>
                  <dt>{name}</dt>
                  <dd>{percentages.format(value)}</dd>
                </div>
              ))}
            </dl>
          </div>
        ) : (
          <p className="empty-detail">{f("unavailable")}</p>
        )}
      </section>

      {match.status === "finished" && (
        <section className="detail-section" aria-labelledby="match-comparison">
          <h2 id="match-comparison">{t("comparison")}</h2>
          <dl className="score-panel match-outcomes">
            <div>
              <dt>{t("finalScore")}</dt>
              <dd>
                {number.format(match.result.home)}–
                {number.format(match.result.away)}
              </dd>
            </div>
            <div>
              <dt>{t("predictedScore")}</dt>
              <dd>
                {prediction
                  ? `${number.format(prediction.predicted_score.home)}–${number.format(prediction.predicted_score.away)}`
                  : f("unavailable")}
              </dd>
            </div>
            {comparison && (
              <>
                <div>
                  <dt>{t("outcome")}</dt>
                  <dd>{t(comparison.outcome_hit ? "hit" : "miss")}</dd>
                </div>
                <div>
                  <dt>{t("exactScore")}</dt>
                  <dd>{t(comparison.exact_score_hit ? "hit" : "miss")}</dd>
                </div>
                <div>
                  <dt>RPS</dt>
                  <dd>{number.format(comparison.rps)}</dd>
                </div>
                <div>
                  <dt>Brier</dt>
                  <dd>{number.format(comparison.brier)}</dd>
                </div>
              </>
            )}
          </dl>
        </section>
      )}

      <section className="detail-section" aria-labelledby="match-why">
        <h2 id="match-why">{t("why")}</h2>
        <div className="score-panel">
          {framing.usesTemplate && (
            <p className="match-chip mb-3">{framingCopy("template")}</p>
          )}
          <p className={why ? "match-why" : "empty-detail"}>
            {why ?? f("unavailable")}
          </p>
          {prediction?.key_factors.length ? (
            <ul className="mt-4 flex flex-wrap gap-2">
              {prediction.key_factors.map(({ id: factor, label }) => (
                <li key={factor} className="match-chip">
                  {label[locale]}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </section>
      <MatchLineups match={match} locale={locale} />
      <MatchTimeline
        match={match}
        locale={locale}
        showUnvalidatedScorers={framing.showUnvalidatedScorers}
      />
      <MatchMetrics match={match} locale={locale} />
    </article>
  );
}
