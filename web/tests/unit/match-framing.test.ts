import { describe, expect, it } from "vitest";
import { getMatchFraming } from "../../src/lib/match-framing";
import type { Match, ModelCard } from "../../src/lib/data/types";
import exampleMatch from "../fixtures/exports/match/match-example-13.json";
import exampleCard from "../fixtures/exports/model-card.json";

const prediction = (exampleMatch as Match).prediction;
const card = exampleCard as ModelCard;

describe("match reliability framing", () => {
  it("uses the exported tier, exact-score chance, and matching backtest group", () => {
    expect(getMatchFraming(prediction, card, "en")).toEqual({
      tier: "medium",
      backtest: { n: 20, rate: 0.55 },
      exactScoreProbability: 0.12,
      usesTemplate: true,
      showUnvalidatedScorers: true,
    });
  });

  it("keeps missing backtest data distinct from a zero hit rate", () => {
    expect(getMatchFraming(prediction, null, "en").backtest).toBeNull();
    const copy = structuredClone(card);
    copy.confidence_tiers.medium = { n: 10, observed_hit_rate: 0 };
    expect(getMatchFraming(prediction, copy, "en").backtest).toEqual({
      n: 10,
      rate: 0,
    });
  });

  it("uses explanation provenance for the requested locale", () => {
    const copy = structuredClone(prediction);
    if (!copy?.why_source) throw new Error("Missing fixture provenance");
    copy.why_source.ru = "llm";
    expect(getMatchFraming(copy, card, "ru").usesTemplate).toBe(false);
    expect(getMatchFraming(copy, card, "kk").usesTemplate).toBe(true);
    expect(
      getMatchFraming(copy, { ...card, scorer_minute_validated: true }, "kk")
        .showUnvalidatedScorers,
    ).toBe(false);
  });

  it("leaves the legacy tier and score probability unavailable", () => {
    const copy = structuredClone(prediction);
    if (!copy) throw new Error("Missing fixture prediction");
    delete copy.confidence_tier;
    delete copy.predicted_score_probability;
    expect(getMatchFraming(copy, card, "en")).toMatchObject({
      tier: undefined,
      exactScoreProbability: undefined,
      backtest: null,
    });
  });
});
