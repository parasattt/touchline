import type { Match, ModelCard } from "./data/types";

export function getMatchFraming(
  prediction: Match["prediction"],
  card: ModelCard | null,
  locale: "en" | "kk" | "ru",
) {
  const tier = prediction?.confidence_tier;
  const backtest = tier ? card?.confidence_tiers[tier] : undefined;
  return {
    tier,
    backtest:
      backtest?.n && backtest.observed_hit_rate !== null
        ? { n: backtest.n, rate: backtest.observed_hit_rate }
        : null,
    exactScoreProbability: prediction?.predicted_score_probability,
    usesTemplate: Boolean(
      prediction?.why[locale] && prediction.why_source?.[locale] === "template",
    ),
    showUnvalidatedScorers: Boolean(
      prediction?.predicted_scorers?.length &&
      card?.scorer_minute_validated !== true,
    ),
  };
}
