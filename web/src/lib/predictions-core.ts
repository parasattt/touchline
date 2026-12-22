import {
  leagueCodes,
  type ClubRef,
  type ConfidenceTier,
  type ExportData,
  type Fixture,
  type LeagueCode,
  type Match,
} from "./data/types";

export type LocaleCode = "en" | "kk" | "ru";

export type UpcomingPredictionSummary = {
  predicted_score: { home: number; away: number };
  predicted_score_probability: number | null;
  probabilities: { home_win: number; draw: number; away_win: number };
  confidence: number;
  confidence_tier: ConfidenceTier | null;
  uses_template: Record<LocaleCode, boolean>;
};

export type UpcomingPredictionItem = {
  id: string;
  competition_id: LeagueCode;
  season: string;
  matchweek: number;
  status: Fixture["status"];
  kickoff_utc: string | null;
  venue: string | null;
  home: ClubRef;
  away: ClubRef;
  searchText: string;
  prediction: UpcomingPredictionSummary | null;
};

export type PredictionsStoreReader = {
  readClubsIndex: () => ExportData["clubs-index"] | null;
  readMeta: () => ExportData["meta"] | null;
  readClub: (slug: string) => ExportData["club"] | null;
  readMatch: (id: string) => Match | null;
  readExtraFixtures?: () => Fixture[];
};

type ClubUpcomingEntry = ExportData["club"]["next_fixtures"][number];

const weekInMilliseconds = 7 * 24 * 60 * 60 * 1_000;

function normalizeSearchToken(value: string) {
  return value
    .normalize("NFKD")
    .replace(/\p{M}+/gu, "")
    .toLowerCase();
}

function exactScoreProbability(
  prediction: NonNullable<Match["prediction"]>,
): number | null {
  if (typeof prediction.predicted_score_probability === "number") {
    return prediction.predicted_score_probability;
  }
  const top = prediction.top_scorelines[0];
  if (
    top &&
    top.score.home === prediction.predicted_score.home &&
    top.score.away === prediction.predicted_score.away
  ) {
    return top.probability;
  }
  return null;
}

function buildPredictionSummary(
  preview: ClubUpcomingEntry["prediction_preview"],
  match: Match | null,
): UpcomingPredictionSummary | null {
  const full = match?.prediction ?? null;
  if (full) {
    return {
      predicted_score: full.predicted_score,
      predicted_score_probability: exactScoreProbability(full),
      probabilities: full.probabilities,
      confidence: full.confidence,
      confidence_tier: full.confidence_tier ?? null,
      uses_template: {
        en: Boolean(full.why.en && full.why_source?.en === "template"),
        kk: Boolean(full.why.kk && full.why_source?.kk === "template"),
        ru: Boolean(full.why.ru && full.why_source?.ru === "template"),
      },
    };
  }
  if (preview) {
    return {
      predicted_score: preview.predicted_score,
      predicted_score_probability: null,
      probabilities: preview.probabilities,
      confidence: preview.confidence,
      confidence_tier: null,
      uses_template: { en: false, kk: false, ru: false },
    };
  }
  return null;
}

export function buildUpcomingPredictionItem(
  entry: ClubUpcomingEntry,
  detail: Match | null,
  aliasesByClubId?: Map<string, string[]>,
): UpcomingPredictionItem {
  const { fixture, prediction_preview: preview } = entry;
  const searchTokens = [
    fixture.home.name,
    fixture.home.short_name,
    ...(aliasesByClubId?.get(fixture.home.id) ?? []),
    fixture.away.name,
    fixture.away.short_name,
    ...(aliasesByClubId?.get(fixture.away.id) ?? []),
  ];

  return {
    id: fixture.id,
    competition_id: fixture.competition_id,
    season: fixture.season,
    matchweek: fixture.matchweek,
    status: fixture.status,
    kickoff_utc: fixture.kickoff_utc,
    venue: fixture.venue,
    home: fixture.home,
    away: fixture.away,
    searchText: normalizeSearchToken(searchTokens.join(" ")),
    prediction: buildPredictionSummary(preview, detail),
  };
}

export function loadUpcomingPredictions(reader: PredictionsStoreReader) {
  const clubs = reader.readClubsIndex()?.clubs ?? [];
  const snapshot = reader.readMeta();
  const aliasesByClubId = new Map<string, string[]>();
  for (const club of clubs) {
    aliasesByClubId.set(club.id, club.aliases);
  }

  const deduped = new Map<string, ClubUpcomingEntry>();
  for (const club of clubs) {
    const profile = reader.readClub(club.slug);
    for (const upcoming of profile?.next_fixtures ?? []) {
      if (upcoming.fixture.status === "finished") continue;
      const existing = deduped.get(upcoming.fixture.id);
      if (
        !existing ||
        (!existing.prediction_preview && upcoming.prediction_preview)
      ) {
        deduped.set(upcoming.fixture.id, upcoming);
      }
    }
  }

  for (const fixture of reader.readExtraFixtures?.() ?? []) {
    if (fixture.status !== "scheduled" && fixture.status !== "postponed")
      continue;
    if (!deduped.has(fixture.id)) {
      deduped.set(fixture.id, { fixture, prediction_preview: null });
    }
  }

  const items: UpcomingPredictionItem[] = [];
  for (const entry of deduped.values()) {
    const detail = reader.readMatch(entry.fixture.id);
    items.push(buildUpcomingPredictionItem(entry, detail, aliasesByClubId));
  }

  items.sort((a, b) => {
    if (a.kickoff_utc && b.kickoff_utc) {
      return (
        a.kickoff_utc.localeCompare(b.kickoff_utc) || a.id.localeCompare(b.id)
      );
    }
    if (a.kickoff_utc) return -1;
    if (b.kickoff_utc) return 1;
    return a.id.localeCompare(b.id);
  });

  return {
    clubs,
    snapshot,
    fixtures: items,
  };
}

export function selectFeaturedFixtures(
  items: UpcomingPredictionItem[],
  snapshotGeneratedAt: string | null,
): UpcomingPredictionItem[] {
  if (!snapshotGeneratedAt) return [];
  const start = Date.parse(snapshotGeneratedAt);
  if (Number.isNaN(start)) return [];

  const inWindow = items
    .filter((item) => {
      if (!item.kickoff_utc || item.status !== "scheduled") return false;
      const kickoff = Date.parse(item.kickoff_utc);
      return kickoff >= start && kickoff < start + weekInMilliseconds;
    })
    .sort(
      (a, b) =>
        Number(Boolean(b.prediction)) - Number(Boolean(a.prediction)) ||
        (a.kickoff_utc ?? "").localeCompare(b.kickoff_utc ?? ""),
    );

  const byLeague = new Map<LeagueCode, UpcomingPredictionItem>();
  for (const item of inWindow) {
    if (!byLeague.has(item.competition_id)) {
      byLeague.set(item.competition_id, item);
    }
  }

  const featured: UpcomingPredictionItem[] = [];
  for (const league of leagueCodes) {
    const match = byLeague.get(league);
    if (match) featured.push(match);
  }
  return featured;
}

export function selectNextUpRail(
  items: UpcomingPredictionItem[],
  snapshotGeneratedAt: string | null,
  limit = 8,
): UpcomingPredictionItem[] {
  const featured = selectFeaturedFixtures(items, snapshotGeneratedAt);
  const picked = new Map<string, UpcomingPredictionItem>();
  for (const item of featured) {
    picked.set(item.id, item);
  }

  const rest = [...items].sort(
    (a, b) =>
      Number(Boolean(b.prediction)) - Number(Boolean(a.prediction)) ||
      (a.kickoff_utc ?? "9999").localeCompare(b.kickoff_utc ?? "9999") ||
      a.id.localeCompare(b.id),
  );
  for (const item of rest) {
    if (picked.size >= limit) break;
    if (!picked.has(item.id)) picked.set(item.id, item);
  }

  return [...picked.values()].sort(
    (a, b) =>
      (a.kickoff_utc ?? "9999").localeCompare(b.kickoff_utc ?? "9999") ||
      a.id.localeCompare(b.id),
  );
}

export function sortUpcomingPredictions(
  items: UpcomingPredictionItem[],
  sortBy: "time" | "confidence",
): UpcomingPredictionItem[] {
  const copy = [...items];
  if (sortBy === "confidence") {
    copy.sort((a, b) => {
      const aConf = a.prediction?.confidence ?? -1;
      const bConf = b.prediction?.confidence ?? -1;
      if (bConf !== aConf) return bConf - aConf;
      return (
        (a.kickoff_utc ?? "9999").localeCompare(b.kickoff_utc ?? "9999") ||
        a.id.localeCompare(b.id)
      );
    });
    return copy;
  }

  copy.sort((a, b) => {
    if (a.kickoff_utc && b.kickoff_utc) {
      return (
        a.kickoff_utc.localeCompare(b.kickoff_utc) || a.id.localeCompare(b.id)
      );
    }
    if (a.kickoff_utc) return -1;
    if (b.kickoff_utc) return 1;
    return a.id.localeCompare(b.id);
  });
  return copy;
}

export function filterUpcomingPredictions(
  items: UpcomingPredictionItem[],
  league: LeagueCode | "ALL",
  clubQuery: string,
): UpcomingPredictionItem[] {
  const normalizedQuery = normalizeSearchToken(clubQuery.trim());
  return items.filter((item) => {
    if (league !== "ALL" && item.competition_id !== league) return false;
    if (normalizedQuery && !item.searchText.includes(normalizedQuery)) {
      return false;
    }
    return true;
  });
}
