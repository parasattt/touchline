import { existsSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { CLUB_CREST_COUNT, getClubCrestPath } from "../../src/lib/club-crests";
import { leagueCodes } from "../../src/lib/data/types";
import { getLeagueLogoPath } from "../../src/lib/league-logos";

const publicDir = path.resolve(import.meta.dirname, "../../public");

describe("club and league crest assets", () => {
  it("maps top European clubs to existing self-hosted WebP crests", () => {
    expect(CLUB_CREST_COUNT).toBeGreaterThanOrEqual(96);
    for (const id of [
      "arsenal",
      "real-madrid",
      "barcelona",
      "bayern-munich",
      "inter-milan",
      "paris-sg",
    ]) {
      const crestPath = getClubCrestPath(id);
      expect(crestPath).toBe(`/crests/${id}.webp`);
      expect(existsSync(path.join(publicDir, crestPath!))).toBe(true);
    }
  });

  it("falls back to null for unmapped or sample-fixture clubs", () => {
    expect(getClubCrestPath("northbridge")).toBeNull();
    expect(getClubCrestPath("old-town")).toBeNull();
    expect(getClubCrestPath("unknown-club", "still-unknown")).toBeNull();
  });

  it("maps all five leagues to existing WebP logos", () => {
    for (const code of leagueCodes) {
      const logoPath = getLeagueLogoPath(code);
      expect(existsSync(path.join(publicDir, logoPath))).toBe(true);
    }
  });
});
