"use client";

import { createContext, useContext, type ReactNode } from "react";
import type { ExportData } from "@/lib/data/types";

type Clubs = ExportData["clubs-index"]["clubs"];

const ClubsContext = createContext<Clubs>([]);

export function ClubsProvider({
  clubs,
  children,
}: {
  clubs: Clubs;
  children: ReactNode;
}) {
  return (
    <ClubsContext.Provider value={clubs}>{children}</ClubsContext.Provider>
  );
}

export function useClubs(): Clubs {
  return useContext(ClubsContext);
}
