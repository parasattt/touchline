"use client";

import {
  BarChart2,
  CalendarRange,
  Home,
  Info,
  MoreHorizontal,
  Search,
  Trophy,
  X,
} from "lucide-react";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useId, useState } from "react";
import { useClubs } from "@/components/clubs-context";
import { ThemeToggle } from "@/components/theme";
import { Link, usePathname } from "@/i18n/navigation";
import { routing } from "@/i18n/routing";
import type { LeagueCode } from "@/lib/data/types";
import type { LocaleCode } from "@/lib/predictions-core";
import type { CommandSearchLabels } from "./command-search";

const CommandSearch = dynamic(
  () => import("./command-search").then((mod) => mod.CommandSearch),
  { ssr: false },
);

const languageNames: Record<LocaleCode, string> = {
  en: "English",
  kk: "Қазақша",
  ru: "Русский",
};

export type AppShellLabels = {
  primaryNav: string;
  mobileNav: string;
  language: string;
  theme: string;
  predictions: string;
  leagues: string;
  accuracy: string;
  aboutModel: string;
  search: string;
  more: string;
  moreClose: string;
  home: string;
  command: CommandSearchLabels;
};

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    target.isContentEditable
  );
}

export function AppShell({
  locale,
  leagues,
  labels,
}: {
  locale: LocaleCode;
  leagues: Record<LeagueCode, string>;
  labels: AppShellLabels;
}) {
  const clubs = useClubs();
  const pathname = usePathname() || "/";
  const moreMenuId = useId();
  const [searchOpen, setSearchOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);

  const closeSearch = useCallback(() => setSearchOpen(false), []);
  const openSearch = useCallback(() => {
    setMoreOpen(false);
    setSearchOpen(true);
  }, []);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setMoreOpen(false);
        setSearchOpen((prev) => !prev);
        return;
      }
      if (
        event.key === "/" &&
        !event.metaKey &&
        !event.ctrlKey &&
        !event.altKey &&
        !isEditableTarget(event.target)
      ) {
        event.preventDefault();
        setMoreOpen(false);
        setSearchOpen(true);
        return;
      }
      if (event.key === "Escape" && moreOpen) {
        setMoreOpen(false);
      }
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [moreOpen]);

  const isPredictions = pathname.startsWith("/predictions");
  const isLeagues = pathname.startsWith("/leagues");
  const isAccuracy = pathname.startsWith("/accuracy");
  const isModel = pathname.startsWith("/about-the-model");

  return (
    <>
      <header className="site-header">
        <div className="site-width flex items-center justify-between gap-1.5 px-3 py-2.5 sm:gap-2.5 sm:px-5 sm:py-3 lg:px-10">
          <div className="flex min-w-0 items-center gap-1.5 lg:gap-5">
            <Link href="/" className="brand" aria-label="Touchline">
              Touchline<span aria-hidden="true">.</span>
            </Link>

            <nav
              aria-label={labels.primaryNav}
              className="hidden items-center gap-1 md:flex lg:gap-1.5"
            >
              <Link
                href="/predictions"
                aria-current={isPredictions ? "page" : undefined}
                className="nav-link nav-link-primary"
              >
                <CalendarRange size={15} aria-hidden="true" />
                <span>{labels.predictions}</span>
              </Link>
              <Link
                href="/leagues/PL"
                aria-current={isLeagues ? "page" : undefined}
                className="nav-link"
              >
                {labels.leagues}
              </Link>
              <Link
                href="/accuracy"
                aria-current={isAccuracy ? "page" : undefined}
                className="nav-link"
              >
                {labels.accuracy}
              </Link>
              <Link
                href="/about-the-model"
                aria-current={isModel ? "page" : undefined}
                className="nav-link"
              >
                {labels.aboutModel}
              </Link>
            </nav>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <button
              type="button"
              onClick={openSearch}
              className="search-trigger"
            >
              <Search size={15} aria-hidden="true" />
              <span className="sr-only xl:not-sr-only">{labels.search}</span>
              <kbd
                aria-hidden="true"
                className="search-kbd hidden xl:inline-flex"
              >
                /
              </kbd>
            </button>

            <nav
              aria-label={labels.language}
              className="language-dock flex items-center gap-0.5"
            >
              {routing.locales.map((language) => (
                <Link
                  key={language}
                  href={pathname}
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

            <ThemeToggle label={labels.theme} />
          </div>
        </div>
      </header>

      <nav
        aria-label={labels.mobileNav}
        className="mobile-bottom-nav md:hidden"
      >
        <div className="mx-auto flex max-w-md items-stretch justify-around">
          <Link
            href="/predictions"
            aria-current={isPredictions ? "page" : undefined}
            onClick={() => setMoreOpen(false)}
            className="mobile-tab"
          >
            <CalendarRange size={19} aria-hidden="true" />
            <span className="truncate">{labels.predictions}</span>
          </Link>
          <Link
            href="/leagues/PL"
            aria-current={isLeagues ? "page" : undefined}
            onClick={() => setMoreOpen(false)}
            className="mobile-tab"
          >
            <Trophy size={19} aria-hidden="true" />
            <span className="truncate">{labels.leagues}</span>
          </Link>
          <button type="button" onClick={openSearch} className="mobile-tab">
            <Search size={19} aria-hidden="true" />
            <span className="truncate">{labels.search}</span>
          </button>
          <button
            type="button"
            aria-expanded={moreOpen}
            aria-controls={moreMenuId}
            onClick={() => setMoreOpen((open) => !open)}
            className="mobile-tab"
          >
            {moreOpen ? (
              <X size={19} aria-hidden="true" />
            ) : (
              <MoreHorizontal size={19} aria-hidden="true" />
            )}
            <span className="truncate">
              {moreOpen ? labels.moreClose : labels.more}
            </span>
          </button>
        </div>
      </nav>

      {moreOpen && (
        <div
          id={moreMenuId}
          className="mobile-more-sheet md:hidden"
          role="region"
          aria-label={labels.more}
        >
          <div className="grid gap-1.5">
            <Link
              href="/"
              onClick={() => setMoreOpen(false)}
              className="flex min-h-11 items-center gap-3 rounded-xl px-3 py-2 text-sm font-semibold text-foreground hover:bg-muted"
            >
              <Home size={16} aria-hidden="true" className="text-primary" />
              <span>{labels.home}</span>
            </Link>
            <Link
              href="/accuracy"
              onClick={() => setMoreOpen(false)}
              className="flex min-h-11 items-center gap-3 rounded-xl px-3 py-2 text-sm font-semibold text-foreground hover:bg-muted"
            >
              <BarChart2
                size={16}
                aria-hidden="true"
                className="text-primary"
              />
              <span>{labels.accuracy}</span>
            </Link>
            <Link
              href="/about-the-model"
              onClick={() => setMoreOpen(false)}
              className="flex min-h-11 items-center gap-3 rounded-xl px-3 py-2 text-sm font-semibold text-foreground hover:bg-muted"
            >
              <Info size={16} aria-hidden="true" className="text-primary" />
              <span>{labels.aboutModel}</span>
            </Link>
          </div>
        </div>
      )}

      {searchOpen && (
        <CommandSearch
          open={searchOpen}
          onClose={closeSearch}
          clubs={clubs}
          leagues={leagues}
          labels={labels.command}
        />
      )}
    </>
  );
}
