import { describe, expect, it } from "vitest";
import type { ClubRef, Fixture } from "../../src/lib/data/types";
import { calculateStandings } from "../../src/lib/league-standings";

function club(id: string): ClubRef {
  return { id, slug: id, name: id, short_name: id, primary_color: "#112233" };
}

function fixture(
  home: string,
  away: string,
  score: Fixture["result"],
): Fixture {
  const data = {
    id: `${home}-${away}`,
    competition_id: "PL",
    competition_type: "league",
    season: "2026-2027",
    matchweek: 1,
    kickoff_utc: null,
    venue: null,
    home: club(home),
    away: club(away),
  } as const;
  return score
    ? { ...data, status: "finished", result: score }
    : { ...data, status: "scheduled", result: null };
}

describe("results-based standings", () => {
  it("uses finished results and breaks points ties by goal difference", () => {
    const standings = calculateStandings([
      fixture("north", "east", { home: 3, away: 0 }),
      fixture("south", "west", { home: 1, away: 0 }),
      fixture("north", "south", { home: 1, away: 1 }),
      fixture("river", "park", null),
    ]);
    expect(
      standings.map(({ club, played, points, rank }) => [
        club.id,
        played,
        points,
        rank,
      ]),
    ).toEqual([
      ["north", 2, 4, 1],
      ["south", 2, 4, 2],
      ["west", 1, 0, 3],
      ["east", 1, 0, 4],
    ]);
  });

  it("shares the rank when results supply no separating statistic", () => {
    const standings = calculateStandings([
      fixture("east", "west", { home: 0, away: 0 }),
    ]);
    expect(standings.map(({ rank, points }) => [rank, points])).toEqual([
      [1, 1],
      [1, 1],
    ]);
    expect(calculateStandings([fixture("north", "south", null)])).toEqual([]);
  });
});
