import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  ShareBadge,
  ShareCard,
  shareImage,
  shareSize,
} from "@/components/share/share-card";
import { routing } from "@/i18n/routing";
import type { ClubRef } from "@/lib/data/types";
import { isMatchId } from "@/lib/data/paths";
import { createExportStore, readAvailableExport } from "@/lib/data/server";

export const alt = "Touchline";
export const size = shareSize;
export const contentType = "image/png";

export default async function Image({
  params,
}: {
  params: Promise<{ locale: string; id: string }>;
}) {
  const { locale, id } = await params;
  if (!hasLocale(routing.locales, locale) || !isMatchId(id))
    return new Response(null, { status: 404 });

  const store = createExportStore();
  const match = readAvailableExport(() => store.match(id));
  if (!match) return new Response(null, { status: 404 });

  const [t, fixture, league, model, hub, accuracy] = await Promise.all([
    getTranslations({ locale, namespace: "Match" }),
    getTranslations({ locale, namespace: "Fixture" }),
    getTranslations({ locale, namespace: "Leagues" }),
    getTranslations({ locale, namespace: "Model" }),
    getTranslations({ locale, namespace: "Predictions" }),
    getTranslations({ locale, namespace: "Accuracy" }),
  ]);
  const prediction = match.status === "scheduled" ? match.prediction : null;
  const score = match.result ?? prediction?.predicted_score;
  const number = new Intl.NumberFormat(locale);
  const percent = new Intl.NumberFormat(locale, {
    style: "percent",
    maximumFractionDigits: 1,
  });
  const date = new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  });
  const kickoff = match.kickoff_utc
    ? `${date.format(new Date(match.kickoff_utc))} UTC`
    : `${fixture("kickoff")} · ${fixture("unavailable")}`;
  const scoreProbability =
    prediction?.predicted_score_probability ??
    prediction?.top_scorelines.find(
      ({ score }) =>
        score.home === prediction.predicted_score.home &&
        score.away === prediction.predicted_score.away,
    )?.probability;
  const scoreLabel = match.result
    ? t("finalScore")
    : scoreProbability === undefined
      ? model("likelyScore")
      : hub("likelyScoreWithChance", {
          percent: percent.format(scoreProbability),
        });
  const outcomes = prediction
    ? ([
        [accuracy("homeWin"), prediction.probabilities.home_win],
        [t("draw"), prediction.probabilities.draw],
        [accuracy("awayWin"), prediction.probabilities.away_win],
      ] as const)
    : [];

  const tier = prediction?.confidence_tier;
  const badge = tier
    ? `${model("confidenceTier")} · ${model(`tier.${tier}`)}`
    : undefined;

  return shareImage(
    <ShareCard
      league={league(match.competition_id)}
      context={kickoff}
      badge={badge}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 22,
        }}
      >
        <ShareTeam club={match.home} />
        <div
          style={{
            display: "flex",
            width: 330,
            flexShrink: 0,
            flexDirection: "column",
            alignItems: "center",
            textAlign: "center",
          }}
        >
          <span style={{ fontSize: score ? 92 : 31, lineHeight: 1.05 }}>
            {score
              ? `${number.format(score.home)}–${number.format(score.away)}`
              : t(match.status)}
          </span>
          {(score || match.status === "scheduled") && (
            <span style={{ color: "#CEDAF0", fontSize: 24 }}>
              {score
                ? scoreLabel
                : `${fixture("prediction")} · ${fixture("unavailable")}`}
            </span>
          )}
        </div>
        <ShareTeam club={match.away} />
      </div>
      {prediction && (
        <div
          style={{
            display: "flex",
            gap: 18,
            marginTop: 42,
            alignItems: "center",
            justifyContent: "space-between",
          }}
        >
          {outcomes.map(([label, value]) => (
            <div
              key={label}
              style={{
                display: "flex",
                flex: 1,
                justifyContent: "center",
                padding: "14px 18px",
                borderRadius: 16,
                background: "#17243A",
                fontSize: 24,
              }}
            >
              {`${label} ${percent.format(value)}`}
            </div>
          ))}
        </div>
      )}
    </ShareCard>,
  );
}

function ShareTeam({ club }: { club: ClubRef }) {
  return (
    <div
      style={{
        display: "flex",
        flex: 1,
        flexDirection: "column",
        alignItems: "center",
        gap: 16,
        textAlign: "center",
        fontSize: 32,
      }}
    >
      <ShareBadge club={club} />
      <span>{club.name}</span>
    </div>
  );
}
