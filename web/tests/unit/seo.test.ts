import { describe, expect, it } from "vitest";
import {
  buildSitemap,
  localizedAlternates,
  siteOrigin,
  sportsEvent,
} from "../../src/lib/seo";
import type { Match } from "../../src/lib/data/types";
import finished from "../fixtures/exports/match/match-example-13.json";
import scheduled from "../fixtures/exports/match/match-example-14.json";

const origin = new URL("https://touchline.example");

describe("public SEO metadata", () => {
  it("uses a configured origin, then the Vercel production hostname, then localhost", () => {
    expect(
      siteOrigin("https://touchline.example/app?q=1", "project.vercel.app")
        .origin,
    ).toBe(origin.origin);
    expect(siteOrigin("javascript:alert(1)", "project.vercel.app").origin).toBe(
      "https://project.vercel.app",
    );
    expect(siteOrigin("https://user:secret@touchline.example", "").origin).toBe(
      "http://localhost:3000",
    );
  });

  it("makes each canonical self-referential and points x-default to English", () => {
    expect(localizedAlternates("kk", "/predictions", origin)).toEqual({
      canonical: "https://touchline.example/kk/predictions",
      languages: {
        en: "https://touchline.example/en/predictions",
        kk: "https://touchline.example/kk/predictions",
        ru: "https://touchline.example/ru/predictions",
        "x-default": "https://touchline.example/en/predictions",
      },
    });
  });

  it("covers all static routes, leagues, and exported details without duplicates", () => {
    const sitemap = buildSitemap(
      ["northbridge", "northbridge"],
      ["match-example-14", "match-example-14"],
      origin,
    );
    const urls = new Set(sitemap.map(({ url }) => url));
    expect(urls.size).toBe(sitemap.length);
    expect(urls.size).toBe(42);
    for (const locale of ["en", "kk", "ru"]) {
      for (const path of [
        "",
        "/predictions",
        "/accuracy",
        "/about-the-model",
        "/clubs/northbridge",
        "/leagues/PL",
        "/leagues/PD",
        "/leagues/BL1",
        "/leagues/SA",
        "/leagues/FL1",
        "/leagues/CL",
        "/leagues/EL",
        "/leagues/ECL",
        "/matches/match-example-14",
      ]) {
        expect(urls.has(`${origin.origin}/${locale}${path}`)).toBe(true);
      }
    }
    for (const entry of sitemap) {
      for (const alternate of Object.values(entry.alternates?.languages ?? {}))
        expect(urls.has(String(alternate))).toBe(true);
    }
  });

  it("describes recorded fixture facts without market or prediction fields", () => {
    const url = `${origin.origin}/en/matches/match-example-14`;
    const event = sportsEvent(
      scheduled as Match,
      "Harbour Athletic vs Northbridge FC",
      url,
    );
    expect(event).toEqual({
      "@context": "https://schema.org",
      "@type": "SportsEvent",
      name: "Harbour Athletic vs Northbridge FC",
      url,
      startDate: scheduled.kickoff_utc,
      location: { "@type": "Place", name: scheduled.venue },
      homeTeam: { "@type": "SportsTeam", name: scheduled.home.name },
      awayTeam: { "@type": "SportsTeam", name: scheduled.away.name },
      eventStatus: "https://schema.org/EventScheduled",
    });
    expect(JSON.stringify(event)).not.toMatch(
      /odds|betting|sportsbook|probability|prediction|offers/i,
    );
    expect(
      sportsEvent(finished as Match, "Finished fixture", url),
    ).not.toHaveProperty("eventStatus");
    expect(
      sportsEvent(
        {
          ...scheduled,
          status: "postponed",
          result: null,
          kickoff_utc: null,
          venue: null,
        } as Match,
        "Postponed fixture",
        url,
      ),
    ).toMatchObject({ eventStatus: "https://schema.org/EventPostponed" });
  });
});
