"use client";

import { ArrowRight, CalendarRange, Search, Trophy, X } from "lucide-react";
import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import { ClubBadge } from "@/components/club-badge";
import { Link, useRouter } from "@/i18n/navigation";
import { createClubSearch } from "@/lib/club-search";
import {
  leagueCodes,
  type ExportData,
  type LeagueCode,
} from "@/lib/data/types";

type Clubs = ExportData["clubs-index"]["clubs"];

export type CommandSearchLabels = {
  title: string;
  placeholder: string;
  empty: string;
  close: string;
  quickLinks: string;
  predictionsLink: string;
  clubsHeading: string;
  hint: string;
};

export function CommandSearch({
  open,
  onClose,
  clubs,
  leagues,
  labels,
}: {
  open: boolean;
  onClose: () => void;
  clubs: Clubs;
  leagues: Record<LeagueCode, string>;
  labels: CommandSearchLabels;
}) {
  const titleId = useId();
  const listId = useId();
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);

  const search = useMemo(() => createClubSearch(clubs), [clubs]);
  const trimmed = query.trim();
  const matches = useMemo(
    () => (trimmed ? search(trimmed) : []),
    [search, trimmed],
  );
  const safeActive = matches.length ? Math.min(active, matches.length - 1) : -1;

  useEffect(() => {
    if (!open) return;
    const frame = window.requestAnimationFrame(() => {
      inputRef.current?.focus();
    });
    return () => window.cancelAnimationFrame(frame);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function onKeyDown(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose, open]);

  if (!open) return null;

  function chooseClub(slug: string) {
    setQuery("");
    setActive(0);
    onClose();
    router.push(`/clubs/${slug}`);
  }

  function handleInputKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" && matches.length) {
      event.preventDefault();
      setActive((index) => (index + 1) % matches.length);
    } else if (event.key === "ArrowUp" && matches.length) {
      event.preventDefault();
      setActive((index) => (index <= 0 ? matches.length : index) - 1);
    } else if (
      event.key === "Enter" &&
      safeActive >= 0 &&
      matches[safeActive]
    ) {
      event.preventDefault();
      chooseClub(matches[safeActive].slug);
    }
  }

  const activeClub = safeActive >= 0 ? matches[safeActive] : undefined;
  const activeOptionId = activeClub
    ? `${listId}-${activeClub.slug}`
    : undefined;

  return (
    <div
      className="command-overlay"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          setQuery("");
          onClose();
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="command-dialog"
      >
        <div className="flex items-center gap-3 border-b border-border px-4 py-3 focus-within:border-primary">
          <Search
            size={18}
            aria-hidden="true"
            className="shrink-0 text-primary"
          />
          <label htmlFor={`${listId}-input`} id={titleId} className="sr-only">
            {labels.title}
          </label>
          <input
            ref={inputRef}
            id={`${listId}-input`}
            type="search"
            role="combobox"
            aria-autocomplete="list"
            aria-expanded={matches.length > 0}
            aria-controls={matches.length > 0 ? listId : undefined}
            aria-activedescendant={activeOptionId}
            autoComplete="off"
            spellCheck={false}
            placeholder={labels.placeholder}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActive(0);
            }}
            onKeyDown={handleInputKeyDown}
            className="min-h-10 min-w-0 flex-1 bg-transparent text-base text-foreground placeholder:text-muted-foreground focus:outline-none focus-visible:outline-none"
          />
          <button
            type="button"
            onClick={() => {
              setQuery("");
              onClose();
            }}
            aria-label={labels.close}
            className="inline-flex size-9 shrink-0 items-center justify-center rounded-lg border border-border bg-muted/60 text-muted-foreground hover:text-foreground"
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        <div className="max-h-[60vh] overflow-y-auto p-3">
          {trimmed ? (
            matches.length > 0 ? (
              <div>
                <p className="px-2 pb-1.5 text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                  {labels.clubsHeading}
                </p>
                <ul
                  id={listId}
                  role="listbox"
                  aria-label={labels.clubsHeading}
                  className="space-y-1"
                >
                  {matches.map((club, index) => (
                    <li key={club.slug} role="presentation">
                      <button
                        id={`${listId}-${club.slug}`}
                        type="button"
                        role="option"
                        aria-selected={index === safeActive}
                        onClick={() => chooseClub(club.slug)}
                        className={`flex min-h-12 w-full items-center gap-3 rounded-xl px-2.5 py-2 text-start transition-colors ${
                          index === safeActive
                            ? "bg-muted text-foreground"
                            : "hover:bg-muted/70"
                        }`}
                      >
                        <ClubBadge club={club} decorative className="size-9" />
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-sm font-semibold">
                            {club.name}
                          </span>
                          <span className="block text-xs text-muted-foreground">
                            {leagues[club.league]}
                          </span>
                        </span>
                        <ArrowRight
                          size={15}
                          aria-hidden="true"
                          className="shrink-0 text-muted-foreground"
                        />
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <p
                role="status"
                className="px-3 py-6 text-center text-sm text-muted-foreground"
              >
                {labels.empty}
              </p>
            )
          ) : (
            <div className="space-y-3">
              <p className="px-2 text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                {labels.quickLinks}
              </p>
              <div className="space-y-1">
                <Link
                  href="/predictions"
                  onClick={onClose}
                  className="flex min-h-11 items-center gap-3 rounded-xl border border-primary/30 bg-primary/10 px-3 py-2 text-sm font-semibold text-primary hover:bg-primary/18"
                >
                  <CalendarRange size={16} aria-hidden="true" />
                  <span className="flex-1">{labels.predictionsLink}</span>
                  <ArrowRight size={15} aria-hidden="true" />
                </Link>
              </div>
              <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3">
                {leagueCodes.map((code) => (
                  <Link
                    key={code}
                    href={`/leagues/${code}`}
                    onClick={onClose}
                    className="flex min-h-11 items-center gap-2 rounded-xl border border-border bg-surface/70 px-3 py-2 text-xs font-semibold text-foreground hover:border-primary"
                  >
                    <Trophy
                      size={14}
                      aria-hidden="true"
                      className="shrink-0 text-primary"
                    />
                    <span className="truncate">{leagues[code]}</span>
                  </Link>
                ))}
              </div>
            </div>
          )}
        </div>

        <div className="border-t border-border bg-surface/70 px-4 py-2 text-[11px] text-muted-foreground">
          {labels.hint}
        </div>
      </div>
    </div>
  );
}
