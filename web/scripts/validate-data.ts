import { createExportStore } from "../src/lib/data/store.ts";

try {
  const store = createExportStore();
  const counts = store.validateAll();
  const summary = Object.entries(counts)
    .map(([kind, count]) => `${kind}=${count}`)
    .join(", ");
  console.log(`Validated Touchline exports in ${store.dataDir} (${summary}).`);
} catch (error) {
  console.error(error instanceof Error ? error.message : String(error));
  process.exitCode = 1;
}
