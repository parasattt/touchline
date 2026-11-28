import type { ExportKind, LeagueCode } from "./types.ts";

export type RootKind = "meta" | "clubs-index" | "accuracy";

const slug = "[a-z0-9]+(?:-[a-z0-9]+)*";
const id = "[A-Za-z0-9][A-Za-z0-9_-]{0,127}";
const league = "PL|PD|BL1|SA|FL1";
const season = "[0-9]{4}-[0-9]{4}";
const week = "[1-9][0-9]*";
const end = "(?![\\s\\S])";
const clubSlug = new RegExp(`^${slug}${end}`);
const matchId = new RegExp(`^${id}${end}`);

const patterns = {
  club: new RegExp(`^club/(${slug})\\.json${end}`),
  match: new RegExp(`^match/(${id})\\.json${end}`),
  matchweek: new RegExp(
    `^league/(${league})/(${season})/matchweek-(${week})\\.json${end}`,
  ),
};

export const rootFiles = {
  "meta.json": "meta",
  "clubs-index.json": "clubs-index",
  "accuracy.json": "accuracy",
} satisfies Record<string, RootKind>;

export function rootPath(kind: RootKind) {
  return `${kind}.json`;
}

export function exportKind(path: string): ExportKind {
  if (Object.hasOwn(rootFiles, path))
    return rootFiles[path as keyof typeof rootFiles];
  if (patterns.club.test(path)) return "club";
  if (patterns.match.test(path)) return "match";
  if (patterns.matchweek.test(path)) return "matchweek";
  throw new Error(`Unexpected export path: ${path}`);
}

export function clubPath(slug: string) {
  return `club/${slug}.json`;
}

export function isClubSlug(value: string) {
  return clubSlug.test(value);
}

export function matchPath(id: string) {
  return `match/${id}.json`;
}

export function isMatchId(value: string) {
  return matchId.test(value);
}

export function matchweekPath(
  league: LeagueCode,
  season: string,
  week: number,
) {
  if (!Number.isSafeInteger(week) || week < 1)
    throw new Error(`Invalid matchweek: ${week}`);
  return `league/${league}/${season}/matchweek-${week}.json`;
}
