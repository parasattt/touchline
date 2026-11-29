# Touchline export contracts

Version 1 uses JSON Schema Draft 2020-12. Every export has the integer `schema_version: 1`. Version 1.1 adds `schema_minor_version: 1` to the model card and new match exports. The web accepts legacy matches without that field. Validate against the schema before publishing or building the web app. Enable date and date-time format assertions and register [`definitions.json`](definitions.json) by its `$id` before resolving references. The URI is a schema identifier for offline resolution. Breaking changes require a version bump and a handoff entry in [`docs/COORDINATION.md`](../docs/COORDINATION.md).

The export paths below are relative to `TOUCHLINE_DATA_DIR`, which defaults to `../data/exports` relative to `web/`. The examples describe fictional clubs, players, and fixtures. They are for contract validation and documentation only.

| Export path | Schema | Example |
| --- | --- | --- |
| `meta.json` | [Metadata](meta.schema.json) | [meta.json](examples/meta.json) |
| `clubs-index.json` | [Club search index](clubs-index.schema.json) | [clubs-index.json](examples/clubs-index.json) |
| `club/{slug}.json` | [Club detail](club.schema.json) | [club.json](examples/club.json) |
| `match/{id}.json` | [Match detail](match.schema.json) | [match.json](examples/match.json) |
| `league/{code}/{season}/matchweek-{n}.json` | [Matchweek](matchweek.schema.json) | [matchweek.json](examples/matchweek.json) |
| `accuracy.json` | [Accuracy](accuracy.schema.json) | [accuracy.json](examples/accuracy.json) |
| `model-card.json` (optional) | [Model card](model-card.schema.json) | [model-card.json](examples/model-card.json) |

## Shared conventions

- Publish stable, provider-independent string IDs for clubs, matches, and players. IDs and slugs are case-sensitive. Use lowercase, hyphen-separated slugs in club paths and six-digit hex colors with a leading `#`. The search index includes aliases for alternate spellings, abbreviations, and localized names where known.
- `competition_id` is the league code in v1. The supported codes are `PL` (Premier League), `PD` (La Liga), `BL1` (Bundesliga), `SA` (Serie A), and `FL1` (Ligue 1). `competition_type` is always `league`. Use `YYYY-YYYY` with consecutive years for `season` and one-based integers for matchweeks.
- Use UTC timestamps ending in `Z`. If the source has no exact kickoff time, publish `kickoff_utc: null`. Use `venue: null` for an unknown venue.
- `result` is the final home and away score and is populated only when `status` is `finished`. Other statuses are `scheduled`, `live`, `postponed`, `suspended`, and `cancelled`.
- All probabilities, confidence scores, and hit rates use decimals in `[0, 1]`. Percentages are a presentation choice. JSON objects reject fields outside the contract, including development fixture markers and provider payload fields.

## Metadata and club pages

- `freshness` maps stable source keys to `status`, `last_success_at`, and `data_as_of`. Use `current` or `stale` for usable data according to the source's freshness window. Use `unavailable` when no usable data can be exported. `last_success_at` tracks the last successful retrieval and `data_as_of` tracks the newest timestamp represented by that data where known. Use `null` for unknown dates or unused model/prompt versions.
- A club profile's `league` identifies its current or last known tracked league. `season` identifies the club page's snapshot. For a club with no standing in that snapshot, publish `standing: null`. Table points reflect reported adjustments. `recent_results` and its `last_5_form` outcomes are newest first, from the club's perspective. The form can contain fewer than five results.
- `next_fixtures` includes up to three upcoming league matches, sorted by kickoff with unknown times last. Copy the match prediction's score, probabilities, and confidence into `prediction_preview` when available. Use `null` otherwise. A club can have fewer than two fixtures available, including none.

## Match details and availability

- `events` is a chronological collection of goals, substitutions, and cards. Teams use the match-relative values `home` and `away`. For an own goal, `team` is the side credited with the goal and `player` is the player who scored it. Use `null` for an unidentified player and `unknown` for an unclassified goal or card. Use regulation minutes 0–90 and a separate `added_time` for stoppage time. For example, 90+4 uses `minute: 90` and `added_time: 4`. Set `added_time` to `null` if no added time is reported.
- `observations` contains independent coverage for shot xG, player xG, player xA, injuries, and suspensions. Each collection and the event timeline use `{ availability, values }`. Use `available` for complete coverage, `partial` for incomplete coverage, and `unavailable` with `values: null` when the data is missing. Injuries and suspensions also support `estimated` when the published list includes inferred absences. An empty `values` array means the source reported no entries within the stated coverage. For player xG and xA, `value` is the player's match total for that metric.
- `prediction: null` means there is no forecast. `expected_goals` contains model estimates per team. `top_scorelines` is ordered from highest to lowest probability and can represent a subset of the score distribution. `confidence` is the model's confidence for the overall prediction. `key_factors` uses stable IDs and localized labels. `why` has `en`, `kk`, and `ru` keys with two or three sentences per available language and `null` when a language was unavailable. `predicted_scorers: null` denotes an unavailable scorer forecast. An empty array denotes a supplied forecast with no scorer picked.
- A version 1.1 forecast also includes `why_source`, `confidence_tier`, and `predicted_score_probability`. For each language, `why_source` is `llm` or `template` when the explanation exists and `null` when its text is unavailable. The ETL derives `confidence_tier` from backtest-calibrated rules and retains the numeric `confidence`. The exact score probability agrees with the matching entry in `top_scorelines` when present.
- `prediction.data_gaps` lists missing, partial, or estimated inputs at forecast time. Current observation coverage can change after the forecast. A provided XI contains 11 players. Pitch placement uses `line` from the goalkeeper's line (0) toward the forwards, and one-based `slot` within each line, from the team's left to right in its direction of play. Use `null` for an unknown XI, formation, position, pitch placement, start probability, or Form Rating. `lineup_status` is `confirmed` when every supplied XI is verified, `probable` when any supplied XI is estimated, and `null` when both XIs are unavailable. Form Ratings are on a 0–10 scale.

## Model card

- Publish `model-card.json` when walk-forward backtest metrics are available. Use inclusive UTC calendar dates and report the number of evaluated matches in `backtest_window.matches_evaluated`.
- Publish calibration buckets in ascending order using `<45`, `45-55`, `55-65`, `65-75`, and `>=75`. Each lower bound is inclusive and each upper bound is exclusive. Represent empty buckets and confidence tiers with `n: 0` and null rates or means.
- Calibration buckets, confidence tiers, and per-league group counts each sum to `matches_evaluated`. Use the always-home-win baseline for context. Set `scorer_minute_validated` to `false` unless walk-forward evidence supports that forecast.

## Matchweeks and evaluation

- Each matchweek includes fixture summaries for the requested league and season, including finished results. `matches` may be empty. Each summary's competition, season, and matchweek match the enclosing document.
- A finished match with a pre-kickoff prediction has a `prediction_vs_actual` block. An outcome hit means the predicted score and final score imply the same home win, draw, or away win. An exact-score hit means both goal counts match. Evaluate the published pre-kickoff prediction against the final score.
- Per-match Brier score sums the three squared errors against the observed one-hot outcome. Ranked Probability Score (RPS) uses the order home win, draw, away win, and averages the first two squared cumulative errors. Aggregate `brier` and `rps` are arithmetic means over evaluated matches.
- Publish one evaluation per match in `evaluated_predictions` and set `evaluated_count` to the list length, `exact_score_hits` to the number of exact-score hits, and `outcome_hit_rate` to the share of outcome hits. Before any evaluations exist, publish an empty list, both counts as zero, and the rate and both aggregate scores as `null`.

JSON Schema checks individual documents. The export producer and consuming loader also need to check consistency across fields and files. This includes path keys matching document keys, distinct home and away clubs, unique canonical IDs within lists, consistent copies of fixture summaries, chronological and ranking order, unique lineup placements when known, and accuracy counts and metrics that agree with the evaluation list. Win/draw/loss probabilities must sum to 1 within an absolute tolerance of `0.000001` after rounding.

## Validate the examples locally

From the repository root, run this with Python and the `jsonschema` package installed. References resolve against the registered local schemas.

```python
from pathlib import Path
import json

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

root = Path("contracts")
shared = json.loads((root / "definitions.json").read_text(encoding="utf-8"))
Draft202012Validator.check_schema(shared)
registry = Registry().with_resource(shared["$id"], Resource.from_contents(shared))

for path in sorted(root.glob("*.schema.json")):
    schema = json.loads(path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    example_path = root / "examples" / path.name.replace(".schema.json", ".json")
    example = json.loads(example_path.read_text(encoding="utf-8"))
    validator = Draft202012Validator(
        schema, registry=registry, format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    validator.validate(example)
    print(f"Validated {example_path}")
```
