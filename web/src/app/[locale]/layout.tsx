import type { Metadata } from "next";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";
import { ThemeToggle, TouchlineTheme } from "@/components/theme";
import { Link } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import { resolveDataSource } from "@/lib/data/source";
import { editorial, ui, uiCyrillic, uiCyrillicExtended } from "./fonts";
import "../globals.css";

const languageNames = { en: "English", kk: "Қазақша", ru: "Русский" };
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
  return { title: "Touchline", description: t("description") };
}

export default async function LocaleLayout({
  children,
  params,
}: LocaleParams & { children: ReactNode }) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();

  setRequestLocale(locale);
  const [t, model] = await Promise.all([
    getTranslations({ locale, namespace: "Shell" }),
    getTranslations({ locale, namespace: "Model" }),
  ]);
  const showSampleBanner =
    process.env.NODE_ENV !== "production" && resolveDataSource().sample;

  return (
    <html lang={locale} suppressHydrationWarning>
      <body
        className={[
          editorial.variable,
          ui.variable,
          uiCyrillic.variable,
          uiCyrillicExtended.variable,
        ].join(" ")}
      >
        <NextIntlClientProvider messages={null}>
          <TouchlineTheme>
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
            <header className="site-header">
              <div className="site-width flex flex-wrap items-center justify-between gap-x-6 gap-y-2 py-3">
                <Link href="/" className="brand" aria-label="Touchline">
                  Touchline<span aria-hidden="true">.</span>
                </Link>
                <div className="flex items-center gap-2 sm:gap-4">
                  <nav aria-label={t("language")} className="flex gap-1">
                    {routing.locales.map((language) => (
                      <Link
                        key={language}
                        href="/"
                        locale={language}
                        aria-label={`${language.toUpperCase()} ${languageNames[language]}`}
                        aria-current={language === locale ? "page" : undefined}
                        hrefLang={language}
                        lang={language}
                        className="language-link"
                      >
                        {language.toUpperCase()}
                      </Link>
                    ))}
                  </nav>
                  <ThemeToggle label={t("theme")} />
                </div>
              </div>
            </header>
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
          </TouchlineTheme>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
