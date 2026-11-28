import { describe, expect, it } from "vitest";
import {
  clubAccent,
  clubMonogram,
  clubSurfaces,
  contrastRatio,
} from "../../src/lib/club-brand";

describe("club branding", () => {
  it.each(["#ffffff", "#000000", "#124d9d", "#d90429", "#777777", "#00ff00"])(
    "keeps %s readable on both badge surfaces",
    (color) => {
      for (const surface of Object.values(clubSurfaces)) {
        expect(
          contrastRatio(clubAccent(color, surface), surface),
        ).toBeGreaterThanOrEqual(4.5);
      }
    },
  );

  it("leaves a passing club color unchanged", () => {
    expect(clubAccent("#FFDD00", clubSurfaces.dark)).toBe("#FFDD00");
  });

  it("generates monograms from Latin and Cyrillic names", () => {
    expect(clubMonogram("Manchester City")).toBe("MC");
    expect(clubMonogram("Бавария")).toBe("БАВ");
    expect(clubMonogram("Қайрат Алматы")).toBe("ҚА");
    expect(clubMonogram("Ko\u0308ln")).toBe("KÖL");
  });
});
