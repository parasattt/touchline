import { describe, expect, it } from "vitest";
import { createClubSearch } from "../../src/lib/club-search";
import type { ExportData } from "../../src/lib/data/types";

type IndexedClub = ExportData["clubs-index"]["clubs"][number];
const rows: [string, string, string, IndexedClub["league"], string[]][] = [
  ["atletico-madrid", "Atlético Madrid", "Atlético", "PD", ["ATM"]],
  [
    "real-madrid",
    "Real Madrid",
    "Real Madrid",
    "PD",
    ["Madrid", "Real", "RMA"],
  ],
  ["bayern-munich", "Bayern München", "Bayern", "BL1", ["BMU"]],
  ["manchester-city", "Manchester City", "Man City", "PL", ["MCI"]],
  ["paris-sg", "Paris Saint-Germain", "PSG", "FL1", ["Paris SG"]],
  ["inter-milan", "Inter Milan", "Inter", "SA", ["INT"]],
];
const clubs: IndexedClub[] = rows.map(
  ([slug, name, shortName, league, aliases]) => ({
    id: slug,
    slug,
    name,
    short_name: shortName,
    primary_color: "#112233",
    league,
    aliases,
  }),
);

describe("club search", () => {
  const search = createClubSearch(clubs);

  it.each([
    ["real madrid", "real-madrid"],
    ["madrid", "real-madrid"],
    ["real", "real-madrid"],
    ["RMA", "real-madrid"],
    ["Bayern", "bayern-munich"],
    ["bayern munchen", "bayern-munich"],
    ["Man City", "manchester-city"],
    ["PSG", "paris-sg"],
    ["Inter", "inter-milan"],
    ["atletico", "atletico-madrid"],
    ["saint-germain", "paris-sg"],
  ])("finds %s", (query, slug) => {
    expect(search(query)[0]?.slug).toBe(slug);
  });

  it("returns no clubs for empty and unmatched queries", () => {
    expect(search("  ")).toEqual([]);
    expect(search("unknown club")).toEqual([]);
  });
});
