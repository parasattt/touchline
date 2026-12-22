import type { LeagueCode } from "./data/types";

const LEAGUE_LOGO_PATHS: Record<LeagueCode, string> = {
  PL: "/leagues/pl.webp",
  PD: "/leagues/pd.webp",
  BL1: "/leagues/bl1.webp",
  SA: "/leagues/sa.webp",
  FL1: "/leagues/fl1.webp",
  CL: "/leagues/cl.webp",
  EL: "/leagues/el.webp",
  ECL: "/leagues/ecl.webp",
};

export function getLeagueLogoPath(code: LeagueCode): string {
  return LEAGUE_LOGO_PATHS[code];
}
