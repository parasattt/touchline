"""SQLite schema, idempotency, and non-mixing xG provider invariant tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from touchline.db.store import TouchlineStore
from touchline.reconciliation.matcher import EntityReconciler


def test_xg_provider_non_mixing_invariant_enforced(tmp_path: Path) -> None:
    store = TouchlineStore(tmp_path / "xg.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()

    mid = "eng-premier-league:2026-27:arsenal:vs:coventry-city"
    with store.transaction():
        store.upsert_match(
            match_id=mid,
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
        )
        store.upsert_match_team_stats(
            match_id=mid,
            club_id="arsenal",
            is_home=True,
            stats_source="football_data_co_uk",
            xg=1.88,
            xg_source="football_data_co_uk",
            shots=20,
        )
        # Enriching non-xG fields from ESPN (xg=None) is completely allowed!
        store.upsert_match_team_stats(
            match_id=mid,
            club_id="arsenal",
            is_home=True,
            stats_source="espn",
            xg=None,
            xg_source=None,
            possession_pct=65.2,
        )

    # Attempting to overwrite with a DIFFERENT xG provider MUST fail loudly!
    with pytest.raises(ValueError, match="Refusing to mix xG providers"):
        store.upsert_match_team_stats(
            match_id=mid,
            club_id="arsenal",
            is_home=True,
            stats_source="fotmob",
            xg=1.88,
            xg_source="fotmob",
        )

    row = store.conn.execute(
        "SELECT xg, xg_source, possession_pct, shots FROM match_team_stats WHERE match_id = ?",
        (mid,),
    ).fetchone()
    assert row is not None
    assert row["xg"] == pytest.approx(1.88)
    assert row["xg_source"] == "football_data_co_uk"
    assert row["possession_pct"] == pytest.approx(65.2)
    assert row["shots"] == 20
    store.close()


def test_store_seeding_and_upserts_are_idempotent(tmp_path: Path) -> None:
    store = TouchlineStore(tmp_path / "idem.sqlite")
    store.init_schema()
    rec = EntityReconciler(store)
    rec.seed_canonical_clubs()
    c1 = store.get_table_counts()

    # Re-run schema init + seeding
    store.init_schema()
    rec.seed_canonical_clubs()
    c2 = store.get_table_counts()
    assert c1 == c2
    assert c1["competitions"] == 10  # 5 Top-5 leagues + 5 Tier-2 Elo leagues
    assert c1["clubs"] >= 150
    store.close()
