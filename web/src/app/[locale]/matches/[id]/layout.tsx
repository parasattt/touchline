import type { ReactNode } from "react";
import { cache } from "react";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import type { Metadata } from "next";
import { routing } from "@/i18n/routing";
import { isMatchId } from "@/lib/data/paths";
import { createExportStore, readAvailableExport } from "@/lib/data/server";
import { localizedAlternates, pageMetadata, sportsEvent } from "@/lib/seo";

type MatchParams = { params: Promise<{ locale: string; id: string }> };

const readMatch = cache((id: string) =>
  isMatchId(id)
    ? readAvailableExport(() => createExportStore().match(id))
    : null,
);

export async function generateMetadata({
  params,
}: MatchParams): Promise<Metadata> {
  const { id, locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const match = readMatch(id);

  // Archive-only pages need a league/season/week query to resolve a fixture.
  if (!match) return { openGraph: { images: [] } };

  const t = await getTranslations({ locale, namespace: "Match" });
  const league = await getTranslations({ locale, namespace: "Leagues" });
  return pageMetadata(
    locale,
    `/matches/${id}`,
    t("title", { home: match.home.name, away: match.away.name }),
    league(match.competition_id),
    true,
  );
}

export default async function MatchLayout({
  children,
  params,
}: MatchParams & { children: ReactNode }) {
  const { id, locale } = await params;
  if (!hasLocale(routing.locales, locale)) return children;
  const match = readMatch(id);
  if (!match) return children;

  const t = await getTranslations({ locale, namespace: "Match" });
  const name = t("title", { home: match.home.name, away: match.away.name });
  const { canonical } = localizedAlternates(locale, `/matches/${id}`);
  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{
          __html: JSON.stringify(sportsEvent(match, name, canonical)).replace(
            /</g,
            "\\u003c",
          ),
        }}
      />
      {children}
    </>
  );
}
