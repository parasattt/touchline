import {
  selectFeaturedFixtures,
  type UpcomingPredictionItem,
} from "../predictions-core";
import { readUpcomingPredictions } from "./predictions";

export type HomeFeaturedFixture = UpcomingPredictionItem;

export function readHomeData() {
  const { clubs, snapshot, fixtures } = readUpcomingPredictions();
  const featured = selectFeaturedFixtures(
    fixtures,
    snapshot?.generated_at ?? null,
  );
  return { clubs, featured, totalUpcoming: fixtures.length };
}
