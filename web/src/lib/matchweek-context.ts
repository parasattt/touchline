import type { ExportData, Fixture, Match } from "./data/types";
import {
  buildUpcomingPredictionItem,
  type UpcomingPredictionItem,
} from "./predictions-core";

export type MatchNavTarget = {
  id: string;
  home: Fixture["home"];
  away: Fixture["away"];
  status: Fixture["status"];
  result: Fixture["result"];
};

export type MatchweekContext = {
  prev: MatchNavTarget | null;
  next: MatchNavTarget | null;
  morePredictions: UpcomingPredictionItem[];
};

function compareFixturesChronological(a: Fixture, b: Fixture): number {
  if (a.kickoff_utc && b.kickoff_utc) {
    return (
      a.kickoff_utc.localeCompare(b.kickoff_utc) || a.id.localeCompare(b.id)
    );
  }
  if (a.kickoff_utc) return -1;
  if (b.kickoff_utc) return 1;
  return a.id.localeCompare(b.id);
}

function toNavTarget(fixture: Fixture): MatchNavTarget {
  return {
    id: fixture.id,
    home: fixture.home,
    away: fixture.away,
    status: fixture.status,
    result: fixture.result,
  };
}

export function buildMatchweekContext(
  currentMatchId: string,
  week: ExportData["matchweek"] | null,
  readMatch: (id: string) => Match | null,
  options: { maxRailItems?: number; includeDetails?: boolean } = {},
): MatchweekContext {
  if (!week || week.matches.length === 0) {
    return { prev: null, next: null, morePredictions: [] };
  }

  const maxRailItems = options.maxRailItems ?? 6;
  const includeDetails = options.includeDetails ?? true;

  const ordered = [...week.matches].sort(compareFixturesChronological);
  const currentIndex = ordered.findIndex(
    (entry) => entry.id === currentMatchId,
  );

  const prev = currentIndex > 0 ? toNavTarget(ordered[currentIndex - 1]) : null;
  const next =
    currentIndex >= 0 && currentIndex < ordered.length - 1
      ? toNavTarget(ordered[currentIndex + 1])
      : null;

  const siblings = ordered
    .filter((entry) => entry.id !== currentMatchId)
    .sort(
      (a, b) =>
        Number(b.status === "scheduled") - Number(a.status === "scheduled") ||
        compareFixturesChronological(a, b),
    );
  if (!siblings.length || !includeDetails) {
    return { prev, next, morePredictions: [] };
  }

  const enriched: UpcomingPredictionItem[] = [];
  for (const fixture of siblings) {
    if (enriched.length >= maxRailItems) break;
    const detail = readMatch(fixture.id);
    if (!detail?.prediction) continue;
    const item = buildUpcomingPredictionItem(
      { fixture, prediction_preview: null },
      detail,
    );
    enriched.push({
      ...item,
      venue: null,
      season: "",
      matchweek: 0,
      searchText: "",
      home: { ...item.home, slug: "" },
      away: { ...item.away, slug: "" },
    });
  }

  return {
    prev,
    next,
    morePredictions: enriched,
  };
}
