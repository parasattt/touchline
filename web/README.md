# Touchline web

The frontend uses Next.js App Router, strict TypeScript, Tailwind, shadcn/ui primitives, and next-intl. English is the default locale. The canonical locale paths are `/en`, `/kk`, and `/ru`. The theme starts dark and remembers the selected mode. Inter and Playfair Display are bundled through `next/font/local`.

## Development

Use Node.js 22.18 or later in the 22.x series. Run the following from `web/`.

```sh
npm ci
npm run dev
npm run format:check
npm run lint
npm run typecheck
npm test
npx playwright install chromium
npm run test:e2e
```

The scaffold shell can run before the pipeline exports are available. To run against the sample exports from the contract examples, set the data directory explicitly. The shell displays a `SAMPLE DATA` banner.

```sh
TOUCHLINE_DATA_DIR=tests/fixtures/exports npm run validate:data
TOUCHLINE_DATA_DIR=tests/fixtures/exports npm run dev
```

Playwright starts its own development server using these exports. Keep the `.sample-data` marker if you copy the fixture directory. Production builds and servers reject marked data directories.

The localized Playwright flow checks search, club, match, history, accuracy, and About the model in English, Kazakh, and Russian. Axe checks each view for serious and critical violations. The focused tests also exercise local kickoff times, theme switching, source attribution, and missing data.

## Web CI

Web CI runs lint, type checking, Vitest, and Playwright on pull requests that affect the frontend, contracts, or build inputs. It verifies that the production build rejects the development fixtures. It then builds with exports generated in the runner from the checked-in openfootball snapshot using the ETL exporter. This snapshot provides partial Premier League data for the build check. The workflow uses no live data feeds and publishes only Playwright screenshots.

## Validate and build with ETL exports

Set `TOUCHLINE_DATA_DIR` to the directory containing the static JSON exports. It defaults to `../data/exports` relative to `web/`. Relative overrides are resolved from the working directory.

```sh
export TOUCHLINE_DATA_DIR=/path/to/touchline/data/exports
npm run validate:data
npm run build
```

The build command validates all JSON files beneath that directory against the versioned Draft 2020-12 [contracts](../contracts/README.md) with date and date-time checks enabled. It validates `model-card.json` when present. It requires `meta.json`, `clubs-index.json`, and `accuracy.json`, checks file identity and cross-file fixture copies, and fails on invalid, missing required, or unexpected JSON. Server Components can create a typed store with `createExportStore` from `@/lib/data/server`; use `root`, `club`, `match`, and `matchweek` for validated reads. Unavailable data retains the values declared in the export contract. Contract examples are used by unit tests in temporary directories.

## Performance and accessibility audit

Lighthouse 12.8.2 measured the English routes on the local production server with the full ETL exports. All eight runs had an accessibility score of 100 and a cumulative layout shift score of 0.

| Page               | Mobile performance | Desktop performance | Mobile largest contentful paint |
| ------------------ | -----------------: | ------------------: | ------------------------------: |
| Home               |                 94 |                 100 |                          3.01 s |
| Arsenal club       |                 94 |                 100 |                          2.98 s |
| Arsenal vs Chelsea |                 97 |                 100 |                          2.58 s |
| Accuracy           |                 97 |                 100 |                          2.66 s |

With `TOUCHLINE_DATA_DIR` set to the full exports, run `npm run build` and `npm run start -- --port 3197`. In another shell, run Lighthouse for `/en`, `/en/clubs/arsenal`, `/en/matches/PL_2026-2027_arsenal_vs_chelsea`, and `/en/accuracy`.

```sh
npx --yes lighthouse@12.8.2 http://127.0.0.1:3197/en \
  --only-categories=performance,accessibility \
  --output=html --output=json --output-path=./home-mobile \
  --chrome-flags="--headless=new"
```

Use `--preset=desktop` and a distinct output path for desktop. The HTML reports include the final viewport screenshots. Web CI also saves full-page screenshots in both themes and runs axe on the localized pages and the light mobile layouts. Playwright verifies keyboard access to main content and disables the theme control transition when reduced motion is requested.

## Redesign review

From `web/`, install dependencies and run the checks. Playwright uses the marked development fixture snapshot. Its redesign suite checks seven page types, including both forecast and finished match states, at 390 × 844 in English, Kazakh, and Russian, in both themes and with reduced motion. It checks page widths, runs axe, and verifies native Kazakh glyphs in Inter and Exo 2.

```sh
npm ci
npm run lint
npm run typecheck
npm test
npx playwright install chromium
npm run test:e2e
```

Set `TOUCHLINE_DATA_DIR` to an absolute path to validated ETL exports for the production review.

```sh
export TOUCHLINE_DATA_DIR=/path/to/data/exports
npm run build
npm run start -- --port 3197
```

With Chrome installed, run the mobile Lighthouse audit from another shell. If the local snapshot uses different IDs, substitute a real club, forecast match, and finished match from that snapshot.

```sh
reports=$(mktemp -d)
for route in /en /en/predictions /en/clubs/arsenal /en/leagues/PL \
  /en/matches/PL_2026-2027_liverpool_vs_sunderland \
  /en/matches/PL_2026-2027_arsenal_vs_chelsea /en/accuracy /en/about-the-model
do
  npx --yes lighthouse@12.8.2 "http://127.0.0.1:3197$route" \
    --only-categories=performance,accessibility,best-practices \
    --output=html --output=json --output-path="$reports/${route##*/}" \
    --chrome-flags="--headless=new"
done
printf '%s\n' "$reports"
```

Open the [redesign screenshots](../docs/design-system.md#390-px-review-screenshots) to compare Match Night and Daylight. To reproduce a capture, open the corresponding locale and route in Chromium at 390 × 844, enable reduced motion, select the theme, and capture the full page. The club screenshot uses Borussia Mönchengladbach for a long club-name example.

## Vercel production setup

1. Create a Vercel project with the Next.js framework preset and Node.js 22.x. Use the project root (`.`) because GitHub Actions runs the CLI from `web/`. Leave the Vercel Git integration disconnected so refreshes drive production releases. Keep automatic assignment of production domains enabled.
2. Create a Vercel access token with access to that project. Add it as the `VERCEL_TOKEN` GitHub Actions repository secret. Add the Vercel account or team ID as `VERCEL_ORG_ID` and the project ID as `VERCEL_PROJECT_ID`. The Vercel project settings show the project ID, and `vercel link` records both IDs in `.vercel/project.json`. Keep this file local.
3. After merging the deployment workflow to `main`, run **Daily Data & Prediction Refresh** on `main` to start the first release. Check **Deploy Touchline to Vercel** in GitHub Actions and verify the production URL in the Vercel dashboard. [Vercel’s GitHub Actions setup guide](https://vercel.com/kb/guide/how-can-i-use-github-actions-with-vercel)

The deployment workflow runs after a successful daily or matchday refresh on `main`. It downloads that run’s artifact, stages and validates the exports using `TOUCHLINE_DATA_DIR`, and bundles the exports and schema files with the Next.js functions. The existing sample-data guard runs before packaging. Leave `TOUCHLINE_DATA_DIR` unset in Vercel project settings. The bundled path is selected by the CI build.

The job compares a SHA-256 fingerprint with the latest successful Vercel production deployment. The comparison ignores JSON formatting and export timestamps that change without affecting the underlying data. Scores, forecasts, results, upstream data dates, and availability are included. The accompanying snapshot timestamp lets the job skip an older artifact when a newer snapshot has already deployed. GitHub Actions serializes production deploy jobs. Frontend-only changes go out with the next changed export. If a deploy fails, the next successful refresh can retry against the last successful deployment.

### Search and sharing

Set `NEXT_PUBLIC_SITE_URL` in the Vercel production environment to the full origin of your primary domain. Touchline uses this origin for canonical URLs, language alternates, and the sitemap. Without it, the build uses `VERCEL_PROJECT_PRODUCTION_URL` when available and `http://localhost:3000` for local development. [Vercel system environment variables](https://vercel.com/docs/environment-variables/system-environment-variables)

After a deployment, open `/robots.txt`, `/sitemap.xml`, or `/manifest.webmanifest` on that origin. The sitemap includes localized routes for clubs indexed in the export and matches with standalone details. Older archive-only fixtures remain accessible from the league calendar with their season and matchweek context. To preview a match or club share card, append `/opengraph-image` to its localized detail URL.
