import "server-only";

export { createExportStore } from "./store.ts";
export { domesticLeagueCodes, europeanCupCodes, leagueCodes } from "./types.ts";
export type {
  ClubRef,
  CompetitionType,
  DomesticLeagueCode,
  EuropeanCupCode,
  ExportData,
  Fixture,
  LeagueCode,
  Match,
} from "./types.ts";

export function readAvailableExport<T>(read: () => T): T | null {
  try {
    return read();
  } catch (error) {
    if (
      error instanceof Error &&
      error.cause instanceof Error &&
      "code" in error.cause &&
      error.cause.code === "ENOENT"
    ) {
      console.warn(error.message);
      return null;
    }
    throw error;
  }
}
