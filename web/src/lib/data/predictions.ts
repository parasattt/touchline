import "server-only";

import {
  loadUpcomingPredictions,
  type UpcomingPredictionItem,
} from "../predictions-core";
import { createExportStore, readAvailableExport } from "./server";

export type { UpcomingPredictionItem };

export function readUpcomingPredictions() {
  const store = createExportStore();
  return loadUpcomingPredictions({
    readClubsIndex: () => readAvailableExport(() => store.root("clubs-index")),
    readMeta: () => readAvailableExport(() => store.root("meta")),
    readClub: (slug) => readAvailableExport(() => store.club(slug)),
    readMatch: (id) => readAvailableExport(() => store.match(id)),
  });
}
