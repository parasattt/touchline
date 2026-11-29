"use client";

import { Search } from "lucide-react";
import { useEffect, useId, useMemo, useState, type KeyboardEvent } from "react";
import { ClubBadge } from "@/components/club-badge";
import { useClubs } from "@/components/clubs-context";
import { useRouter } from "@/i18n/navigation";
import { createClubSearch } from "@/lib/club-search";
import type { ExportData, LeagueCode } from "@/lib/data/types";

type Clubs = ExportData["clubs-index"]["clubs"];

export function ClubSearch({
  clubs,
  leagues,
  label,
  placeholder,
  resultStatus,
  empty,
}: {
  clubs?: Clubs;
  leagues: Record<LeagueCode, string>;
  label: string;
  placeholder: string;
  resultStatus: string;
  empty: string;
}) {
  const contextClubs = useClubs();
  const resolvedClubs = clubs ?? contextClubs;
  const id = useId();
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState(false);
  const [active, setActive] = useState(-1);
  const search = useMemo(
    () => createClubSearch(resolvedClubs),
    [resolvedClubs],
  );
  const matches = search(query);
  const open = expanded && query.trim().length > 0;
  const activeClub = open ? matches[active] : undefined;
  const activeId = activeClub ? `${id}-${activeClub.slug}` : undefined;

  useEffect(() => {
    if (activeId)
      document.getElementById(activeId)?.scrollIntoView({ block: "nearest" });
  }, [activeId]);

  function choose(slug: string) {
    setExpanded(false);
    setActive(-1);
    router.push(`/clubs/${slug}`);
  }

  function handleKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      setExpanded(false);
      setActive(-1);
    }
    if (event.key === "Enter" && activeClub) {
      event.preventDefault();
      choose(activeClub.slug);
    }
    if (
      (event.key === "ArrowDown" || event.key === "ArrowUp") &&
      matches.length
    ) {
      event.preventDefault();
      setExpanded(true);
      setActive((index) =>
        event.key === "ArrowDown"
          ? (index + 1) % matches.length
          : (index <= 0 ? matches.length : index) - 1,
      );
    }
  }

  return (
    <div className="club-search">
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <div className="club-search-field">
        <Search aria-hidden="true" size={20} />
        <input
          id={id}
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={open && matches.length > 0}
          aria-controls={open && matches.length > 0 ? `${id}-list` : undefined}
          aria-activedescendant={activeId}
          autoComplete="off"
          spellCheck={false}
          placeholder={placeholder}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setExpanded(true);
            setActive(-1);
          }}
          onFocus={() => setExpanded(true)}
          onBlur={() => {
            setExpanded(false);
            setActive(-1);
          }}
          onKeyDown={handleKey}
        />
      </div>
      <div
        role="status"
        className={open && !matches.length ? "club-search-empty" : "sr-only"}
      >
        {open && (matches.length ? resultStatus : empty)}
      </div>
      {open && matches.length > 0 && (
        <ul
          id={`${id}-list`}
          role="listbox"
          aria-label={label}
          className="club-search-results"
        >
          {matches.map((club, index) => (
            <li key={club.slug} role="presentation">
              <button
                id={`${id}-${club.slug}`}
                type="button"
                role="option"
                aria-selected={index === active}
                tabIndex={-1}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => choose(club.slug)}
              >
                <ClubBadge club={club} decorative />
                <span>
                  {club.name}
                  <small>{leagues[club.league]}</small>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
