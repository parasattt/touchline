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
    assert c1["competitions"] == 13  # 5 Top-5 + 3 UEFA + 5 Tier-2 Elo leagues
    assert c1["clubs"] >= 150
    store.close()


def test_coach_transition_closing_duplicate_suppression_and_tenure_math(tmp_path: Path) -> None:
    """#68: live coach changes close outgoing rows, suppress moved duplicates, & compute tenure."""
    from touchline.models.feature_pack import _resolve_active_coach_tenure

    store = TouchlineStore(tmp_path / "coaches.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()

    with store.transaction():
        # Seed 3 finished 2026-27 Arsenal matches + 1 prior-season 2025-26 match
        store.upsert_match(
            match_id="eng-premier-league:2025-26:arsenal:vs:chelsea",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2025-26",
            matchweek=38,
            kickoff_utc="2026-05-17T15:00:00Z",
            match_date="2026-05-17",
            status="FINISHED",
            home_club_id="arsenal",
            away_club_id="chelsea",
            home_goals=2,
            away_goals=0,
        )
        for idx, dt in enumerate(("2026-08-22", "2026-10-20", "2026-11-15")):
            store.upsert_match(
                match_id=f"eng-premier-league:2026-27:arsenal:vs:opp-{idx}",
                competition_id="eng-premier-league",
                competition_type="league",
                season_id="2026-27",
                matchweek=idx + 1,
                kickoff_utc=f"{dt}T15:00:00Z",
                match_date=dt,
                status="FINISHED",
                home_club_id="arsenal",
                away_club_id="everton",
                home_goals=2,
                away_goals=1,
            )

        # 1. Historical Transfermarkt coach with verified start_date for Arsenal (Mikel Arteta)
        store.upsert_coach(
            coach_id="tm-arsenal-mikel-arteta",
            club_id="arsenal",
            name="Mikel Arteta",
            nationality="Spain",
            start_date="2023-08-12",
            end_date=None,
            source="transfermarkt_historical_2025_26",
        )
        # Historical only (football_data_org absent) -> recent_managerial_change MUST be None!
        c_name, c_start, c_days, c_matches, c_src, c_recent = _resolve_active_coach_tenure(
            store,
            club_id="arsenal",
            competition_id="eng-premier-league",
            season_id="2026-27",
            as_of_date="2026-11-29",
        )
        assert c_name == "Mikel Arteta"
        assert c_start == "2023-08-12"
        assert c_days is not None and c_days > 1000
        assert c_matches == 3
        assert c_src == "transfermarkt_historical_2025_26"
        assert c_recent is None

        # 2. Live football_data_org sync confirms same manager with null contract.start:
        #    must carry forward verified start_date & remove duplicate TM row -> recent=False!
        store.upsert_coach(
            coach_id="fdorg-arsenal-mikel-arteta",
            club_id="arsenal",
            name="Mikel Arteta",
            nationality="Spain",
            start_date=None,
            end_date=None,
            source="football_data_org",
            close_previous_active=True,
            transition_date="2026-11-29",
        )
        c_name, c_start, c_days, c_matches, c_src, c_recent = _resolve_active_coach_tenure(
            store,
            club_id="arsenal",
            competition_id="eng-premier-league",
            season_id="2026-27",
            as_of_date="2026-11-29",
        )
        assert c_name == "Mikel Arteta"
        assert c_start == "2023-08-12"
        assert c_src == "football_data_org"
        assert c_recent is False  # Long-tenured manager must NOT trigger false positive

        # 3. Live in-season managerial change: outgoing active row is closed with end_date,
        #    incoming coach gets transition_date and recent_managerial_change = True!
        store.upsert_coach(
            coach_id="fdorg-arsenal-new-boss",
            club_id="arsenal",
            name="New Boss",
            nationality="England",
            start_date=None,
            end_date=None,
            source="football_data_org",
            close_previous_active=True,
            transition_date="2026-11-10",
        )
        old_row = store.conn.execute(
            "SELECT end_date FROM coaches WHERE coach_id = 'fdorg-arsenal-mikel-arteta'"
        ).fetchone()
        assert old_row is not None and old_row["end_date"] == "2026-11-10"
        c_name, c_start, c_days, c_matches, c_src, c_recent = _resolve_active_coach_tenure(
            store,
            club_id="arsenal",
            competition_id="eng-premier-league",
            season_id="2026-27",
            as_of_date="2026-11-29",
        )
        assert c_name == "New Boss"
        assert c_start == "2026-11-10"
        assert c_days == 19
        assert c_matches == 1  # Only the 2026-11-15 match happened >= 2026-11-10
        assert c_recent is True

        # 4. Duplicate-club suppression (Eusebio Di Francesco bug):
        #    older club (frosinone) must NOT emit a manager who moved to a newer club (lecce)!
        store.upsert_coach(
            coach_id="tm-frosinone-edf",
            club_id="frosinone",
            name="Eusebio Di Francesco",
            nationality="Italy",
            start_date="2023-08-19",
            end_date=None,
            source="transfermarkt_historical_2025_26",
        )
        store.upsert_coach(
            coach_id="tm-lecce-edf",
            club_id="lecce",
            name="Eusebio Di Francesco",
            nationality="Italy",
            start_date="2025-08-23",
            end_date=None,
            source="transfermarkt_historical_2025_26",
        )
        fros_res = _resolve_active_coach_tenure(
            store,
            club_id="frosinone",
            competition_id="ita-serie-a",
            season_id="2026-27",
            as_of_date="2026-11-29",
        )
        assert fros_res == (None, None, None, None, None, None)

        # And when live sync puts Andoni Iraola at Liverpool, Bournemouth's old row is closed!
        store.upsert_coach(
            coach_id="tm-bournemouth-iraola",
            club_id="bournemouth",
            name="Andoni Iraola",
            nationality="Spain",
            start_date="2023-08-12",
            end_date=None,
            source="transfermarkt_historical_2025_26",
        )
        store.upsert_coach(
            coach_id="fdorg-liverpool-iraola",
            club_id="liverpool",
            name="Andoni Iraola",
            nationality="Spain",
            start_date=None,
            end_date=None,
            source="football_data_org",
            close_previous_active=True,
            transition_date="2026-11-29",
        )
        b_row = store.conn.execute(
            "SELECT end_date FROM coaches WHERE coach_id = 'tm-bournemouth-iraola'"
        ).fetchone()
        assert b_row is not None and b_row["end_date"] == "2026-11-29"
    store.close()


def test_transfermarkt_adapter_filters_relegated_clubs_and_dedups_moved_managers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#68: Transfermarkt adapter skips pre-2026 relegated spells & deduplicates moved managers."""
    import gzip

    from touchline.adapters.transfermarkt import TransfermarktHistoricalAdapter
    from touchline.config import Settings

    csv_text = (
        "competition_id,date,home_club_name,home_club_manager_name,"
        "away_club_name,away_club_manager_name\n"
        "IT1,2024-05-19,Frosinone,Eusebio Di Francesco,Udinese,Fabio Cannavaro\n"
        "IT1,2025-05-25,Venezia,Eusebio Di Francesco,Juventus,Igor Tudor\n"
        "IT1,2026-05-24,Lecce,Eusebio Di Francesco,Inter Milan,Cristian Chivu\n"
        "CL,2026-03-10,SL Benfica,Bruno Lage,Sportklub Puntigamer Sturm Graz,Juergen Saeumel\n"
    )
    settings = Settings(
        db_path=tmp_path / "t.sqlite",
        raw_cache_dir=tmp_path / "raw",
        user_agent="UA",
        football_data_org_key=None,
        api_football_key=None,
        enable_fotmob=False,
        enable_understat=False,
    )
    adapter = TransfermarktHistoricalAdapter(settings)
    monkeypatch.setattr(
        adapter._http,
        "get_bytes",
        lambda *args, **kwargs: gzip.compress(csv_text.encode("utf-8")),
    )
    try:
        recs = adapter.fetch_latest_historical_coaches()
        by_club = {r.club_name: r.coach_name for r in recs}
        # Frosinone (2024), Venezia (2025), and UEFA (CL) MUST be excluded; only Lecce/Inter kept!
        assert "Frosinone" not in by_club
        assert "Venezia" not in by_club
        assert "SL Benfica" not in by_club
        assert by_club["Lecce"] == "Eusebio Di Francesco"
        assert by_club["Inter Milan"] == "Cristian Chivu"
    finally:
        adapter.close()


def test_uefa_reconciliation_preserves_top5_and_creates_european_clubs(tmp_path: Path) -> None:
    """#100: UEFA reconciliation resolves Top-5 clubs cleanly & creates non-Top-5 UEFA clubs."""
    store = TouchlineStore(tmp_path / "uefa.sqlite")
    store.init_schema()
    reconciler = EntityReconciler(store)
    reconciler.seed_canonical_clubs()

    with store.transaction():
        # Top-5 club in UCL resolves to canonical ID without losing Top-5 primary competition
        rm_id = reconciler.resolve_club_id(
            raw_name="Real Madrid",
            competition_id="uefa-champions-league",
            source="espn",
            source_club_key="86",
            allow_create_european=True,
            mark_active_v1=True,
        )
        assert rm_id == "real-madrid"
        rm_row = store.conn.execute(
            "SELECT primary_competition_id FROM clubs WHERE club_id = 'real-madrid'"
        ).fetchone()
        assert rm_row is not None and rm_row["primary_competition_id"] == "esp-la-liga"

        # Non-Top-5 UEFA participant (e.g., Kairat Almaty) is dynamically created & cached
        kairat_id = reconciler.resolve_club_id(
            raw_name="Kairat Almaty",
            competition_id="uefa-champions-league",
            source="espn",
            source_club_key="99999",
            allow_create_european=True,
            mark_active_v1=True,
        )
        assert kairat_id == "kairat-almaty"
        kairat_row = store.conn.execute(
            "SELECT primary_competition_id, is_active_v1 FROM clubs WHERE club_id = 'kairat-almaty'"
        ).fetchone()
        assert kairat_row is not None
        assert kairat_row["primary_competition_id"] == "uefa-champions-league"
        assert kairat_row["is_active_v1"] == 1

        # Second lookup hits source map cleanly without duplicating
        kairat_id_2 = reconciler.resolve_club_id(
            raw_name="Kairat Almaty",
            competition_id="uefa-champions-league",
            source="espn",
            source_club_key="99999",
            allow_create_european=True,
        )
        assert kairat_id_2 == "kairat-almaty"

    store.close()
