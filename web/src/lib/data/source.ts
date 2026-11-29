import { existsSync, realpathSync } from "node:fs";
import { dirname, join, resolve } from "node:path";

export const bundledExports = "deployment-data/exports";
export const bundledContracts = "deployment-data/contracts";

export function usesDeploymentBundle() {
  return process.env.TOUCHLINE_DEPLOY_BUNDLE === "1";
}

export function resolveDataSource(
  dataDir = process.env.TOUCHLINE_DATA_DIR ??
    (usesDeploymentBundle() ? bundledExports : "../data/exports"),
) {
  // Local exports can live outside the app, while prebuilt deployments bundle them.
  const directory = resolve(/* turbopackIgnore: true */ dataDir);
  let candidate = existsSync(/* turbopackIgnore: true */ directory)
    ? realpathSync(/* turbopackIgnore: true */ directory)
    : directory;

  // A marker also identifies copies of the fixture tree and symlink targets.
  while (
    !existsSync(/* turbopackIgnore: true */ join(candidate, ".sample-data"))
  ) {
    const parent = dirname(candidate);
    if (parent === candidate) return { directory, sample: false };
    candidate = parent;
  }
  return { directory, sample: true };
}

export function assertProductionDataSource({
  directory,
  sample,
}: ReturnType<typeof resolveDataSource>) {
  if (sample) {
    throw new Error(
      `Touchline SAMPLE DATA is forbidden in production: ${directory}`,
    );
  }
}
