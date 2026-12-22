import "server-only";

import {
  loadUpcomingPredictions,
  type UpcomingPredictionItem,
} from "../predictions-core";
import { readLeagueCalendar } from "./league-calendar";
import {
  createExportStore,
  europeanCupCodes,
  readAvailableExport,
} from "./server";

export type { UpcomingPredictionItem };

export function readUpcomingPredictions() {
  const store = createExportStore();
  return loadUpcomingPredictions({
    readClubsIndex: () => readAvailableExport(() => store.root("clubs-index")),
    readMeta: () => readAvailableExport(() => store.root("meta")),
    readClub: (slug) => readAvailableExport(() => store.club(slug)),
    readMatch: (id) => readAvailableExport(() => store.match(id)),
    readExtraFixtures: () =>
      europeanCupCodes.flatMap((code) => {
        const { weeks } = readLeagueCalendar(store, code, undefined);
        return weeks.flatMap((week) =>
          week.matches.filter(
            (match) =>
              match.status === "scheduled" || match.status === "postponed",
          ),
        );
      }),
  });
}
