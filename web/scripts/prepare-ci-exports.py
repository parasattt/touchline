"""Generate CI build inputs from the committed openfootball provider records."""

import argparse
import json
from pathlib import Path

from touchline.adapters.base import RawFixture
from touchline.adapters.openfootball import OpenFootballAdapter, parse_openfootball_payload
from touchline.config import DATA_DIR
from touchline.db.store import TouchlineStore
from touchline.export import export_static_site
from touchline.pipeline import ingest_openfootball_schedules
from touchline.reconciliation.matcher import EntityReconciler

SNAPSHOT = DATA_DIR / "samples/openfootball_2026-27_en.1.json"
COMPETITION_ID = "eng-premier-league"
SEASON = "2026-27"


class CommittedOpenFootballSnapshot(OpenFootballAdapter):
    """Provide the checked-in rounds to the existing ingestion flow without HTTP."""

    def __init__(self, fixtures: list[RawFixture]) -> None:
        self.fixtures = fixtures

    def fetch_fixtures(self, competition_id: str, season_id: str) -> list[RawFixture]:
        if (competition_id, season_id) == (COMPETITION_ID, SEASON):
            return self.fixtures
        return []


def prepare_exports(output: Path) -> None:
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    records = snapshot["sample_scored"] + snapshot["sample_unscored"]
    fixtures = parse_openfootball_payload(
        {"matches": records},
        competition_id=COMPETITION_ID,
        competition_type="league",
        season_id=SEASON,
    )
    if not records or len(fixtures) != len(records):
        raise ValueError("The openfootball snapshot is empty or has unreadable matches")

    with TouchlineStore(Path(":memory:")) as store:
        store.init_schema()
        reconciler = EntityReconciler(store)
        reconciler.seed_canonical_clubs()
        ingested = ingest_openfootball_schedules(
            store, reconciler, CommittedOpenFootballSnapshot(fixtures), seasons=(SEASON,)
        )
        if ingested != len(records):
            raise ValueError(f"Only {ingested} of {len(records)} openfootball matches resolved")

        output.mkdir(parents=True)
        counts = export_static_site(
            store,
            output,
            current_season=SEASON,
            matchweek_seasons=(SEASON,),
            match_detail_seasons=(SEASON,),
        )
        if counts["matches"] != len(records):
            raise ValueError(f"Expected {len(records)} match exports, got {counts['matches']}")
        print(f"Generated CI exports from openfootball: {counts}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for exports")
    prepare_exports(parser.parse_args().output)
