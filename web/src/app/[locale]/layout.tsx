import type { Metadata } from "next";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";
import {
  AppShell,
  type AppShellLabels,
} from "@/components/app-shell/app-shell";
import { ClubsProvider } from "@/components/clubs-context";
import { AmbientBackdrop, MotionProvider } from "@/components/design-system";
import { TouchlineTheme } from "@/components/theme";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import {
  createExportStore,
  leagueCodes,
  readAvailableExport,
  type LeagueCode,
} from "@/lib/data/server";
import { resolveDataSource } from "@/lib/data/source";
import {
  display,
  displayCyrillic,
  displayCyrillicExtended,
  displayLatinExtended,
  ui,
  uiCyrillic,
  uiCyrillicExtended,
} from "./fonts";
import { siteOrigin } from "@/lib/seo";
import "../globals.css";

type LocaleParams = { params: Promise<{ locale: string }> };

export function generateStaticParams() {
  return routing.locales.map((locale) => ({ locale }));
}

export async function generateMetadata({
  params,
}: LocaleParams): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();

  const t = await getTranslations({ locale, namespace: "Shell" });
  return {
    metadataBase: siteOrigin(),
    title: { default: "Touchline", template: "%s | Touchline" },
    description: t("description"),
  };
}

export default async function LocaleLayout({
  children,
  params,
}: LocaleParams & { children: ReactNode }) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();

  setRequestLocale(locale);
  const [t, model, nav, league, palette] = await Promise.all([
    getTranslations({ locale, namespace: "Shell" }),
    getTranslations({ locale, namespace: "Model" }),
    getTranslations({ locale, namespace: "Nav" }),
    getTranslations({ locale, namespace: "Leagues" }),
    getTranslations({ locale, namespace: "SearchPalette" }),
  ]);

  const store = createExportStore();
  const clubs =
    readAvailableExport(() => store.root("clubs-index"))?.clubs ?? [];
  const leagues = Object.fromEntries(
    leagueCodes.map((code) => [code, league(code)]),
  ) as Record<LeagueCode, string>;

  const showSampleBanner =
    process.env.NODE_ENV !== "production" && resolveDataSource().sample;

  const shellLabels: AppShellLabels = {
    primaryNav: nav("primary"),
    mobileNav: nav("mobile"),
    language: t("language"),
    theme: t("theme"),
    predictions: nav("predictions"),
    leagues: nav("leagues"),
    accuracy: nav("accuracy"),
    aboutModel: nav("aboutModel"),
    search: nav("search"),
    more: nav("more"),
    moreClose: nav("moreClose"),
    home: nav("home"),
    command: {
      title: palette("title"),
      placeholder: palette("placeholder"),
      empty: palette("empty"),
      close: palette("close"),
      quickLinks: palette("quickLinks"),
      predictionsLink: palette("predictionsLink"),
      clubsHeading: palette("clubsHeading"),
      hint: palette("hint"),
    },
  };

  const fontClasses =
    locale === "en"
      ? [display.variable, displayLatinExtended.variable, ui.variable]
      : [
          display.variable,
          displayLatinExtended.variable,
          displayCyrillic.variable,
          displayCyrillicExtended.variable,
          ui.variable,
          uiCyrillic.variable,
          uiCyrillicExtended.variable,
        ];

  return (
    <html lang={locale} suppressHydrationWarning>
      <body className={fontClasses.join(" ")}>
        <NextIntlClientProvider messages={null}>
          <TouchlineTheme>
            <MotionProvider>
              <ClubsProvider clubs={clubs}>
                <AmbientBackdrop />
                <a className="skip-link" href="#main-content">
                  {t("skip")}
                </a>
                {showSampleBanner && (
                  <p
                    lang="en"
                    className="bg-amber-300 px-5 py-2 text-center text-sm font-bold tracking-wide text-amber-950"
                  >
                    SAMPLE DATA
                  </p>
                )}
                <AppShell
                  locale={locale}
                  leagues={leagues}
                  labels={shellLabels}
                />
                <main
                  id="main-content"
                  className="site-width flex flex-1 items-center"
                  tabIndex={-1}
                >
                  {children}
                </main>
                <footer className="site-footer">
                  <div className="site-width site-footer-content">
                    <div>
                      <p>{t("disclaimer")}</p>
                      <p className="mt-2">{t("sources")}</p>
                    </div>
                    <div className="flex flex-wrap gap-x-4 gap-y-2 text-primary">
                      <Link href="/accuracy" className="hover:underline">
                        {t("accuracy")}
                      </Link>
                      <Link href="/about-the-model" className="hover:underline">
                        {model("title")}
                      </Link>
                    </div>
                  </div>
                </footer>
              </ClubsProvider>
            </MotionProvider>
          </TouchlineTheme>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
