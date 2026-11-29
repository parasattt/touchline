import { createHash } from "node:crypto";
import { appendFileSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { exportKind } from "../src/lib/data/paths.ts";
import {
  assertProductionDataSource,
  resolveDataSource,
} from "../src/lib/data/source.ts";
import { createExportStore } from "../src/lib/data/store.ts";
import type { ExportData } from "../src/lib/data/types.ts";

function fingerprint(directory: string, snapshot: string) {
  const hash = createHash("sha256");
  const files = readdirSync(directory, { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile() && entry.name.endsWith(".json"))
    .map((entry) =>
      join(entry.parentPath, entry.name).slice(directory.length + 1),
    )
    .sort();

  for (const path of files) {
    let value: unknown = JSON.parse(
      readFileSync(join(directory, path), "utf8"),
    );
    // The exporter rewrites these timestamps even when football data is unchanged.
    switch (exportKind(path)) {
      case "meta": {
        const meta = value as ExportData["meta"];
        value = {
          ...meta,
          generated_at: null,
          freshness: Object.fromEntries(
            Object.entries(meta.freshness).map(([feed, info]) => [
              feed,
              {
                ...info,
                last_success_at:
                  info.last_success_at === snapshot
                    ? null
                    : info.last_success_at,
                data_as_of:
                  (feed === "elo_engine" || feed === "football_data_org") &&
                  info.data_as_of === snapshot
                    ? null
                    : info.data_as_of,
              },
            ]),
          ),
        };
        break;
      }
      case "club": {
        const club = value as ExportData["club"];
        if (club.standing?.as_of === snapshot) club.standing.as_of = "";
        break;
      }
      case "accuracy":
      case "model-card":
        (value as ExportData["accuracy" | "model-card"]).generated_at = "";
    }
    hash.update(path).update("\0");
    hash
      .update(
        JSON.stringify(value, (_key, item: unknown) => {
          if (item === null || typeof item !== "object" || Array.isArray(item))
            return item;
          const record = item as Record<string, unknown>;
          return Object.fromEntries(
            Object.keys(record)
              .sort()
              .map((key) => [key, record[key]]),
          );
        }),
      )
      .update("\0");
  }
  return hash.digest("hex");
}

async function main() {
  const source = resolveDataSource();
  assertProductionDataSource(source);
  const store = createExportStore();
  store.validateAll();
  const snapshot = store.root("meta").generated_at;
  const hash = fingerprint(source.directory, snapshot);

  const { VERCEL_TOKEN, VERCEL_ORG_ID, VERCEL_PROJECT_ID, GITHUB_OUTPUT } =
    process.env;
  if (!VERCEL_TOKEN || !VERCEL_ORG_ID || !VERCEL_PROJECT_ID || !GITHUB_OUTPUT) {
    throw new Error(
      "Vercel credentials or the GitHub output path are missing.",
    );
  }
  const endpoint = new URL("https://api.vercel.com/v6/deployments");
  endpoint.search = new URLSearchParams({
    projectId: VERCEL_PROJECT_ID,
    target: "production",
    state: "READY",
    limit: "1",
  }).toString();
  if (VERCEL_ORG_ID.startsWith("team_"))
    endpoint.searchParams.set("teamId", VERCEL_ORG_ID);
  const response = await fetch(endpoint, {
    headers: { Authorization: `Bearer ${VERCEL_TOKEN}` },
    signal: AbortSignal.timeout(30_000),
  }).catch(() => {
    throw new Error("Could not reach the Vercel deployment API.");
  });
  if (!response.ok)
    throw new Error(
      `Vercel deployment lookup failed (HTTP ${response.status}).`,
    );
  const result = (await response.json().catch(() => {
    throw new Error("Vercel returned an unreadable deployment response.");
  })) as {
    deployments?: {
      meta?: { touchlineExports?: string; touchlineSnapshot?: string };
    }[];
  };
  if (!Array.isArray(result?.deployments))
    throw new Error("Unexpected Vercel deployment response.");
  const previous = result.deployments[0]?.meta;
  const unchanged = previous?.touchlineExports === hash;
  const stale =
    Date.parse(previous?.touchlineSnapshot ?? "") > Date.parse(snapshot);
  if (unchanged || stale) {
    console.log(
      unchanged
        ? "Exports are unchanged. Skipping deployment."
        : "A newer snapshot is already deployed.",
    );
  }
  appendFileSync(
    GITHUB_OUTPUT,
    `deploy=${!unchanged && !stale}\nhash=${hash}\nsnapshot=${snapshot}\n`,
  );
}

main().catch((error: unknown) => {
  console.error(
    error instanceof Error ? error.message : "Deployment planning failed.",
  );
  process.exitCode = 1;
});
