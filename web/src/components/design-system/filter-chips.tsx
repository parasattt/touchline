"use client";

import { m } from "framer-motion";
import type { CSSProperties } from "react";
import { LeagueLogo } from "@/components/league-logo";
import type { LeagueCode } from "@/lib/data/types";
import { leagueStyleVars } from "@/lib/league-theme";
import { cn } from "@/lib/utils";
import { motionTokens } from "./motion";

export type FilterChipOption<T extends string = string> = {
  value: T;
  label: string;
  count?: number;
  league?: LeagueCode;
};

export function FilterChips<T extends string>({
  options,
  selected,
  onSelect,
  ariaLabel,
  className,
}: {
  options: FilterChipOption<T>[];
  selected: T;
  onSelect: (value: T) => void;
  ariaLabel: string;
  className?: string;
}) {
  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className={cn("filter-chips", className)}
    >
      {options.map((option) => {
        const active = option.value === selected;
        const style = option.league
          ? (leagueStyleVars(option.league) as CSSProperties)
          : undefined;
        return (
          <m.button
            key={option.value}
            type="button"
            aria-pressed={active}
            onClick={() => onSelect(option.value)}
            style={style}
            whileHover={{ y: -2 }}
            whileTap={{ y: 2, scale: 0.96 }}
            transition={motionTokens.springButton}
            className={cn("filter-chip", option.league && "league-themed")}
          >
            {option.league && (
              <LeagueLogo
                code={option.league}
                className="size-5 rounded-full p-0.5"
              />
            )}
            <span>{option.label}</span>
            {option.count !== undefined && (
              <span className="filter-chip-count">{option.count}</span>
            )}
          </m.button>
        );
      })}
    </div>
  );
}
