# Touchline Design System — "Match Night" & "Daylight"

This document specifies the visual tokens, typography, color contrast guarantees, motion rules, honest-framing visual invariants, and reusable component primitives introduced in `[D1]` (`#74`) for `/web`.

## 1. Visual Direction

- **Match Night (Dark — default):** Deep ink/midnight base (`#070b14`), translucent midnight glass cards (`rgba(16, 24, 41, 0.78)` with subtle glowing borders), one electric stadium mint accent (`#34f5c5`), paired with soft cyan (`#38bdf8`) and ultraviolet (`#a78bfa`) floodlight radial glows and a subtle inline SVG `feTurbulence` grain overlay.
- **Daylight (Light):** Warm paper white (`#faf8f4`), crisp white glass cards (`rgba(255, 255, 255, 0.86)`), deep pitch emerald primary (`#0a6c58`), and delicate pastel cyan/lavender ambient washes.
- **Imagery policy:** Zero real photos or trademarked logos of players, clubs, or leagues. All visual atmosphere is generative CSS/SVG (pitch line-art, radial floodlight beams, subtle grain tile) plus WCAG-adjusted monogram club badges (`ClubBadge`). All icons come from `lucide-react`; emoji are never used as UI icons.

## 2. Color Tokens & Contrast Guarantees

All foreground/background pairings target **WCAG AA (>= 4.5:1 for normal text, >= 3:1 for large display & UI controls)**.

| Token | Match Night (Dark) | Daylight (Light) | Role & Verified Contrast |
| --- | --- | --- | --- |
| `--background` | `#070b14` | `#faf8f4` | Page base canvas |
| `--surface` | `#0c1322` | `#f2eee6` | Elevated inset controls / footer tint |
| `--card` | `#101829` | `#ffffff` | Solid card fallback & WCAG club badge surface (`clubSurfaces`) |
| `--card-glass` | `rgba(16, 24, 41, 0.78)` | `rgba(255, 255, 255, 0.86)` | Translucent glass card fill |
| `--foreground` | `#f1f5f9` | `#101828` | Primary text (16.3:1 dark / 17.9:1 light on card) |
| `--muted` | `#182338` | `#ece8df` | Subtle fills, tabs, tracks |
| `--muted-foreground` | `#9cb0c9` | `#475467` | Secondary copy (7.6:1 dark / 7.5:1 light on card) |
| `--border` | `#24324d` | `#d8d2c6` | Crisp hairlines & panel outlines |
| `--primary` | `#34f5c5` | `#0a6c58` | Primary interactive accent & scores (12.8:1 dark / 6.4:1 light on card) |
| `--primary-foreground` | `#041a15` | `#f7fffd` | Text on primary pills/CTAs (13.5:1 dark / 6.4:1 light) |
| `--accent-cyan` | `#38bdf8` | `#075985` | Medium-confidence pill & floodlight highlight |
| `--accent-violet` | `#a78bfa` | `#6d28d9` | Away probability bar, template badge & floodlight glow |
| `--accent-amber` | `#fbbf24` | `#8a3f00` | Low-confidence / postponed notice accent |

### Club Accents
`clubAccent(primaryColor, surface)` in [`web/src/lib/club-brand.ts`](../web/src/lib/club-brand.ts) dynamically tints or shades every club's `primary_color` against `clubSurfaces.dark` (`#101829`) and `clubSurfaces.light` (`#ffffff`) until WCAG AA (`>= 4.5:1`) contrast is guaranteed. Verified by [`web/tests/unit/club-brand.test.ts`](../web/tests/unit/club-brand.test.ts).

### Per-League Gradient Palettes
Defined in [`web/src/lib/league-theme.ts`](../web/src/lib/league-theme.ts) and verified for >= 4.5:1 accent contrast in [`web/tests/unit/league-theme.test.ts`](../web/tests/unit/league-theme.test.ts):

| League | Accent (Dark) | Accent (Light) | Gradient Stops |
| --- | --- | --- | --- |
| Premier League (`PL`) | `#c4b5fd` | `#6d28d9` | `#8b5cf6` → `#e879f9` |
| La Liga (`PD`) | `#fda4af` | `#be123c` | `#f43f5e` → `#fbbf24` |
| Bundesliga (`BL1`) | `#fca5a5` | `#b91c1c` | `#ef4444` → `#fb923c` |
| Serie A (`SA`) | `#7dd3fc` | `#0369a1` | `#0ea5e9` → `#6366f1` |
| Ligue 1 (`FL1`) | `#5eead4` | `#047857` | `#10b981` → `#34f5c5` |

## 3. Typography & Kazakh Cyrillic Verification

Loaded locally via `next/font/local` in [`web/src/app/[locale]/fonts.ts`](../web/src/app/[locale]/fonts.ts) using self-hosted `@fontsource-variable` WOFF2 packages (zero external font network requests):

- **Display (`--font-display`):** `Exo 2` variable (`100–900`, `latin`, `latin-ext`, `cyrillic`, `cyrillic-ext`) — energetic geometric athletic display face for scores, hero titles, section headings, and brand wordmark.
- **UI Sans (`--font-sans`):** `Inter` variable (`100–900`, `latin`, `cyrillic`, `cyrillic-ext`) — legible body, tables, controls, and metadata.
- **Tabular numerals:** `font-variant-numeric: tabular-nums` is enforced globally on `body` so scores, percentages, kickoff times, and standings align cleanly with zero jitter.
- **Kazakh Cyrillic verification string:**
  ```
  Ә Ғ Қ Ң Ө Ұ Ү Һ І ә ғ қ ң ө ұ ү һ і
  ```
  Both `Exo 2` and `Inter` were verified in headless Chromium via negative-controlled canvas glyph rendering (`0/18` missing glyphs — full native coverage for all 18 Kazakh extended Cyrillic upper/lowercase letters).

## 4. Motion Rules & Performance Budget

Implemented in [`web/src/components/design-system/motion.tsx`](../web/src/components/design-system/motion.tsx) using `framer-motion` (`<MotionConfig reducedMotion="user">`):

1. **Compositor-only properties:** Animate **only** `transform` and `opacity`. Never animate `width`, `height`, `top`, `left`, `margin`, or `filter`.
2. **Durations:** Strictly between `150 ms` and `600 ms` (`fast: 180ms`, `base: 320ms`, `slow: 500ms`, spring card hover `{ stiffness: 340, damping: 28, mass: 0.85 }`).
3. **Zero LCP / CLS penalty:** Above-the-fold headings and initial match cards render immediately visible (`immediate={true}` / SSR real score text) so Largest Contentful Paint is never delayed and Cumulative Layout Shift stays `0`.
4. **Cheap CSS-only ambience:** [`AmbientBackdrop`](../web/src/components/design-system/ambient-backdrop.tsx) uses radial gradients + inline SVG grain tile (no expensive `filter: blur()` on full-viewport layers) and pauses its gentle drift animation whenever the tab is hidden or the user scrolls past the top viewport (`data-paused="true"`).
5. **Reduced motion (`prefers-reduced-motion: reduce`):** `<MotionConfig reducedMotion="user">`, `useReducedMotion()`, and the global CSS media query enforce instant states, zero loops, and `transition-property: none`.
6. **Honest motion:** Motion communicates hierarchy and polish only — never certainty, hype, or betting excitement.

## 5. Honest-Framing & Accessibility Visual Rules

- **Never color alone:**
  - `ConfidencePill` pairs deterministic confidence tiers (`high` / `medium` / `low`) with distinct icons (`SignalHigh`, `SignalMedium`, `SignalLow`) AND explicit localized tier labels + percentage.
  - `ProbabilityBar` distinguishes Home / Draw / Away via distinct fills, a diagonal hatch pattern on the Draw segment, and explicit labeled percentages beneath the bar.
  - League filter chips and cards include text labels alongside league gradient accents.
- **Required copy preserved verbatim:**
  - Global footer disclaimer: *"AI-generated predictions for entertainment and analysis. Not betting advice."* (localized in `kk`/`ru`).
  - Match cards show *"Most likely score · N% chance"* when exact-score probability is exported (or *"Most likely score"* without inventing a figure), deterministic confidence tier, template badge when `why_source[locale] === "template"`, and *"Prediction not available yet"* when unpredicted.
  - Zero betting odds, bet-slip ticks, or lock/sure/tip wording.

## 6. Component Inventory

| Component | Path | Responsibility |
| --- | --- | --- |
| `AmbientBackdrop` | `web/src/components/design-system/ambient-backdrop.tsx` | CSS-only floodlights + grain overlay, auto-paused offscreen/hidden |
| `MotionProvider`, `FadeIn`, `StaggerList`, `StaggerItem`, `MotionCardFrame`, `AnimatedScore`, `AnimatedBarSegment` | `web/src/components/design-system/motion.tsx` | Reduced-motion-safe `transform`/`opacity` motion primitives |
| `Card` | `web/src/components/design-system/card.tsx` | Glass panel with glowing hover state & optional league top gradient strip |
| `Pill`, `ConfidencePill` | `web/src/components/design-system/pill.tsx` | Accessible status/league/confidence/template badges with icons |
| `ProbabilityBar` | `web/src/components/design-system/probability-bar.tsx` | Compact W/D/L segmented bar (hatched Draw + percentage legend) |
| `FilterChips` | `web/src/components/design-system/filter-chips.tsx` | Accessible toggle chip bar (`aria-pressed`) with per-league palettes & counts |
| `LocalTimeLabel` | `web/src/components/design-system/local-time-label.tsx` | Non-nested local timezone kickoff formatter (hydration-safe via `useSyncExternalStore`) |
| `MatchCard` | `web/src/components/design-system/match-card.tsx` | Full-card `<Link>` displaying league, local kickoff, badges, predicted score, W/D/L bar, confidence pill, template pill, and unavailable state |
| `AppShell`, `CommandSearch` | `web/src/components/app-shell/` | Sticky glass header, global command palette (`/` & `Cmd/Ctrl+K`), mobile bottom tab bar + More sheet |
| `ReportHeader` | `web/src/components/design-system/report-header.tsx` | Server-rendered heading, report introduction, and snapshot or test window for Accuracy and About the Model |
| `PredictionsHub` | `web/src/app/[locale]/predictions/predictions-hub.tsx` | Client-side league chips, club filter, time/confidence sort, and local-timezone date grouping ("Today", "Tomorrow", weekday + date) |

## 7. Page Compositions (D2)

- **Home (`/[locale]`):** Animated Match Night hero (generative SVG pitch markings + CSS floodlight glow, instant LCP text, prominent `ClubSearch`, and `Browse predictions` CTA with live upcoming match count), **"Next up"** horizontal scroll-snap rail of `MatchCard` forecasts from the shared loader, per-league gradient tiles with upcoming counts, an honest **Trust section** populated directly from `model-card.json` (dynamic `"about 1 in N"` plain-language ratios for outcomes and exact scores + tested match count, linking to `/about-the-model`; graceful unavailable state when absent), and a 3-step **"How Touchline works"** explainer.
- **Club (`/[locale]/clubs/[slug]`):** Club-color WCAG-AA gradient header (`--club-accent-dark` / `--club-accent-light` via `clubAccent`), standing summary (rank, points, W–D–L, goal difference), accessible **Form dots** (distinct fill/hatch/outline + localized letter + `sr-only` word), **"Next matches"** rendered as `MatchCard` links straight to match detail pages, and styled results rows with W/D/L dots.
- **League (`/[locale]/leagues/[code]`):** Per-league gradient switcher pills and hero header, glass Season + Matchweek selector with quick Prev/Next matchweek buttons, styled calendar rows linking to club and match pages (with model score preview badge on scheduled current-season fixtures), and polished results-based standings table with club badges.

## 8. Match Detail Page (D3)

- **Breadcrumb & Matchweek Navigation (`/[locale]/matches/[id]`):** Breadcrumb trail (`Predictions` → `{League}` → `Matchweek N`) linking directly back to the Predictions hub and league archive, paired with chronological Previous / Next matchweek fixture links (`buildMatchweekContext` in [`web/src/lib/matchweek-context.ts`](../web/src/lib/matchweek-context.ts)).
- **Sticky Mini-Scoreboard (`StickyScoreboard`):** `IntersectionObserver`-driven glass bar pinned below the sticky header once the hero scrolls out of view (`transform`/`opacity` only, instant under `prefers-reduced-motion`), displaying club monograms, short names, predicted/final score, and prev/next arrows.
- **Dual-Club Hero Scoreboard:** Combines the league gradient top strip with WCAG-AA home and away club-accent radial glows (`--home-accent-*`, `--away-accent-*`), `AnimatedScore` count-up on scheduled predicted scores (static final score on finished matches), `"Most likely score · N% chance"` caption, local kickoff time, venue, and Kazakh-safe UTC freshness timestamps.
- **Honest Reliability & Outcome Probabilities:** Prominent **"How reliable is this?"** panel (`ConfidencePill`, exact-score probability, historical backtest hit rate for that confidence tier, top-3 scoreline probability pills, and `/about-the-model` link) paired with **`ProbabilityRing`** (3-segment SVG donut ring + hatched accessible `ProbabilityBar` + labeled outcome cards).
- **Tactical Pitch Lineups & Animated Timeline:** **`PitchSvg`** renders dark/light striped turf SVG pitches with club-accented player markers fading/scaling in staggered (`transformOrigin: 0px 0px`), paired with formation pills, position chips, and Form Rating badges. **`AnimatedTimelineTrack`** pops in 0′–45′–90+′ axis markers and staggered event rows with Lucide icons (`CircleDot`, `Square`, `ArrowLeftRight`), keeping Recorded events and Predicted goals strictly separate with the `"Illustrative scenario, not validated"` pill preserved.
- **"Why this prediction" & Matchweek Rail:** Displays narrative explanation with the prominent `"Template explanation"` pill whenever `why_source[locale] === "template"`, factor pills, animated xG bars, and a **"More predictions this matchweek"** horizontal scroll-snap rail of `MatchCard`s linking to sibling fixtures.


## 9. Report Pages and Redesign QA (D4)

- **Accuracy** uses the report header, metric cards, and league-accented ledger cards. Each evaluated record keeps the published score, recorded score, outcome and exact-score checks, probability split, scoring metrics, and timestamps. Missing and empty ledgers have localized states.
- **About the Model** uses the same header and metric cards, with the backtest window, results by league, calibration, confidence tiers, and scorer validation status. The calibration table wraps at phone widths. The wider league table has a labeled, keyboard-focusable scroll region.
- **Mobile details** reserve space for the UTC kickoff label before local time hydrates. The match timeline gives long explanatory labels room to wrap without losing text. Document-level overflow tests also check the body and main content widths so clipping cannot hide a layout regression.
- **Ownership** returned to Codex after #76 merged. The temporary Antigravity lane waiver is removed in D4. The D4 PR requires human review and merge.

### Lighthouse mobile results

Lighthouse 12.8.2 measured the English routes served by the local production build with real exports. These are lab measurements.

| Route | Performance | Accessibility | Best practices | Cumulative layout shift |
| --- | ---: | ---: | ---: | ---: |
| Home | 92 | 100 | 100 | 0 |
| Predictions | 92 | 100 | 100 | 0 |
| Club | 93 | 100 | 100 | 0 |
| League | 93 | 100 | 100 | 0 |
| Match with forecast | 92 | 100 | 100 | 0 |
| Finished match | 93 | 100 | 100 | 0 |
| Accuracy | 93 | 100 | 100 | 0 |
| About the Model | 92 | 100 | 100 | 0 |

### 390 px review screenshots

Full-page captures from the production build with real exports, at 390 × 844 CSS pixels and with reduced motion. The layout sweep also covered the other four league pages, an archived matchweek, and a finished match. It measured 78 route, locale, and theme combinations.

| Route | Match Night | Daylight |
| --- | --- | --- |
| Home | [English](screenshots/d4/home-en-dark.webp) | [Kazakh](screenshots/d4/home-kk-light.webp) |
| Predictions | [Kazakh](screenshots/d4/predictions-kk-dark.webp) | [Russian](screenshots/d4/predictions-ru-light.webp) |
| Club | [Russian](screenshots/d4/club-ru-dark.webp) | [English](screenshots/d4/club-en-light.webp) |
| League | [Kazakh](screenshots/d4/league-kk-dark.webp) | [Russian](screenshots/d4/league-ru-light.webp) |
| Match forecast | [Russian](screenshots/d4/match-ru-dark.webp) | [Kazakh](screenshots/d4/match-kk-light.webp) |
| Accuracy | [English](screenshots/d4/accuracy-en-dark.webp) | [Russian](screenshots/d4/accuracy-ru-light.webp) |
| About the Model | [Kazakh](screenshots/d4/model-kk-dark.webp) | [Russian](screenshots/d4/model-ru-light.webp) |

See the [run guide](../web/README.md#redesign-review) for the production build, Playwright checks, and Lighthouse commands.
