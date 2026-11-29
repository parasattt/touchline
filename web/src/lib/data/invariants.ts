import { isDeepStrictEqual } from "node:util";
import { clubPath, matchPath, matchweekPath } from "./paths.ts";
import type {
  Accuracy,
  ExportData,
  Fixture,
  Match,
  ModelCard,
} from "./types.ts";

const tolerance = 0.000001;

function assertData(condition: boolean, problem: string): asserts condition {
  if (!condition) throw new Error(problem);
}

function unique<T>(values: T[], key: (value: T) => string, label: string) {
  assertData(
    new Set(values.map(key)).size === values.length,
    `Duplicate ${label}`,
  );
}

function checkSeason(season: string) {
  const [start, end] = season.split("-").map(Number);
  assertData(
    end === start + 1,
    `Season must span consecutive years: ${season}`,
  );
}

function checkProbabilities(p: {
  home_win: number;
  draw: number;
  away_win: number;
}) {
  assertData(
    Math.abs(p.home_win + p.draw + p.away_win - 1) <= tolerance,
    "Win/draw/loss probabilities must sum to 1",
  );
}

function checkFixture(fixture: Fixture) {
  checkSeason(fixture.season);
  assertData(
    fixture.home.id !== fixture.away.id &&
      fixture.home.slug !== fixture.away.slug,
    "Home and away clubs must be distinct",
  );
  assertData(
    Number.isSafeInteger(fixture.matchweek),
    "Matchweek must be a safe integer",
  );
}

function fixtureSummaries(data: ExportData[keyof ExportData]): Fixture[] {
  if ("events" in data) {
    const {
      schema_version,
      schema_minor_version,
      events,
      observations,
      prediction,
      prediction_vs_actual,
      ...summary
    } = data;
    // The remaining keys are the canonical shared fixture shape.
    void [
      schema_version,
      schema_minor_version,
      events,
      observations,
      prediction,
      prediction_vs_actual,
    ];
    return [summary];
  }
  if ("matches" in data) return data.matches;
  if ("profile" in data)
    return [
      ...data.next_fixtures.map(({ fixture }) => fixture),
      ...data.recent_results,
    ];
  return [];
}

export function createFixtureInventory() {
  const summaries = new Map<string, { summary: Fixture; path: string }>();

  return (path: string, data: ExportData[keyof ExportData]) => {
    for (const summary of fixtureSummaries(data)) {
      const existing = summaries.get(summary.id);
      if (existing) {
        assertData(
          isDeepStrictEqual(existing.summary, summary),
          `Fixture ${summary.id} disagrees with ${existing.path}`,
        );
      } else {
        summaries.set(summary.id, { summary, path });
      }
    }
  };
}

function checkClub(path: string, club: ExportData["club"]) {
  assertData(
    path === clubPath(club.profile.slug),
    "Club slug does not match its path",
  );
  checkSeason(club.season);
  const fixtures = fixtureSummaries(club);
  unique(fixtures, ({ id }) => id, "club fixture ID");
  for (const fixture of fixtures) {
    const clubId = club.profile.id;
    assertData(
      fixture.home.id === clubId || fixture.away.id === clubId,
      `Fixture ${fixture.id} does not involve this club`,
    );
    checkFixture(fixture);
  }
  for (const { prediction_preview } of club.next_fixtures) {
    if (prediction_preview)
      checkProbabilities(prediction_preview.probabilities);
  }
  const form = club.recent_results.slice(0, 5).map((fixture) => {
    const homeDifference = fixture.result.home - fixture.result.away;
    const difference =
      fixture.home.id === club.profile.id ? homeDifference : -homeDifference;
    return difference === 0 ? "D" : difference > 0 ? "W" : "L";
  });
  assertData(
    isDeepStrictEqual(club.last_5_form, form),
    "Last-five form disagrees with recent results",
  );
}

function checkMatch(path: string, match: Match) {
  assertData(path === matchPath(match.id), "Match ID does not match its path");
  checkFixture(match);

  const events = match.events.values ?? [];
  for (const [index, event] of events.entries()) {
    const previous = events[index - 1];
    if (previous) {
      const comparison =
        event.minute - previous.minute ||
        (event.added_time ?? 0) - (previous.added_time ?? 0);
      assertData(comparison >= 0, "Events must be in chronological order");
    }
  }

  const prediction = match.prediction;
  if (!prediction) return;
  checkProbabilities(prediction.probabilities);
  unique(
    prediction.top_scorelines,
    ({ score }) => `${score.home}:${score.away}`,
    "scoreline",
  );
  unique(prediction.key_factors, ({ id }) => id, "key-factor ID");
  let previousProbability = 1;
  for (const { probability } of prediction.top_scorelines) {
    assertData(
      probability <= previousProbability,
      "Top scorelines must be in descending probability order",
    );
    previousProbability = probability;
  }
  const predictedScoreline = prediction.top_scorelines.find(
    ({ score }) =>
      score.home === prediction.predicted_score.home &&
      score.away === prediction.predicted_score.away,
  );
  if (
    predictedScoreline &&
    prediction.predicted_score_probability !== undefined
  ) {
    assertData(
      Math.abs(
        predictedScoreline.probability - prediction.predicted_score_probability,
      ) <= tolerance,
      "Predicted score probability disagrees with its top scoreline entry",
    );
  }
  for (const lineup of [prediction.lineups.home, prediction.lineups.away]) {
    if (!lineup) continue;
    unique(lineup.players, ({ player }) => player.id, "lineup player ID");
    const placed = lineup.players.filter(
      ({ line, slot }) => line !== null && slot !== null,
    );
    unique(placed, ({ line, slot }) => `${line}:${slot}`, "lineup position");
  }
}

function checkAccuracy(accuracy: Accuracy) {
  const rows = accuracy.evaluated_predictions;
  assertData(
    accuracy.evaluated_count === rows.length,
    "Accuracy evaluation count disagrees with its evaluation list",
  );
  unique(rows, ({ match_id }) => match_id, "evaluation match ID");
  let outcomeHits = 0;
  let exactHits = 0;
  let rps = 0;
  let brier = 0;
  for (const row of rows) {
    checkSeason(row.season);
    checkProbabilities(row.probabilities);
    outcomeHits += Number(row.outcome_hit);
    exactHits += Number(row.exact_score_hit);
    rps += row.rps;
    brier += row.brier;
  }
  assertData(
    exactHits === accuracy.exact_score_hits,
    "Accuracy exact-score hit count disagrees with its evaluation list",
  );
  if (!rows.length) return;
  for (const [metric, total, actual] of [
    ["hit rate", outcomeHits, accuracy.outcome_hit_rate],
    ["RPS", rps, accuracy.rps],
    ["Brier", brier, accuracy.brier],
  ] as const) {
    assertData(
      actual !== null && Math.abs(actual - total / rows.length) <= tolerance,
      `Accuracy ${metric} disagrees with its evaluation list`,
    );
  }
}

function checkModelCard(card: ModelCard) {
  const { start_date, end_date, seasons, matches_evaluated } =
    card.backtest_window;
  assertData(
    start_date <= end_date,
    "Model card backtest start is after its end",
  );
  seasons.forEach(checkSeason);
  const labels = card.calibration_buckets.map(
    ({ bucket_label }) => bucket_label,
  );
  assertData(
    isDeepStrictEqual(labels, ["<45", "45-55", "55-65", "65-75", ">=75"]),
    "Model card calibration buckets must appear once in ascending order",
  );
  for (const groups of [
    card.calibration_buckets,
    Object.values(card.confidence_tiers),
    Object.values(card.per_league),
  ]) {
    assertData(
      groups.reduce((total, { n }) => total + n, 0) === matches_evaluated,
      "Model card group counts disagree with matches evaluated",
    );
  }
  for (const metrics of [
    card.headline_metrics,
    ...Object.values(card.per_league),
  ]) {
    assertData(
      metrics.exact_score_top1_hit_rate <= metrics.exact_score_top3_hit_rate,
      "Model card top-one hit rate exceeds its top-three hit rate",
    );
  }
}

export function checkExport(path: string, data: ExportData[keyof ExportData]) {
  if ("clubs" in data) {
    unique(data.clubs, ({ id }) => id, "club ID");
    unique(data.clubs, ({ slug }) => slug, "club slug");
  } else if ("profile" in data) {
    checkClub(path, data);
  } else if ("events" in data) {
    checkMatch(path, data);
  } else if ("matches" in data) {
    const { competition_id, season, matchweek, matches } = data;
    assertData(
      path === matchweekPath(competition_id, season, matchweek),
      "Matchweek keys do not match its path",
    );
    checkSeason(season);
    unique(matches, ({ id }) => id, "matchweek fixture ID");
    for (const fixture of matches) {
      checkFixture(fixture);
      assertData(
        fixture.competition_id === competition_id &&
          fixture.season === season &&
          fixture.matchweek === matchweek,
        `Fixture ${fixture.id} does not belong to this matchweek`,
      );
    }
  } else if ("evaluated_predictions" in data) {
    checkAccuracy(data);
  } else if ("backtest_window" in data) {
    checkModelCard(data);
  }
}
