import { readdirSync } from "node:fs";
import { join } from "node:path";
import type { MetadataRoute } from "next";
import { isMatchId } from "@/lib/data/paths";
import { createExportStore } from "@/lib/data/server";
import { buildSitemap } from "@/lib/seo";

export const dynamic = "force-static";

export default function sitemap(): MetadataRoute.Sitemap {
  const store = createExportStore();
  const directory = join(store.dataDir, "match");
  let matchIds: string[];
  try {
    matchIds = readdirSync(/* turbopackIgnore: true */ directory, {
      withFileTypes: true,
    })
      .filter((entry) => entry.isFile() && entry.name.endsWith(".json"))
      .map((entry) => entry.name.slice(0, -5))
      .filter(isMatchId)
      .sort();
  } catch (error) {
    if (!(error instanceof Error && "code" in error && error.code === "ENOENT"))
      throw error;
    matchIds = [];
  }

  return buildSitemap(
    store.root("clubs-index").clubs.map(({ slug }) => slug),
    matchIds.map((id) => store.match(id).id),
  );
}
