# Touchline web

The frontend uses Next.js App Router, strict TypeScript, Tailwind, shadcn/ui primitives, and next-intl. English is the default locale. The canonical locale paths are `/en`, `/kk`, and `/ru`. The theme starts dark and remembers the selected mode. Inter and Playfair Display are bundled through `next/font/local`.

## Development

Use Node.js 22.18 or later. Run the following from `web/`.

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

The localized Playwright flow checks search, club, match, history, and accuracy in English, Kazakh, and Russian. Axe checks each view for serious and critical violations. The focused tests also exercise local kickoff times, theme switching, source attribution, and missing data.

## Web CI

Web CI runs lint, type checking, Vitest, and Playwright on pull requests that affect the frontend, contracts, or build inputs. It verifies that the production build rejects the development fixtures. It then builds with exports generated in the runner from the checked-in openfootball snapshot using the ETL exporter. This snapshot provides partial Premier League data for the build check. The workflow uses no live data feeds and publishes only Playwright screenshots.

## Validate and build with ETL exports

Set `TOUCHLINE_DATA_DIR` to the directory containing the static JSON exports. It defaults to `../data/exports` relative to `web/`. Relative overrides are resolved from the working directory.

```sh
export TOUCHLINE_DATA_DIR=/path/to/touchline/data/exports
npm run validate:data
npm run build
```

The build command validates all JSON files beneath that directory against the six v1 Draft 2020-12 [contracts](../contracts/README.md) with date-time checks enabled. It requires `meta.json`, `clubs-index.json`, and `accuracy.json`, checks file identity and cross-file fixture copies, and fails on invalid, missing required, or unexpected JSON. Server Components can create a typed store with `createExportStore` from `@/lib/data/server`; use `root`, `club`, `match`, and `matchweek` for validated reads. Unavailable data retains the values declared in the export contract. Contract examples are used by unit tests in temporary directories.
