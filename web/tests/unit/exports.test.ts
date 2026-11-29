import {
  copyFileSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  assertProductionDataSource,
  resolveDataSource,
} from "../../src/lib/data/source";
import { createExportStore } from "../../src/lib/data/store";

const schemaDir = fileURLToPath(
  new URL("../../../contracts/", import.meta.url),
);
const examples = {
  meta: "meta.json",
  "clubs-index": "clubs-index.json",
  club: "club/northbridge.json",
  match: "match/match-example-13.json",
  matchweek: "league/PL/2026-2027/matchweek-13.json",
  accuracy: "accuracy.json",
};
let dataDir: string;
let store: ReturnType<typeof createExportStore>;

beforeEach(() => {
  dataDir = mkdtempSync(join(tmpdir(), "touchline-exports-"));
  for (const [name, path] of Object.entries(examples)) {
    const destination = join(dataDir, path);
    mkdirSync(dirname(destination), { recursive: true });
    copyFileSync(join(schemaDir, "examples", `${name}.json`), destination);
  }
  store = createExportStore({ dataDir, schemaDir });
});

afterEach(() => rmSync(dataDir, { recursive: true, force: true }));

describe("Touchline exports", () => {
  it("validates each contract and retains unavailable fields", () => {
    expect(store.validateAll()).toEqual({
      meta: 1,
      "clubs-index": 1,
      club: 1,
      match: 1,
      matchweek: 1,
      accuracy: 1,
      "model-card": 0,
    });
    expect(
      store.match("match-example-13").observations.shot_xg.values,
    ).toBeNull();
    expect(store.root("clubs-index").clubs).toHaveLength(2);
  });

  it("stops on a malformed JSON file without printing the JSON", () => {
    writeFileSync(join(dataDir, examples.match), "[erroneous-text");
    expect(() => store.validateAll()).toThrow(
      /match-example-13\.json.*Invalid JSON/,
    );
  });

  it("rejects invalid timestamps and fixture markers", () => {
    const path = join(dataDir, examples.meta);
    const valid = store.root("meta");
    writeFileSync(
      path,
      JSON.stringify({ ...valid, generated_at: "2026-02-30T08:00:00Z" }),
    );
    expect(() => store.validateAll()).toThrow(/meta\.json.*date-time/);
    writeFileSync(path, JSON.stringify({ ...valid, _fixture: true }));
    expect(() => store.validateAll()).toThrow(
      /meta\.json.*additional properties/,
    );
  });

  it("checks file identity and rejects traversal from read methods", () => {
    const path = join(dataDir, examples.match);
    const content = readFileSync(path, "utf8");
    writeFileSync(path, content.replace('"match-example-13"', '"wrong-id"'));
    expect(() => store.validateAll()).toThrow(
      /Match ID does not match its path/,
    );
    expect(() => store.club("../meta")).toThrow(/Unexpected export path/);
  });

  it("rejects missing required files and unexpected JSON paths", () => {
    rmSync(join(dataDir, examples.accuracy));
    expect(() => store.validateAll()).toThrow(
      /Missing required export: .*accuracy\.json/,
    );
    writeFileSync(join(dataDir, "other.json"), "{}");
    expect(() => store.validateAll()).toThrow(
      /Unexpected export path: other\.json/,
    );
  });

  it("rejects an inconsistent fixture copy across files", () => {
    const match = store.match("match-example-13");
    writeFileSync(
      join(dataDir, examples.match),
      JSON.stringify({ ...match, venue: "Another Ground" }),
    );
    expect(() => store.validateAll()).toThrow(
      /Fixture match-example-13 disagrees with/,
    );
  });

  it("checks the probability distribution", () => {
    const match = store.match("match-example-13");
    if (!match.prediction)
      throw new Error("The contract example must include a prediction");
    match.prediction.probabilities.draw = 0.2;
    writeFileSync(join(dataDir, examples.match), JSON.stringify(match));
    expect(() => store.validateAll()).toThrow(/probabilities must sum to 1/);
  });

  it("accepts legacy matches without a minor version", () => {
    const match = store.match("match-example-13");
    delete match.schema_minor_version;
    if (!match.prediction) throw new Error("Missing example prediction");
    delete match.prediction.why_source;
    delete match.prediction.confidence_tier;
    delete match.prediction.predicted_score_probability;
    writeFileSync(join(dataDir, examples.match), JSON.stringify(match));
    expect(store.validateAll().match).toBe(1);
  });

  it("validates provenance and the explicit scoreline probability", () => {
    const match = store.match("match-example-13");
    const prediction = match.prediction;
    if (!prediction?.why_source) throw new Error("Missing example provenance");
    prediction.why_source.en = null;
    const path = join(dataDir, examples.match);
    writeFileSync(path, JSON.stringify(match));
    expect(() => store.match(match.id)).toThrow(/why_source/);

    prediction.why_source.en = "template";
    prediction.predicted_score_probability = 0.9;
    writeFileSync(path, JSON.stringify(match));
    expect(() => store.match(match.id)).toThrow(
      /disagrees with its top scoreline/,
    );

    delete prediction.predicted_score_probability;
    writeFileSync(path, JSON.stringify(match));
    expect(() => store.match(match.id)).toThrow(/predicted_score_probability/);
  });

  it("validates a model card when present and rejects unknown metrics", () => {
    const path = join(dataDir, "model-card.json");
    copyFileSync(join(schemaDir, "examples", "model-card.json"), path);
    expect(store.validateAll()["model-card"]).toBe(1);
    const card = store.root("model-card");
    writeFileSync(
      path,
      JSON.stringify({
        ...card,
        headline_metrics: {
          ...card.headline_metrics,
          unknown_benchmark: 0.55,
        },
      }),
    );
    expect(() => store.root("model-card")).toThrow(/unevaluated properties/);

    card.confidence_tiers.low.n = 0;
    card.confidence_tiers.low.observed_hit_rate = null;
    writeFileSync(path, JSON.stringify(card));
    expect(() => store.root("model-card")).toThrow(/group counts disagree/);
  });

  it("validates the checked-in sample exports", () => {
    const fixtureDir = fileURLToPath(
      new URL("../fixtures/exports/", import.meta.url),
    );
    expect(resolveDataSource(fixtureDir).sample).toBe(true);
    expect(
      createExportStore({ dataDir: fixtureDir, schemaDir }).validateAll(),
    ).toEqual({
      ...store.validateAll(),
      match: 2,
      matchweek: 3,
      "model-card": 1,
    });
  });

  it("rejects marked exports in production, including through symlinks", () => {
    expect(resolveDataSource(dataDir).sample).toBe(false);
    writeFileSync(join(dataDir, ".sample-data"), "SAMPLE DATA");
    const alias = join(dataDir, "alias");
    symlinkSync(dataDir, alias, "dir");
    expect(() => assertProductionDataSource(resolveDataSource(alias))).toThrow(
      /SAMPLE DATA is forbidden in production/,
    );
  });
});
