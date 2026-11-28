import type { ClubRef, Fixture } from "./data/types";

type Row = {
  club: ClubRef;
  played: number;
  points: number;
  goalsFor: number;
  goalDifference: number;
};

function compare(a: Row, b: Row) {
  return (
    b.points - a.points ||
    b.goalDifference - a.goalDifference ||
    b.goalsFor - a.goalsFor
  );
}

export function calculateStandings(matches: Fixture[]) {
  const rows = new Map<string, Row>();
  for (const match of matches) {
    if (match.status !== "finished") continue;
    for (const side of ["home", "away"] as const) {
      const club = match[side];
      const row = rows.get(club.id) ?? {
        club,
        played: 0,
        points: 0,
        goalsFor: 0,
        goalDifference: 0,
      };
      const goalsFor = match.result[side];
      const goalsAgainst = match.result[side === "home" ? "away" : "home"];
      row.played += 1;
      row.goalsFor += goalsFor;
      row.goalDifference += goalsFor - goalsAgainst;
      row.points +=
        goalsFor > goalsAgainst ? 3 : goalsFor === goalsAgainst ? 1 : 0;
      rows.set(club.id, row);
    }
  }

  const sorted = [...rows.values()].sort(
    (a, b) => compare(a, b) || a.club.name.localeCompare(b.club.name),
  );
  let rank = 0;
  return sorted.map((row, index) => {
    if (!index || compare(row, sorted[index - 1]) !== 0) rank = index + 1;
    return { ...row, rank };
  });
}
