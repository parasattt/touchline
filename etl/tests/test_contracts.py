"""Contract validation tests against Codex's JSON Schema Draft 2020-12 specs in /contracts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from touchline.config import DEFAULT_DB_PATH, REPO_ROOT
from touchline.db.store import TouchlineStore
from touchline.export import DEFAULT_EXPORTS_DIR, export_static_site
from touchline.reconciliation.matcher import EntityReconciler

CONTRACTS_DIR = REPO_ROOT / "contracts"


def _build_validators() -> dict[str, Draft202012Validator]:
    shared = json.loads((CONTRACTS_DIR / "definitions.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(shared)
    registry: Registry[Any] = Registry().with_resource(
        shared["$id"], Resource.from_contents(shared)
    )
    validators: dict[str, Draft202012Validator] = {}
    for path in sorted(CONTRACTS_DIR.glob("*.schema.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        name = path.name.replace(".schema.json", "")
        validators[name] = Draft202012Validator(
            schema, registry=registry, format_checker=Draft202012Validator.FORMAT_CHECKER
        )
    return validators


REQUIRED_SCHEMAS = {
    "accuracy",
    "club",
    "clubs-index",
    "match",
    "matchweek",
    "meta",
    "model-card",
}
OPTIONAL_SCHEMAS: set[str] = set()


def test_contract_examples_validate_cleanly() -> None:
    validators = _build_validators()
    found = set(validators.keys())
    assert REQUIRED_SCHEMAS.issubset(found), f"Missing required schemas: {REQUIRED_SCHEMAS - found}"
    assert found.issubset(REQUIRED_SCHEMAS | OPTIONAL_SCHEMAS), (
        f"Unexpected schemas: {found - (REQUIRED_SCHEMAS | OPTIONAL_SCHEMAS)}"
    )
    for name, validator in validators.items():
        example_path = CONTRACTS_DIR / "examples" / f"{name}.json"
        example = json.loads(example_path.read_text(encoding="utf-8"))
        validator.validate(example)


def test_exporter_output_validates_against_all_six_contracts(tmp_path: Path) -> None:
    store = TouchlineStore(tmp_path / "export_test.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()

    with store.transaction():
        store.upsert_match(
            match_id="eng-premier-league:2026-27:arsenal:vs:coventry-city",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=1,
            kickoff_utc="2026-08-21T20:00:00Z",
            match_date="2026-08-21",
            status="FINISHED",
            home_club_id="arsenal",
            away_club_id="coventry-city",
            home_goals=3,
            away_goals=0,
            venue="Emirates Stadium",
        )
        store.upsert_match(
            match_id="eng-premier-league:2026-27:coventry-city:vs:arsenal",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=20,
            kickoff_utc="2027-01-16T15:00:00Z",
            match_date="2027-01-16",
            status="SCHEDULED",
            home_club_id="coventry-city",
            away_club_id="arsenal",
            venue="CBS Arena",
        )
        store.upsert_player(
            player_id="espn-1001",
            canonical_name="Bukayo Saka",
            normalized_name="bukayo saka",
            current_club_id="arsenal",
            primary_position="FW",
        )
        store.upsert_match_event(
            event_id="ev-1",
            match_id="eng-premier-league:2026-27:arsenal:vs:coventry-city",
            club_id="arsenal",
            minute=23,
            minute_added=0,
            event_type="goal",
            player_id="espn-1001",
            player_name="Bukayo Saka",
            related_player_id=None,
            related_player_name=None,
            detail="Goal!",
            source="espn",
        )
        store.upsert_injury(
            injury_id="est-abs-1",
            club_id="arsenal",
            player_id="espn-1001",
            player_name="Bukayo Saka",
            category="absence_unexplained",
            reason="Estimated unavailable",
            status_flag="estimated",
            expected_return=None,
            as_of_date="2026-11-28",
            source="inferred_squad_cards",
        )

    out_dir = tmp_path / "exports"
    written = export_static_site(
        store,
        out_dir,
        matchweek_seasons=("2026-27",),
        match_detail_seasons=("2026-27",),
    )
    assert written["meta"] == 1
    assert written["clubs_index"] == 1
    assert written["clubs"] == 96
    assert written["matchweeks"] == 2
    assert written["matches"] == 2
    assert written["accuracy"] == 1

    validators = _build_validators()
    validators["meta"].validate(json.loads((out_dir / "meta.json").read_text(encoding="utf-8")))
    validators["clubs-index"].validate(
        json.loads((out_dir / "clubs-index.json").read_text(encoding="utf-8"))
    )
    validators["accuracy"].validate(
        json.loads((out_dir / "accuracy.json").read_text(encoding="utf-8"))
    )
    for club_file in (out_dir / "club").glob("*.json"):
        doc = json.loads(club_file.read_text(encoding="utf-8"))
        validators["club"].validate(doc)
        assert doc["profile"]["slug"] == club_file.stem
    for mw_file in (out_dir / "league").rglob("matchweek-*.json"):
        validators["matchweek"].validate(json.loads(mw_file.read_text(encoding="utf-8")))
    for match_file in (out_dir / "match").glob("*.json"):
        doc = json.loads(match_file.read_text(encoding="utf-8"))
        validators["match"].validate(doc)
        assert doc["id"] == match_file.stem
        assert doc["schema_minor_version"] == 1
        # Ensure offline odds NEVER leak into public exports
        assert "odds" not in json.dumps(doc).lower()
    store.close()


@pytest.mark.skipif(
    not DEFAULT_EXPORTS_DIR.exists() or not DEFAULT_DB_PATH.exists(),
    reason="Real data/exports not generated on this runner.",
)
def test_real_generated_exports_validate_against_contracts() -> None:
    validators = _build_validators()
    validators["meta"].validate(
        json.loads((DEFAULT_EXPORTS_DIR / "meta.json").read_text(encoding="utf-8"))
    )
    validators["clubs-index"].validate(
        json.loads((DEFAULT_EXPORTS_DIR / "clubs-index.json").read_text(encoding="utf-8"))
    )
    validators["accuracy"].validate(
        json.loads((DEFAULT_EXPORTS_DIR / "accuracy.json").read_text(encoding="utf-8"))
    )
    for club_file in sorted((DEFAULT_EXPORTS_DIR / "club").glob("*.json")):
        validators["club"].validate(json.loads(club_file.read_text(encoding="utf-8")))
    for mw_file in sorted((DEFAULT_EXPORTS_DIR / "league").rglob("matchweek-*.json")):
        validators["matchweek"].validate(json.loads(mw_file.read_text(encoding="utf-8")))
    for match_file in sorted((DEFAULT_EXPORTS_DIR / "match").glob("*.json")):
        validators["match"].validate(json.loads(match_file.read_text(encoding="utf-8")))
    model_card_path = DEFAULT_EXPORTS_DIR / "model-card.json"
    if model_card_path.exists():
        card_doc = json.loads(model_card_path.read_text(encoding="utf-8"))
        validators["model-card"].validate(card_doc)
        serialized = json.dumps(card_doc).lower()
        assert "odds" not in serialized
        assert "bookmaker" not in serialized
