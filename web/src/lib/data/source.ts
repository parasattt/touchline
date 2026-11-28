import { existsSync, realpathSync } from "node:fs";
import { dirname, join, resolve } from "node:path";

export function resolveDataSource(
  dataDir = process.env.TOUCHLINE_DATA_DIR ?? "../data/exports",
) {
  // The export directory is supplied at deployment, outside the app bundle.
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
