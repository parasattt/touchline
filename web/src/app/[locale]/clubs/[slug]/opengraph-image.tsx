import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  ShareBadge,
  ShareCard,
  shareImage,
  shareSize,
} from "@/components/share/share-card";
import { routing } from "@/i18n/routing";
import { isClubSlug } from "@/lib/data/paths";
import { createExportStore, readAvailableExport } from "@/lib/data/server";

export const alt = "Touchline";
export const size = shareSize;
export const contentType = "image/png";

const formColors = { W: "#55EABB", D: "#FCD780", L: "#FFA4A4" };

export default async function Image({
  params,
}: {
  params: Promise<{ locale: string; slug: string }>;
}) {
  const { locale, slug } = await params;
  if (!hasLocale(routing.locales, locale) || !isClubSlug(slug))
    return new Response(null, { status: 404 });

  const store = createExportStore();
  const club = readAvailableExport(() => store.club(slug));
  const profile =
    club?.profile ??
    store.root("clubs-index").clubs.find((club) => club.slug === slug);
  if (!profile) return new Response(null, { status: 404 });

  const [t, fixture, league] = await Promise.all([
    getTranslations({ locale, namespace: "Club" }),
    getTranslations({ locale, namespace: "Fixture" }),
    getTranslations({ locale, namespace: "Leagues" }),
  ]);
  const number = new Intl.NumberFormat(locale);
  const standing = club?.standing;
  return shareImage(
    <ShareCard league={league(profile.league)} context={club?.season}>
      <div style={{ display: "flex", alignItems: "center", gap: 28 }}>
        <ShareBadge club={profile} />
        <div style={{ display: "flex", fontSize: 60 }}>{profile.name}</div>
      </div>
      <div
        style={{
          display: "flex",
          flexDirection: "column",
          gap: 22,
          marginTop: 42,
          fontSize: 28,
        }}
      >
        <div style={{ color: "#CEDAF0" }}>
          {standing
            ? `${t("position")} · ${number.format(standing.rank)}    |    ${t("points")} · ${number.format(standing.points)}`
            : `${t("standing")} · ${fixture("unavailable")}`}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <span style={{ color: "#CEDAF0", marginRight: 8 }}>{t("form")}</span>
          {club?.last_5_form.length ? (
            club.last_5_form.slice(0, 5).map((result, index) => (
              <div
                key={index}
                style={{
                  display: "flex",
                  width: 56,
                  height: 56,
                  borderRadius: 28,
                  alignItems: "center",
                  justifyContent: "center",
                  background: "#17243A",
                  color: formColors[result],
                }}
              >
                {t(`formShort${result}`)}
              </div>
            ))
          ) : (
            <span style={{ color: "#CEDAF0" }}>{fixture("unavailable")}</span>
          )}
        </div>
      </div>
    </ShareCard>,
  );
}
