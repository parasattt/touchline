import "server-only";

import { getTranslations } from "next-intl/server";
import type { MatchCardLabels } from "@/components/design-system";
import { leagueCodes, type LeagueCode } from "./data/server";
import type { LocaleCode } from "./predictions-core";

export async function getMatchCardLabels(
  locale: LocaleCode,
): Promise<MatchCardLabels> {
  const [predictions, league, model, match, fixture] = await Promise.all([
    getTranslations({ locale, namespace: "Predictions" }),
    getTranslations({ locale, namespace: "Leagues" }),
    getTranslations({ locale, namespace: "Model" }),
    getTranslations({ locale, namespace: "Match" }),
    getTranslations({ locale, namespace: "Fixture" }),
  ]);

  const leagues = Object.fromEntries(
    leagueCodes.map((code) => [code, league(code)]),
  ) as Record<LeagueCode, string>;

  return {
    leagues,
    likelyScore: model("likelyScore"),
    likelyScoreWithChance: String(predictions.raw("likelyScoreWithChance")),
    notAvailableYet: predictions("notAvailableYet"),
    postponed: fixture("postponed"),
    kickoffTbd: predictions("kickoffTbd"),
    template: model("template"),
    probabilitiesAria: match("probabilities"),
    homeShort: predictions("homeShort"),
    drawShort: predictions("drawShort"),
    awayShort: predictions("awayShort"),
    tiers: {
      low: model("tier.low"),
      medium: model("tier.medium"),
      high: model("tier.high"),
    },
    confidenceOnly: String(predictions.raw("confidenceOnly")),
  };
}
