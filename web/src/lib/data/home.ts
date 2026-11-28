import {
  createExportStore,
  leagueCodes,
  readAvailableExport,
  type ExportData,
  type LeagueCode,
} from "./server";

const weekInMilliseconds = 7 * 24 * 60 * 60 * 1_000;
type UpcomingFixture = ExportData["club"]["next_fixtures"][number];

export function readHomeData() {
  const store = createExportStore();
  const clubs =
    readAvailableExport(() => store.root("clubs-index"))?.clubs ?? [];
  const snapshot = readAvailableExport(() => store.root("meta"));
  const featured: UpcomingFixture[] = [];
  if (!snapshot) return { clubs, featured };

  const start = Date.parse(snapshot.generated_at);
  const fixtures = new Map<string, UpcomingFixture>();
  for (const club of clubs) {
    const profile = readAvailableExport(() => store.club(club.slug));
    for (const upcoming of profile?.next_fixtures ?? []) {
      const { fixture } = upcoming;
      if (!fixture.kickoff_utc || fixture.status !== "scheduled") continue;
      const kickoff = Date.parse(fixture.kickoff_utc);
      if (kickoff < start || kickoff >= start + weekInMilliseconds) continue;
      if (!fixtures.has(fixture.id) || upcoming.prediction_preview)
        fixtures.set(fixture.id, upcoming);
    }
  }

  const byLeague = new Map<LeagueCode, UpcomingFixture>();
  const ordered = [...fixtures.values()].sort(
    (a, b) =>
      Number(Boolean(b.prediction_preview)) -
        Number(Boolean(a.prediction_preview)) ||
      (a.fixture.kickoff_utc ?? "").localeCompare(b.fixture.kickoff_utc ?? ""),
  );
  for (const upcoming of ordered) {
    const league = upcoming.fixture.competition_id;
    if (!byLeague.has(league)) byLeague.set(league, upcoming);
  }
  for (const league of leagueCodes) {
    const upcoming = byLeague.get(league);
    if (upcoming) featured.push(upcoming);
  }

  return { clubs, featured };
}
