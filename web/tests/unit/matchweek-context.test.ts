import { describe, expect, it } from "vitest";
import type { ExportData, Fixture, Match } from "../../src/lib/data/types";
import { buildMatchweekContext } from "../../src/lib/matchweek-context";

const club = (id: string, name: string) => ({
  id,
  slug: id,
  name,
  short_name: name,
  primary_color: "#2255aa",
});

function makeFixture(
  id: string,
  kickoff: string,
  status: "scheduled" | "finished" = "scheduled",
): Fixture {
  const base = {
    id,
    competition_id: "PL" as const,
    competition_type: "league" as const,
    season: "2026-2027",
    matchweek: 14,
    kickoff_utc: kickoff,
    venue: null,
    home: club(`${id}-h`, `${id} Home`),
    away: club(`${id}-a`, `${id} Away`),
  };
  return status === "finished"
    ? { ...base, status: "finished", result: { home: 2, away: 1 } }
    : { ...base, status: "scheduled", result: null };
}

function makeMatchDetail(fixture: Fixture, withPrediction: boolean): Match {
  return {
    ...fixture,
    schema_version: 1,
    schema_minor_version: 1,
    events: { availability: "unavailable", values: null },
    observations: {
      shot_xg: { availability: "unavailable", values: null },
      player_xg: { availability: "unavailable", values: null },
      player_xa: { availability: "unavailable", values: null },
      injuries: { availability: "unavailable", values: null },
      suspensions: { availability: "unavailable", values: null },
    },
    prediction: withPrediction
      ? {
          generated_at: "2026-11-29T08:00:00Z",
          predicted_score: { home: 1, away: 1 },
          predicted_score_probability: 0.13,
          probabilities: { home_win: 0.35, draw: 0.3, away_win: 0.35 },
          confidence: 0.45,
          confidence_tier: "low",
          top_scorelines: [{ score: { home: 1, away: 1 }, probability: 0.13 }],
          expected_goals: { home: 1.2, away: 1.2 },
          key_factors: [],
          why: { en: "Reason", kk: null, ru: null },
          why_source: { en: "template", kk: null, ru: null },
          predicted_scorers: null,
          lineup_status: null,
          lineups: { home: null, away: null },
          data_gaps: [],
        }
      : null,
    prediction_vs_actual: null,
  };
}

describe("matchweek context navigation and rail", () => {
  it("computes chronological prev/next neighbors and sibling prediction cards", () => {
    const f1 = makeFixture("m-1", "2026-12-01T15:00:00Z", "finished");
    const f2 = makeFixture("m-2", "2026-12-01T17:30:00Z", "scheduled");
    const f3 = makeFixture("m-3", "2026-12-02T20:00:00Z", "scheduled");
    const f4 = makeFixture("m-4", "2026-12-02T20:00:00Z", "scheduled");

    const week: ExportData["matchweek"] = {
      schema_version: 1,
      competition_id: "PL",
      competition_type: "league",
      season: "2026-2027",
      matchweek: 14,
      matches: [f3, f1, f4, f2],
    };

    const details = new Map<string, Match>([
      ["m-1", makeMatchDetail(f1, true)],
      ["m-2", makeMatchDetail(f2, true)],
      ["m-3", makeMatchDetail(f3, true)],
      ["m-4", makeMatchDetail(f4, false)],
    ]);

    const ctx = buildMatchweekContext(
      "m-2",
      week,
      (id) => details.get(id) ?? null,
    );
    expect(ctx.prev?.id).toBe("m-1");
    expect(ctx.next?.id).toBe("m-3");
    // Excludes current (m-2) and unpredicted (m-4); prioritizes scheduled (m-3) before finished (m-1)
    expect(ctx.morePredictions.map((m) => m.id)).toEqual(["m-3", "m-1"]);

    // First fixture has no prev; last has no next
    expect(
      buildMatchweekContext("m-1", week, () => null, { includeDetails: false })
        .prev,
    ).toBeNull();
    expect(
      buildMatchweekContext("m-4", week, () => null, { includeDetails: false })
        .next,
    ).toBeNull();
  });

  it("handles missing matchweek gracefully", () => {
    expect(buildMatchweekContext("m-1", null, () => null)).toEqual({
      prev: null,
      next: null,
      morePredictions: [],
    });
  });
});
