import type { NextConfig } from "next";
import { PHASE_PRODUCTION_SERVER } from "next/constants.js";
import createNextIntlPlugin from "next-intl/plugin";
import {
  assertProductionDataSource,
  resolveDataSource,
  usesDeploymentBundle,
} from "./src/lib/data/source.ts";
import { createExportStore } from "./src/lib/data/store.ts";

const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

export default function config(phase: string): NextConfig {
  if (phase === PHASE_PRODUCTION_SERVER) {
    assertProductionDataSource(resolveDataSource());
  }

  return withNextIntl({
    poweredByHeader: false,
    devIndicators: false,
    ...(usesDeploymentBundle() && {
      env: { TOUCHLINE_DEPLOY_BUNDLE: "1" },
      outputFileTracingIncludes: { "/*": ["./deployment-data/**/*.json"] },
    }),
    generateBuildId() {
      // Type generation loads the production config without creating a build.
      assertProductionDataSource(resolveDataSource());
      createExportStore().validateAll();
      return null; // Use Next.js's default build ID.
    },
    outputFileTracingExcludes: { "/*": ["./tests/fixtures/**"] },
  });
}
