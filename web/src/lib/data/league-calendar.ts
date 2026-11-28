import { readdirSync } from "node:fs";
import { join } from "node:path";
import { isSeason, parseMatchweek } from "./paths";
import { readAvailableExport, type createExportStore } from "./server";
import type { LeagueCode } from "./types";

function readDirectory(directory: string) {
  try {
    return readdirSync(/* turbopackIgnore: true */ directory, {
      withFileTypes: true,
    });
  } catch (error) {
    if (error instanceof Error && "code" in error && error.code === "ENOENT") {
      console.warn(error.message);
      return [];
    }
    throw error;
  }
}

export function readLeagueCalendar(
  store: ReturnType<typeof createExportStore>,
  code: LeagueCode,
  querySeason: unknown,
) {
  const directory = join(store.dataDir, "league", code);
  const seasons = readDirectory(directory)
    .filter((entry) => entry.isDirectory() && isSeason(entry.name))
    .map((entry) => entry.name)
    .sort((a, b) => b.localeCompare(a));
  const season =
    typeof querySeason === "string" && seasons.includes(querySeason)
      ? querySeason
      : seasons[0];
  const weeks = season
    ? readDirectory(join(directory, season))
        .flatMap((entry) => {
          const filename = entry.isFile()
            ? /^matchweek-(\d+)\.json$/.exec(entry.name)
            : null;
          const week = filename ? parseMatchweek(filename[1]) : null;
          if (week === null) return [];
          const exportData = readAvailableExport(() =>
            store.matchweek(code, season, week),
          );
          return exportData ? [exportData] : [];
        })
        .sort((a, b) => a.matchweek - b.matchweek)
    : [];
  return { seasons, season, weeks };
}
