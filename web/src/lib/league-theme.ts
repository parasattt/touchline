import type { LeagueCode } from "./data/types";

export type LeagueTheme = {
  code: LeagueCode;
  shortLabel: string;
  /** WCAG AA >= 4.5:1 foreground accent on dark card (#101829) */
  accentDark: string;
  /** WCAG AA >= 4.5:1 foreground accent on light card (#ffffff) */
  accentLight: string;
  /** Gradient stop colors for atmospheric strips, chips, and tiles */
  gradientFrom: string;
  gradientTo: string;
  /** Soft ambient glow tint for dark / light modes */
  glowDark: string;
  glowLight: string;
};

export const leagueThemes: Record<LeagueCode, LeagueTheme> = {
  PL: {
    code: "PL",
    shortLabel: "PL",
    accentDark: "#c4b5fd",
    accentLight: "#6d28d9",
    gradientFrom: "#8b5cf6",
    gradientTo: "#e879f9",
    glowDark: "rgba(139, 92, 246, 0.22)",
    glowLight: "rgba(109, 40, 217, 0.12)",
  },
  PD: {
    code: "PD",
    shortLabel: "PD",
    accentDark: "#fda4af",
    accentLight: "#be123c",
    gradientFrom: "#f43f5e",
    gradientTo: "#fbbf24",
    glowDark: "rgba(244, 63, 94, 0.22)",
    glowLight: "rgba(190, 18, 60, 0.11)",
  },
  BL1: {
    code: "BL1",
    shortLabel: "BL1",
    accentDark: "#fca5a5",
    accentLight: "#b91c1c",
    gradientFrom: "#ef4444",
    gradientTo: "#fb923c",
    glowDark: "rgba(239, 68, 68, 0.22)",
    glowLight: "rgba(185, 28, 28, 0.11)",
  },
  SA: {
    code: "SA",
    shortLabel: "SA",
    accentDark: "#7dd3fc",
    accentLight: "#0369a1",
    gradientFrom: "#0ea5e9",
    gradientTo: "#6366f1",
    glowDark: "rgba(14, 165, 233, 0.22)",
    glowLight: "rgba(3, 105, 161, 0.12)",
  },
  FL1: {
    code: "FL1",
    shortLabel: "FL1",
    accentDark: "#5eead4",
    accentLight: "#047857",
    gradientFrom: "#10b981",
    gradientTo: "#34f5c5",
    glowDark: "rgba(16, 185, 129, 0.22)",
    glowLight: "rgba(4, 120, 87, 0.12)",
  },
};

export function leagueStyleVars(code: LeagueCode): Record<string, string> {
  const theme = leagueThemes[code];
  return {
    "--league-accent-dark": theme.accentDark,
    "--league-accent-light": theme.accentLight,
    "--league-from": theme.gradientFrom,
    "--league-to": theme.gradientTo,
    "--league-glow-dark": theme.glowDark,
    "--league-glow-light": theme.glowLight,
  };
}
