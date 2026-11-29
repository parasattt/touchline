import { describe, expect, it } from "vitest";
import type { ExportData, Match } from "../../src/lib/data/types";
import { groupFixturesByLocalDate } from "../../src/lib/date-groups";
import {
  filterUpcomingPredictions,
  loadUpcomingPredictions,
  selectFeaturedFixtures,
  selectNextUpRail,
  sortUpcomingPredictions,
  type PredictionsStoreReader,
} from "../../src/lib/predictions-core";

const clubA = {
  id: "club-a",
  slug: "alpha-fc",
  name: "Alpha FC",
  short_name: "Alpha",
  primary_color: "#2255aa",
  league: "PL" as const,
  aliases: ["ALP"],
};

const clubB = {
  id: "club-b",
  slug: "beta-united",
  name: "Beta United",
  short_name: "Beta",
  primary_color: "#aa2233",
  league: "PL" as const,
  aliases: ["BET"],
};

const clubC = {
  id: "club-c",
  slug: "atletico-sol",
  name: "Atlético Sol",
  short_name: "Sol",
  primary_color: "#cc6600",
  league: "PD" as const,
  aliases: ["ATS"],
};

function makeMatch(): Match {
  return {
    schema_version: 1,
    schema_minor_version: 1,
    id: "m-1",
    competition_id: "PL",
    competition_type: "league",
    season: "2026-2027",
    matchweek: 14,
    status: "scheduled",
    kickoff_utc: "2026-12-01T18:00:00Z",
    venue: "Alpha Park",
    home: clubA,
    away: clubB,
    result: null,
    events: { availability: "unavailable", values: null },
    observations: {
      shot_xg: { availability: "unavailable", values: null },
      player_xg: { availability: "unavailable", values: null },
      player_xa: { availability: "unavailable", values: null },
      injuries: { availability: "unavailable", values: null },
      suspensions: { availability: "unavailable", values: null },
    },
    prediction: {
      generated_at: "2026-11-29T08:00:00Z",
      predicted_score: { home: 2, away: 1 },
      predicted_score_probability: 0.13,
      probabilities: { home_win: 0.55, draw: 0.25, away_win: 0.2 },
      confidence: 0.72,
      confidence_tier: "high",
      top_scorelines: [{ score: { home: 2, away: 1 }, probability: 0.13 }],
      expected_goals: { home: 1.8, away: 1.0 },
      key_factors: [],
      why: { en: "Template text", kk: "Үлгі", ru: null },
      why_source: { en: "template", kk: "llm", ru: null },
      predicted_scorers: null,
      lineup_status: null,
      lineups: { home: null, away: null },
      data_gaps: [],
    },
    prediction_vs_actual: null,
  };
}

describe("predictions loader, filtering, sorting, and date grouping", () => {
  it("dedupes upcoming fixtures across clubs, enriches from match export, and handles missing predictions", () => {
    const reader: PredictionsStoreReader = {
      readClubsIndex: () => ({
        schema_version: 1,
        clubs: [clubA, clubB, clubC],
      }),
      readMeta: () => ({
        schema_version: 1,
        generated_at: "2026-11-29T08:00:00Z",
        freshness: {},
        model_version: "test",
        prompt_version: "v1.1",
      }),
      readClub: (slug): ExportData["club"] | null => {
        if (slug === "alpha-fc") {
          return {
            schema_version: 1,
            profile: clubA,
            season: "2026-2027",
            standing: null,
            last_5_form: [],
            next_fixtures: [
              {
                fixture: {
                  id: "m-1",
                  competition_id: "PL",
                  competition_type: "league",
                  season: "2026-2027",
                  matchweek: 14,
                  status: "scheduled",
                  kickoff_utc: "2026-12-01T18:00:00Z",
                  venue: "Alpha Park",
                  home: clubA,
                  away: clubB,
                  result: null,
                },
                prediction_preview: null,
              },
            ],
            recent_results: [],
          };
        }
        if (slug === "beta-united") {
          return {
            schema_version: 1,
            profile: clubB,
            season: "2026-2027",
            standing: null,
            last_5_form: [],
            next_fixtures: [
              {
                fixture: {
                  id: "m-1",
                  competition_id: "PL",
                  competition_type: "league",
                  season: "2026-2027",
                  matchweek: 14,
                  status: "scheduled",
                  kickoff_utc: "2026-12-01T18:00:00Z",
                  venue: "Alpha Park",
                  home: clubA,
                  away: clubB,
                  result: null,
                },
                prediction_preview: {
                  predicted_score: { home: 2, away: 1 },
                  probabilities: { home_win: 0.55, draw: 0.25, away_win: 0.2 },
                  confidence: 0.72,
                },
              },
            ],
            recent_results: [],
          };
        }
        return {
          schema_version: 1,
          profile: clubC,
          season: "2026-2027",
          standing: null,
          last_5_form: [],
          next_fixtures: [
            {
              fixture: {
                id: "m-2",
                competition_id: "PD",
                competition_type: "league",
                season: "2026-2027",
                matchweek: 15,
                status: "scheduled",
                kickoff_utc: "2026-11-30T19:00:00Z",
                venue: "Estadio Sol",
                home: clubC,
                away: clubB,
                result: null,
              },
              prediction_preview: null,
            },
          ],
          recent_results: [],
        };
      },
      readMatch: (id) => (id === "m-1" ? makeMatch() : null),
    };

    const { fixtures, snapshot } = loadUpcomingPredictions(reader);
    expect(fixtures).toHaveLength(2);
    // Ordered chronologically by default
    expect(fixtures.map((f) => f.id)).toEqual(["m-2", "m-1"]);

    const unpredicted = fixtures[0];
    expect(unpredicted.prediction).toBeNull();

    const predicted = fixtures[1];
    expect(predicted.prediction?.predicted_score_probability).toBe(0.13);
    expect(predicted.prediction?.confidence_tier).toBe("high");
    expect(predicted.prediction?.uses_template).toEqual({
      en: true,
      kk: false,
      ru: false,
    });

    // Diacritic & alias filter
    expect(filterUpcomingPredictions(fixtures, "ALL", "Atletico")).toHaveLength(
      1,
    );
    expect(filterUpcomingPredictions(fixtures, "ALL", "ALP")).toHaveLength(1);
    expect(filterUpcomingPredictions(fixtures, "PD", "")).toHaveLength(1);

    // Confidence sort puts predicted high-confidence fixture first
    const byConf = sortUpcomingPredictions(fixtures, "confidence");
    expect(byConf.map((f) => f.id)).toEqual(["m-1", "m-2"]);

    // Featured selector returns 1 per league in leagueCodes order
    const featured = selectFeaturedFixtures(
      fixtures,
      snapshot?.generated_at ?? null,
    );
    expect(featured.map((f) => f.competition_id)).toEqual(["PL", "PD"]);

    // Next-up rail returns deduplicated chronologically ordered matches up to limit
    const nextUp = selectNextUpRail(
      fixtures,
      snapshot?.generated_at ?? null,
      8,
    );
    expect(nextUp.map((f) => f.id)).toEqual(["m-2", "m-1"]);
  });

  it("groups fixtures into Today, Tomorrow, formatted weekday, and TBC in the target timezone", () => {
    const baseItem = {
      competition_id: "PL" as const,
      season: "2026-2027",
      matchweek: 14,
      status: "scheduled" as const,
      venue: null,
      home: clubA,
      away: clubB,
      searchText: "alpha beta",
      prediction: null,
    };

    const groups = groupFixturesByLocalDate(
      [
        { ...baseItem, id: "today", kickoff_utc: "2026-11-29T18:00:00Z" },
        { ...baseItem, id: "late-utc", kickoff_utc: "2026-11-29T22:30:00Z" },
        { ...baseItem, id: "later", kickoff_utc: "2026-12-03T18:00:00Z" },
        { ...baseItem, id: "tbd", kickoff_utc: null },
      ],
      {
        locale: "en",
        timeZone: "Asia/Almaty", // UTC+5: 22:30Z on Nov 29 is 03:30 Nov 30 ("Tomorrow")
        now: new Date("2026-11-29T12:00:00Z"),
        todayLabel: "Today",
        tomorrowLabel: "Tomorrow",
        tbdLabel: "Kickoff to be confirmed",
      },
    );

    expect(groups.map((g) => [g.label, g.items.map((i) => i.id)])).toEqual([
      ["Today", ["today"]],
      ["Tomorrow", ["late-utc"]],
      [expect.stringContaining("Dec"), ["later"]],
      ["Kickoff to be confirmed", ["tbd"]],
    ]);

    const kkGroups = groupFixturesByLocalDate(
      [{ ...baseItem, id: "kk-dec", kickoff_utc: "2026-12-02T20:00:00Z" }],
      {
        locale: "kk",
        timeZone: "UTC",
        now: new Date("2026-11-29T12:00:00Z"),
        todayLabel: "Бүгін",
        tomorrowLabel: "Ертең",
        tbdLabel: "Уақыты нақтылануда",
      },
    );
    expect(kkGroups[0]?.label).toBe("ср, 2 жел.");
  });
});
