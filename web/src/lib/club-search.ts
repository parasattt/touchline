import type { ExportData } from "./data/types";

type IndexedClub = ExportData["clubs-index"]["clubs"][number];

function normalize(value: string) {
  return value
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
}

export function createClubSearch(clubs: IndexedClub[]) {
  const index = clubs.map((club) => ({
    club,
    names: [club.name, club.short_name, ...club.aliases].map(normalize),
  }));

  return (value: string) => {
    const query = normalize(value);
    if (!query) return [];
    const terms = query.split(" ");

    return index
      .flatMap(({ club, names }) => {
        if (names.includes(query)) return [{ club, rank: 0 }];
        if (names.some((name) => name.startsWith(query)))
          return [{ club, rank: 1 }];
        const wordMatch = names.some((name) => {
          const words = name.split(" ");
          return terms.every((term) =>
            words.some((word) => word.startsWith(term)),
          );
        });
        return wordMatch ? [{ club, rank: 2 }] : [];
      })
      .sort((a, b) => a.rank - b.rank || a.club.name.localeCompare(b.club.name))
      .slice(0, 8)
      .map(({ club }) => club);
  };
}
