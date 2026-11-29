import {
  selectFeaturedFixtures,
  selectNextUpRail,
  type UpcomingPredictionItem,
} from "../predictions-core";
import { readUpcomingPredictions } from "./predictions";
import {
  createExportStore,
  leagueCodes,
  readAvailableExport,
  type LeagueCode,
} from "./server";

export type HomeFeaturedFixture = UpcomingPredictionItem;

export function readHomeData() {
  const { clubs, snapshot, fixtures } = readUpcomingPredictions();
  const store = createExportStore();
  const modelCard = readAvailableExport(() => store.root("model-card"));
  const featured = selectFeaturedFixtures(
    fixtures,
    snapshot?.generated_at ?? null,
  );
  const nextUp = selectNextUpRail(fixtures, snapshot?.generated_at ?? null, 8);
  const leagueCounts = Object.fromEntries(
    leagueCodes.map((code) => [code, 0]),
  ) as Record<LeagueCode, number>;
  for (const fixture of fixtures) {
    leagueCounts[fixture.competition_id] += 1;
  }

  return {
    clubs,
    featured,
    nextUp,
    leagueCounts,
    totalUpcoming: fixtures.length,
    modelCard,
    snapshot,
  };
}
