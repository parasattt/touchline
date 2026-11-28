import type { LeagueCode } from "./types";
import { isLeagueCode, isSeason, parseMatchweek } from "./paths";
import { readAvailableExport, type createExportStore } from "./server";

export type ArchiveQuery = Record<string, string | string[] | undefined>;
type ArchiveLocation = {
  competition_id: LeagueCode;
  season: string;
  matchweek: number;
};

export function archiveHref(pathname: string, location: ArchiveLocation) {
  return {
    pathname,
    query: {
      league: location.competition_id,
      season: location.season,
      week: location.matchweek,
    },
  };
}

export function readArchiveWeek(
  store: ReturnType<typeof createExportStore>,
  query: ArchiveQuery,
) {
  const { league, season, week } = query;
  if (
    typeof league !== "string" ||
    !isLeagueCode(league) ||
    typeof season !== "string" ||
    !isSeason(season) ||
    typeof week !== "string"
  )
    return null;
  const number = parseMatchweek(week);
  if (number === null) return null;
  return readAvailableExport(() => store.matchweek(league, season, number));
}
