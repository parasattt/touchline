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
    accentDark: "#d8b4fe",
    accentLight: "#6d28d9",
    gradientFrom: "#9333ea",
    gradientTo: "#f472b6",
    glowDark: "rgba(168, 85, 247, 0.34)",
    glowLight: "rgba(109, 40, 217, 0.16)",
  },
  PD: {
    code: "PD",
    shortLabel: "PD",
    accentDark: "#fda4af",
    accentLight: "#be123c",
    gradientFrom: "#ff385c",
    gradientTo: "#fbbf24",
    glowDark: "rgba(255, 56, 92, 0.34)",
    glowLight: "rgba(190, 18, 60, 0.15)",
  },
  BL1: {
    code: "BL1",
    shortLabel: "BL1",
    accentDark: "#fca5a5",
    accentLight: "#b91c1c",
    gradientFrom: "#ef4444",
    gradientTo: "#fb923c",
    glowDark: "rgba(239, 68, 68, 0.34)",
    glowLight: "rgba(185, 28, 28, 0.15)",
  },
  SA: {
    code: "SA",
    shortLabel: "SA",
    accentDark: "#7dd3fc",
    accentLight: "#0369a1",
    gradientFrom: "#0ea5e9",
    gradientTo: "#6366f1",
    glowDark: "rgba(14, 165, 233, 0.34)",
    glowLight: "rgba(3, 105, 161, 0.16)",
  },
  FL1: {
    code: "FL1",
    shortLabel: "FL1",
    accentDark: "#5eead4",
    accentLight: "#047857",
    gradientFrom: "#059669",
    gradientTo: "#22f5c3",
    glowDark: "rgba(16, 185, 129, 0.34)",
    glowLight: "rgba(4, 120, 87, 0.16)",
  },
  CL: {
    code: "CL",
    shortLabel: "UCL",
    accentDark: "#93c5fd",
    accentLight: "#1d4ed8",
    gradientFrom: "#2563eb",
    gradientTo: "#38e8ff",
    glowDark: "rgba(56, 189, 248, 0.38)",
    glowLight: "rgba(29, 78, 216, 0.17)",
  },
  EL: {
    code: "EL",
    shortLabel: "UEL",
    accentDark: "#fdba74",
    accentLight: "#c2410c",
    gradientFrom: "#f97316",
    gradientTo: "#facc15",
    glowDark: "rgba(249, 115, 22, 0.38)",
    glowLight: "rgba(194, 65, 12, 0.16)",
  },
  ECL: {
    code: "ECL",
    shortLabel: "UECL",
    accentDark: "#86efac",
    accentLight: "#15803d",
    gradientFrom: "#16a34a",
    gradientTo: "#a3e635",
    glowDark: "rgba(34, 197, 94, 0.36)",
    glowLight: "rgba(21, 128, 61, 0.16)",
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
