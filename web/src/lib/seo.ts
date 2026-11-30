import type { Metadata, MetadataRoute } from "next";
import { routing } from "../i18n/routing";
import { leagueCodes, type Fixture } from "./data/types";

export type Locale = (typeof routing.locales)[number];

export function siteOrigin(
  configured = process.env.NEXT_PUBLIC_SITE_URL,
  productionHost = process.env.VERCEL_PROJECT_PRODUCTION_URL,
): URL {
  for (const candidate of [
    configured,
    productionHost && `https://${productionHost}`,
  ]) {
    if (!candidate) continue;
    try {
      const url = new URL(candidate);
      if (
        (url.protocol === "https:" || url.protocol === "http:") &&
        !url.username &&
        !url.password
      ) {
        return new URL(url.origin);
      }
    } catch {
      // An unset or malformed URL falls back to the deployment host.
    }
  }
  return new URL("http://localhost:3000");
}

function localizedUrl(origin: URL, locale: Locale, pathname: string) {
  return new URL(`/${locale}${pathname}`, origin).href;
}

export function localizedAlternates(
  locale: Locale,
  pathname: string,
  origin = siteOrigin(),
) {
  return {
    canonical: localizedUrl(origin, locale, pathname),
    languages: {
      en: localizedUrl(origin, "en", pathname),
      kk: localizedUrl(origin, "kk", pathname),
      ru: localizedUrl(origin, "ru", pathname),
      "x-default": localizedUrl(origin, routing.defaultLocale, pathname),
    },
  };
}

export function pageMetadata(
  locale: Locale,
  pathname: string,
  title: string,
  description?: string,
  hasShareCard = false,
): Metadata {
  const alternates = localizedAlternates(locale, pathname);
  const image = `${alternates.canonical}/opengraph-image`;
  return {
    title,
    description,
    alternates,
    openGraph: {
      type: "website",
      siteName: "Touchline",
      url: alternates.canonical,
      title,
      description,
    },
    ...(hasShareCard && {
      twitter: {
        card: "summary_large_image",
        title,
        description,
        images: [{ url: image, alt: title }],
      },
    }),
  };
}

export function buildSitemap(
  clubSlugs: readonly string[],
  matchIds: readonly string[],
  origin = siteOrigin(),
): MetadataRoute.Sitemap {
  const pages = new Set([
    "",
    "/predictions",
    "/accuracy",
    "/about-the-model",
    ...clubSlugs.map((slug) => `/clubs/${slug}`),
    ...leagueCodes.map((code) => `/leagues/${code}`),
    ...matchIds.map((id) => `/matches/${id}`),
  ]);
  return [...pages].flatMap((pathname) =>
    routing.locales.map((locale) => {
      const { canonical, languages } = localizedAlternates(
        locale,
        pathname,
        origin,
      );
      return { url: canonical, alternates: { languages } };
    }),
  );
}

export function sportsEvent(match: Fixture, name: string, url: string) {
  const status = {
    scheduled: "EventScheduled",
    postponed: "EventPostponed",
    cancelled: "EventCancelled",
    finished: undefined,
    live: undefined,
    suspended: undefined,
  }[match.status];
  return {
    "@context": "https://schema.org",
    "@type": "SportsEvent",
    name,
    url,
    ...(match.kickoff_utc && { startDate: match.kickoff_utc }),
    ...(match.venue && { location: { "@type": "Place", name: match.venue } }),
    ...(status && { eventStatus: `https://schema.org/${status}` }),
    homeTeam: { "@type": "SportsTeam", name: match.home.name },
    awayTeam: { "@type": "SportsTeam", name: match.away.name },
  };
}
