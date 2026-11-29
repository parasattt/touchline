import { describe, expect, it } from "vitest";
import { clubSurfaces, contrastRatio } from "../../src/lib/club-brand";
import { leagueCodes } from "../../src/lib/data/types";
import { leagueThemes } from "../../src/lib/league-theme";

describe("league theme contrast", () => {
  it.each(leagueCodes)(
    "meets WCAG AA (>= 4.5:1) for %s accents on dark and light cards",
    (code) => {
      const theme = leagueThemes[code];
      expect(
        contrastRatio(theme.accentDark, clubSurfaces.dark),
      ).toBeGreaterThanOrEqual(4.5);
      expect(
        contrastRatio(theme.accentLight, clubSurfaces.light),
      ).toBeGreaterThanOrEqual(4.5);
    },
  );
});
