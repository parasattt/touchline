import { readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import Ajv2020, {
  type AnySchema,
  type ValidateFunction,
} from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { checkExport, createFixtureInventory } from "./invariants.ts";
import {
  clubPath,
  exportKind,
  matchPath,
  matchweekPath,
  requiredRootFiles,
  rootPath,
  type RootKind,
} from "./paths.ts";
import type { ExportData, ExportKind, LeagueCode } from "./types.ts";
import {
  assertProductionDataSource,
  bundledContracts,
  resolveDataSource,
  usesDeploymentBundle,
} from "./source.ts";

type Options = { dataDir?: string; schemaDir?: string };

function parseJson(file: string): unknown {
  const source = readFileSync(file, "utf8");
  try {
    return JSON.parse(source);
  } catch {
    // JSON parser errors may quote input. Report the file without exposing its contents.
    throw new Error(`Invalid JSON: ${file}`);
  }
}

function readSchema(file: string): AnySchema {
  const value = parseJson(file);
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new Error(`Expected a JSON Schema object: ${file}`);
  }
  return value;
}

function compileContracts(schemaDir: string) {
  // The shared fixture type is composed through a reference and unevaluatedProperties.
  const ajv = new Ajv2020({
    allErrors: true,
    strict: true,
    strictTypes: false,
  });
  addFormats(ajv);
  ajv.addSchema(readSchema(join(schemaDir, "definitions.json")));

  function compile<K extends ExportKind>(
    kind: K,
  ): ValidateFunction<ExportData[K]> {
    return ajv.compile<ExportData[K]>(
      readSchema(join(schemaDir, `${kind}.schema.json`)),
    );
  }

  return {
    meta: compile("meta"),
    "clubs-index": compile("clubs-index"),
    club: compile("club"),
    match: compile("match"),
    matchweek: compile("matchweek"),
    accuracy: compile("accuracy"),
    "model-card": compile("model-card"),
  };
}

// The bundled production contracts stay fixed for the lifetime of the process.
let productionContracts: ReturnType<typeof compileContracts> | undefined;

export function createExportStore(options: Options = {}) {
  const source = resolveDataSource(options.dataDir);
  if (process.env.NODE_ENV === "production") assertProductionDataSource(source);
  const dataDir = source.directory;
  const schemaDir = options.schemaDir
    ? resolve(/* turbopackIgnore: true */ options.schemaDir)
    : usesDeploymentBundle()
      ? resolve(bundledContracts)
      : resolve("../contracts");
  const validators: { [K in ExportKind]: ValidateFunction<ExportData[K]> } =
    process.env.NODE_ENV === "production" && !options.schemaDir
      ? (productionContracts ??= compileContracts(schemaDir))
      : compileContracts(schemaDir);

  function read<K extends ExportKind>(kind: K, path: string): ExportData[K] {
    const file = join(dataDir, path);
    try {
      if (exportKind(path) !== kind)
        throw new Error(`Expected a ${kind} export path`);
      const data = parseJson(file);
      const validate: ValidateFunction<ExportData[K]> = validators[kind];
      if (!validate(data)) {
        const problems = validate.errors?.map(
          ({ instancePath, message }) => `${instancePath || "/"} ${message}`,
        );
        throw new Error(`Schema validation failed: ${problems?.join("; ")}`);
      }
      checkExport(path, data);
      return data;
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      throw new Error(`Touchline export ${file}: ${detail}`, { cause: error });
    }
  }

  function validateAll() {
    const counts = {
      meta: 0,
      "clubs-index": 0,
      club: 0,
      match: 0,
      matchweek: 0,
      accuracy: 0,
      "model-card": 0,
    };
    const recordFixtureCopies = createFixtureInventory();

    function visit(folder: string) {
      for (const entry of readdirSync(join(dataDir, folder), {
        withFileTypes: true,
      })) {
        const path = folder ? `${folder}/${entry.name}` : entry.name;
        if (entry.isSymbolicLink())
          throw new Error(
            `Symbolic links are unsupported inside the export directory: ${path}`,
          );
        if (entry.isDirectory()) visit(path);
        else if (entry.name.toLowerCase().endsWith(".json")) {
          if (!entry.isFile())
            throw new Error(`Export is not a regular file: ${path}`);
          const kind = exportKind(path);
          const data = read(kind, path);
          try {
            recordFixtureCopies(path, data);
          } catch (error) {
            const detail =
              error instanceof Error ? error.message : String(error);
            throw new Error(`Touchline export ${path}: ${detail}`, {
              cause: error,
            });
          }
          counts[kind] += 1;
        }
      }
    }

    visit("");
    for (const [path, kind] of Object.entries(requiredRootFiles)) {
      if (counts[kind] === 0)
        throw new Error(`Missing required export: ${join(dataDir, path)}`);
    }
    return counts;
  }

  return {
    dataDir,
    root: <K extends RootKind>(kind: K) => read(kind, rootPath(kind)),
    club: (slug: string) => read("club", clubPath(slug)),
    match: (id: string) => read("match", matchPath(id)),
    matchweek: (league: LeagueCode, season: string, week: number) =>
      read("matchweek", matchweekPath(league, season, week)),
    validateAll,
  };
}
