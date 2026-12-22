"""Phase 1 ETL Pipeline CLI: idempotent, resumable ingestion, reconciliation, Elo & availability."""

from __future__ import annotations

import argparse
import logging
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime, timedelta
from pathlib import Path

from touchline.adapters.api_football import ApiFootballAdapter
from touchline.adapters.base import RawMatchDetail
from touchline.adapters.espn import EspnAdapter
from touchline.adapters.football_data_co_uk import FootballDataCoUkAdapter
from touchline.adapters.football_data_org import FootballDataOrgAdapter
from touchline.adapters.openfootball import OpenFootballAdapter
from touchline.adapters.transfermarkt import TransfermarktHistoricalAdapter
from touchline.adapters.understat import UnderstatShotDataProvider
from touchline.availability import refresh_inferred_availability
from touchline.config import (
    ALL_COMPETITIONS,
    CURRENT_SEASON,
    DEEP_PLAYER_SEASONS,
    DOCS_DIR,
    ELO_WARMUP_SEASONS,
    PRIMARY_COMPETITIONS,
    TOP5_COMPETITIONS,
    UEFA_COMPETITIONS,
    CompetitionConfig,
    Settings,
)
from touchline.db.store import TouchlineStore
from touchline.elo import rebuild_elo_in_store
from touchline.export import DEFAULT_EXPORTS_DIR, export_static_site
from touchline.reconciliation.matcher import (
    EntityReconciler,
    UnmatchedMatchRecord,
    canonical_match_id,
)

logger = logging.getLogger("touchline.pipeline")


def ingest_football_data_co_uk(
    store: TouchlineStore,
    reconciler: EntityReconciler,
    adapter: FootballDataCoUkAdapter,
    *,
    seasons: tuple[str, ...] = ELO_WARMUP_SEASONS,
) -> int:
    """Ingest Tier 1 + Tier 2 historical CSVs (results, 2026/27 HxG/AxG, offline odds)."""
    total = 0
    for comp in ALL_COMPETITIONS:
        allow_t2 = comp.tier == 2
        for season_id in seasons:
            rows = adapter.fetch_season_matches(comp.competition_id, season_id)
            if not rows:
                continue
            with store.transaction():
                for m in rows:
                    h_id = reconciler.resolve_club_id(
                        raw_name=m.home_team,
                        competition_id=comp.competition_id,
                        source="football_data_co_uk",
                        allow_create_tier2=allow_t2,
                        context=f"{comp.competition_id}:{season_id}",
                    )
                    a_id = reconciler.resolve_club_id(
                        raw_name=m.away_team,
                        competition_id=comp.competition_id,
                        source="football_data_co_uk",
                        allow_create_tier2=allow_t2,
                        context=f"{comp.competition_id}:{season_id}",
                    )
                    if not h_id or not a_id:
                        reconciler.report.record_unmatched_match(
                            UnmatchedMatchRecord(
                                source="football_data_co_uk",
                                source_match_id=f"{comp.football_data_co_uk_code}:{season_id}:{m.match_date}",
                                competition_id=comp.competition_id,
                                season_id=season_id,
                                match_date=m.match_date,
                                home_team=m.home_team,
                                away_team=m.away_team,
                                reason="club_unresolved",
                            )
                        )
                        continue
                    mid = canonical_match_id(comp.competition_id, season_id, h_id, a_id)
                    status = (
                        "FINISHED"
                        if (m.home_goals is not None and m.away_goals is not None)
                        else "SCHEDULED"
                    )
                    store.upsert_match(
                        match_id=mid,
                        competition_id=comp.competition_id,
                        competition_type=comp.competition_type,
                        season_id=season_id,
                        matchweek=None,
                        kickoff_utc=m.kickoff_utc,
                        match_date=m.match_date,
                        status=status,
                        home_club_id=h_id,
                        away_club_id=a_id,
                        home_goals=m.home_goals,
                        away_goals=m.away_goals,
                        ht_home_goals=m.ht_home_goals,
                        ht_away_goals=m.ht_away_goals,
                        referee=m.referee,
                    )
                    reconciler.report.resolved_match_hits += 1
                    total += 1

                    # Store team stats (HxG/AxG is the sole xG source in Option 2)
                    if comp.tier == 1:
                        store.upsert_match_team_stats(
                            match_id=mid,
                            club_id=h_id,
                            is_home=True,
                            stats_source="football_data_co_uk",
                            xg=m.home_xg,
                            xg_source=m.xg_source if m.home_xg is not None else None,
                            shots=m.home_shots,
                            shots_on_target=m.home_sot,
                            corners=m.home_corners,
                            fouls=m.home_fouls,
                            yellow_cards=m.home_yellow,
                            red_cards=m.home_red,
                        )
                        store.upsert_match_team_stats(
                            match_id=mid,
                            club_id=a_id,
                            is_home=False,
                            stats_source="football_data_co_uk",
                            xg=m.away_xg,
                            xg_source=m.xg_source if m.away_xg is not None else None,
                            shots=m.away_shots,
                            shots_on_target=m.away_sot,
                            corners=m.away_corners,
                            fouls=m.away_fouls,
                            yellow_cards=m.away_yellow,
                            red_cards=m.away_red,
                        )
                        if any(
                            v is not None
                            for v in (
                                m.avg_home_odds,
                                m.avg_close_home_odds,
                                m.avg_over25_odds,
                            )
                        ):
                            store.upsert_offline_odds(
                                match_id=mid,
                                avg_home_odds=m.avg_home_odds,
                                avg_draw_odds=m.avg_draw_odds,
                                avg_away_odds=m.avg_away_odds,
                                avg_close_home_odds=m.avg_close_home_odds,
                                avg_close_draw_odds=m.avg_close_draw_odds,
                                avg_close_away_odds=m.avg_close_away_odds,
                                avg_over25_odds=m.avg_over25_odds,
                                avg_under25_odds=m.avg_under25_odds,
                                source="football_data_co_uk",
                            )
    logger.info("Ingested %d historical matches from football-data.co.uk", total)
    return total


def ingest_openfootball_schedules(
    store: TouchlineStore,
    reconciler: EntityReconciler,
    adapter: OpenFootballAdapter,
    *,
    seasons: tuple[str, ...] = (CURRENT_SEASON,),
) -> int:
    """Ingest CC0 full-season schedules & matchweek labels (never overwrites newer scores)."""
    total = 0
    for comp in TOP5_COMPETITIONS:
        for season_id in seasons:
            fixtures = adapter.fetch_fixtures(comp.competition_id, season_id)
            if not fixtures:
                continue
            with store.transaction():
                for f in fixtures:
                    h_id = reconciler.resolve_club_id(
                        raw_name=f.home_team,
                        competition_id=comp.competition_id,
                        source="openfootball",
                        context=f"{comp.competition_id}:{season_id}",
                    )
                    a_id = reconciler.resolve_club_id(
                        raw_name=f.away_team,
                        competition_id=comp.competition_id,
                        source="openfootball",
                        context=f"{comp.competition_id}:{season_id}",
                    )
                    if not h_id or not a_id:
                        continue
                    mid = canonical_match_id(comp.competition_id, season_id, h_id, a_id)
                    store.upsert_match(
                        match_id=mid,
                        competition_id=comp.competition_id,
                        competition_type=comp.competition_type,
                        season_id=season_id,
                        matchweek=f.matchweek,
                        kickoff_utc=f.kickoff_utc,
                        match_date=f.match_date,
                        status=f.status,
                        home_club_id=h_id,
                        away_club_id=a_id,
                        home_goals=f.home_goals,
                        away_goals=f.away_goals,
                        ht_home_goals=f.ht_home_goals,
                        ht_away_goals=f.ht_away_goals,
                    )
                    store.upsert_match_source_map(
                        source="openfootball",
                        source_match_id=f.source_match_id,
                        match_id=mid,
                    )
                    reconciler.report.resolved_match_hits += 1
                    total += 1
    logger.info("Ingested %d schedule rows from openfootball", total)
    return total


def ingest_football_data_org(
    store: TouchlineStore,
    reconciler: EntityReconciler,
    adapter: FootballDataOrgAdapter,
    *,
    season_id: str = CURRENT_SEASON,
    as_of_date: str | None = None,
) -> int:
    """Ingest official 2026/27 clubs, coaches, and fixtures when FOOTBALL_DATA_ORG_KEY is set."""
    if not adapter.is_configured:
        reconciler.report.warnings.append(
            "FOOTBALL_DATA_ORG_KEY not set in environment; skipped football-data.org v4 sync."
        )
        return 0
    total = 0
    for comp in TOP5_COMPETITIONS:
        clubs = adapter.fetch_clubs(comp.competition_id, season_id)
        with store.transaction():
            for c in clubs:
                cid = reconciler.resolve_club_id(
                    raw_name=c.name,
                    competition_id=comp.competition_id,
                    source="football_data_org",
                    source_club_key=c.source_club_id,
                    context=f"{comp.competition_id}:{season_id}:teams",
                )
                if not cid:
                    continue
                store.conn.execute(
                    """
                    UPDATE clubs
                    SET venue_name = COALESCE(?, venue_name),
                        crest_url = COALESCE(?, crest_url)
                    WHERE club_id = ?
                    """,
                    (c.venue_name, c.crest_url, cid),
                )
                if c.coach_name:
                    store.upsert_coach(
                        coach_id=f"fdorg-{cid}-{c.coach_name.lower().replace(' ', '-')}",
                        club_id=cid,
                        name=c.coach_name,
                        nationality=c.coach_nationality,
                        start_date=c.coach_start_date,
                        end_date=None,
                        source="football_data_org",
                        close_previous_active=True,
                        transition_date=as_of_date,
                    )

        fixtures = adapter.fetch_fixtures(comp.competition_id, season_id)
        with store.transaction():
            for f in fixtures:
                h_id = reconciler.resolve_club_id(
                    raw_name=f.home_team,
                    competition_id=comp.competition_id,
                    source="football_data_org",
                    source_club_key=f.home_team_source_id,
                    context=f"{comp.competition_id}:{season_id}:matches",
                )
                a_id = reconciler.resolve_club_id(
                    raw_name=f.away_team,
                    competition_id=comp.competition_id,
                    source="football_data_org",
                    source_club_key=f.away_team_source_id,
                    context=f"{comp.competition_id}:{season_id}:matches",
                )
                if not h_id or not a_id:
                    continue
                mid = canonical_match_id(comp.competition_id, season_id, h_id, a_id)
                store.upsert_match(
                    match_id=mid,
                    competition_id=comp.competition_id,
                    competition_type=comp.competition_type,
                    season_id=season_id,
                    matchweek=f.matchweek,
                    kickoff_utc=f.kickoff_utc,
                    match_date=f.match_date,
                    status=f.status,
                    home_club_id=h_id,
                    away_club_id=a_id,
                    home_goals=f.home_goals,
                    away_goals=f.away_goals,
                    ht_home_goals=f.ht_home_goals,
                    ht_away_goals=f.ht_away_goals,
                    venue=f.venue,
                    referee=f.referee,
                )
                store.upsert_match_source_map(
                    source="football_data_org",
                    source_match_id=f.source_match_id,
                    match_id=mid,
                )
                reconciler.report.resolved_match_hits += 1
                total += 1
    logger.info("Ingested %d fixtures from football-data.org v4", total)
    return total


def _persist_espn_detail(
    store: TouchlineStore,
    reconciler: EntityReconciler,
    *,
    match_id: str,
    competition_id: str,
    home_club_id: str,
    away_club_id: str,
    detail: RawMatchDetail,
) -> None:
    store.conn.execute(
        """
        UPDATE matches
        SET venue = COALESCE(?, venue),
            referee = COALESCE(?, referee),
            home_formation = COALESCE(?, home_formation),
            away_formation = COALESCE(?, away_formation),
            lineup_status = CASE
                WHEN ? = 'confirmed' THEN 'confirmed'
                ELSE lineup_status
            END
        WHERE match_id = ?
        """,
        (
            detail.venue,
            detail.referee,
            detail.home_formation,
            detail.away_formation,
            detail.lineup_status,
            match_id,
        ),
    )

    for bs in detail.boxscores:
        cid = home_club_id if bs.is_home else away_club_id
        store.upsert_match_team_stats(
            match_id=match_id,
            club_id=cid,
            is_home=bs.is_home,
            stats_source="espn",
            xg=None,
            xg_source=None,
            shots=bs.shots,
            shots_on_target=bs.shots_on_target,
            possession_pct=bs.possession_pct,
            passes_total=bs.passes_total,
            passes_accurate=bs.passes_accurate,
            corners=bs.corners,
            fouls=bs.fouls,
            yellow_cards=bs.yellow_cards,
            red_cards=bs.red_cards,
            tackles=bs.tackles,
            interceptions=bs.interceptions,
            clearances=bs.clearances,
            saves=bs.saves,
        )

    source_pid_to_canonical: dict[str, str] = {}
    for app in detail.appearances:
        cid = home_club_id if app.is_home else away_club_id
        pid = reconciler.resolve_or_create_player(
            source="espn",
            source_player_id=app.source_player_id,
            player_name=app.player_name,
            club_id=cid,
            position=app.position,
            jersey_number=app.jersey_number,
        )
        source_pid_to_canonical[app.source_player_id] = pid
        store.upsert_appearance(
            match_id=match_id,
            player_id=pid,
            club_id=cid,
            position=app.position,
            formation_place=app.formation_place,
            started=app.started,
            in_squad=app.in_squad,
            minute_in=app.minute_in,
            minute_out=app.minute_out,
            minutes_played=app.minutes_played,
            goals=app.goals,
            assists=app.assists,
            shots=app.shots,
            shots_on_target=app.shots_on_target,
            yellow_cards=app.yellow_cards,
            red_cards=app.red_cards,
            fouls_committed=app.fouls_committed,
            fouls_suffered=app.fouls_suffered,
            saves=app.saves,
            goals_conceded=app.goals_conceded,
            source="espn",
        )

    for ev in detail.events:
        ev_club_id: str | None = None
        if ev.team_name:
            ev_club_id = reconciler.resolve_club_id(
                raw_name=ev.team_name,
                competition_id=competition_id,
                source="espn",
                persist_mapping=False,
                context=f"event:{match_id}",
            )
        p1 = source_pid_to_canonical.get(ev.player_source_id or "")
        p2 = source_pid_to_canonical.get(ev.related_player_source_id or "")
        store.upsert_match_event(
            event_id=f"espn-{match_id}-{ev.source_event_id}",
            match_id=match_id,
            club_id=ev_club_id,
            minute=ev.minute,
            minute_added=ev.minute_added,
            event_type=ev.event_type,
            player_id=p1,
            player_name=ev.player_name,
            related_player_id=p2,
            related_player_name=ev.related_player_name,
            detail=ev.detail,
            source="espn",
        )


def should_fetch_espn_detail(status: str, kickoff_utc: str, now_utc: datetime) -> bool:
    """Return True for finished, live, or imminent (T-2h to T+4h) fixtures for lineup sync."""
    if status in {"FINISHED", "IN_PLAY"}:
        return True
    if status not in {"SCHEDULED", "TIMED"}:
        return False
    if not kickoff_utc or kickoff_utc.endswith("T00:00:00Z"):
        return False
    try:
        ko = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
    except ValueError:
        return False
    return (now_utc - timedelta(hours=4)) <= ko <= (now_utc + timedelta(hours=2))


def ingest_espn(
    store: TouchlineStore,
    reconciler: EntityReconciler,
    adapter: EspnAdapter,
    *,
    competitions: tuple[CompetitionConfig, ...] = PRIMARY_COMPETITIONS,
    seasons: tuple[str, ...] = DEEP_PLAYER_SEASONS,
    fetch_details: bool = True,
    detail_workers: int = 6,
) -> tuple[int, int]:
    """Ingest ESPN schedules, venues, formations, player appearances, and real events."""
    fixture_count = 0
    detail_count = 0

    for comp in competitions:
        is_euro = comp.competition_type == "european_cup"
        # 1. Club metadata (colors + optional crest URLs)
        clubs = adapter.fetch_clubs(comp.competition_id, CURRENT_SEASON)
        with store.transaction():
            for c in clubs:
                cid = reconciler.resolve_club_id(
                    raw_name=c.name,
                    competition_id=comp.competition_id,
                    source="espn",
                    source_club_key=c.source_club_id,
                    allow_create_european=is_euro,
                    short_name=c.short_name,
                    tla=c.tla,
                    primary_color=c.primary_color,
                    crest_url=c.crest_url,
                    mark_active_v1=is_euro,
                    context=f"{comp.competition_id}:espn_teams",
                )
                if cid:
                    store.conn.execute(
                        """
                        UPDATE clubs
                        SET primary_color = COALESCE(?, primary_color),
                            crest_url = COALESCE(?, crest_url),
                            is_active_v1 = CASE WHEN ? = 1 THEN 1 ELSE is_active_v1 END
                        WHERE club_id = ?
                        """,
                        (c.primary_color, c.crest_url, 1 if is_euro else 0, cid),
                    )

        # 2. Fixtures across requested deep seasons
        for season_id in seasons:
            fixtures = adapter.fetch_fixtures(comp.competition_id, season_id)
            detail_jobs: list[tuple[str, str, str, str, bool]] = []
            seen_match_ids: dict[str, str] = {}
            with store.transaction():
                for f in fixtures:
                    h_id = reconciler.resolve_club_id(
                        raw_name=f.home_team,
                        competition_id=comp.competition_id,
                        source="espn",
                        source_club_key=f.home_team_source_id,
                        allow_create_european=is_euro,
                        mark_active_v1=is_euro and season_id == CURRENT_SEASON,
                        context=f"{comp.competition_id}:{season_id}:espn",
                    )
                    a_id = reconciler.resolve_club_id(
                        raw_name=f.away_team,
                        competition_id=comp.competition_id,
                        source="espn",
                        source_club_key=f.away_team_source_id,
                        allow_create_european=is_euro,
                        mark_active_v1=is_euro and season_id == CURRENT_SEASON,
                        context=f"{comp.competition_id}:{season_id}:espn",
                    )
                    if not h_id or not a_id or h_id == a_id:
                        reconciler.report.record_unmatched_match(
                            UnmatchedMatchRecord(
                                source="espn",
                                source_match_id=f.source_match_id,
                                competition_id=comp.competition_id,
                                season_id=season_id,
                                match_date=f.match_date,
                                home_team=f.home_team,
                                away_team=f.away_team,
                                reason="club_unresolved",
                            )
                        )
                        continue
                    mid = canonical_match_id(comp.competition_id, season_id, h_id, a_id)
                    if mid in seen_match_ids and seen_match_ids[mid] != f.match_date:
                        # Repeated pairing in the same UEFA season (e.g., League Phase + KO)
                        mid = f"{mid}:ko"
                    seen_match_ids[mid] = f.match_date
                    store.upsert_match(
                        match_id=mid,
                        competition_id=comp.competition_id,
                        competition_type=comp.competition_type,
                        season_id=season_id,
                        matchweek=f.matchweek,
                        kickoff_utc=f.kickoff_utc,
                        match_date=f.match_date,
                        status=f.status,
                        home_club_id=h_id,
                        away_club_id=a_id,
                        home_goals=f.home_goals,
                        away_goals=f.away_goals,
                        venue=f.venue,
                    )
                    store.upsert_match_source_map(
                        source="espn",
                        source_match_id=f.source_match_id,
                        match_id=mid,
                    )
                    reconciler.report.resolved_match_hits += 1
                    fixture_count += 1
                    if fetch_details and should_fetch_espn_detail(
                        f.status, f.kickoff_utc, datetime.now(UTC)
                    ):
                        detail_jobs.append(
                            (mid, f.source_match_id, h_id, a_id, f.status == "FINISHED")
                        )

            if not detail_jobs:
                continue

            logger.info(
                "Fetching %d ESPN match summaries for %s %s...",
                len(detail_jobs),
                comp.competition_id,
                season_id,
            )

            def _fetch_job(
                job: tuple[str, str, str, str, bool],
                comp_id: str = comp.competition_id,
            ) -> tuple[str, str, str, RawMatchDetail | None]:
                mid, src_id, h_id, a_id, is_done = job
                return (
                    mid,
                    h_id,
                    a_id,
                    adapter.fetch_match_detail(comp_id, src_id, is_completed=is_done),
                )

            fetched: list[tuple[str, str, str, RawMatchDetail]] = []
            with ThreadPoolExecutor(max_workers=detail_workers) as pool:
                futs = [pool.submit(_fetch_job, j) for j in detail_jobs]
                for fut in as_completed(futs):
                    mid, h_id, a_id, det = fut.result()
                    if det is not None:
                        fetched.append((mid, h_id, a_id, det))

            with store.transaction():
                for mid, h_id, a_id, det in fetched:
                    _persist_espn_detail(
                        store,
                        reconciler,
                        match_id=mid,
                        competition_id=comp.competition_id,
                        home_club_id=h_id,
                        away_club_id=a_id,
                        detail=det,
                    )
                    detail_count += 1

    logger.info("ESPN ingestion done: %d fixtures, %d match summaries", fixture_count, detail_count)
    return fixture_count, detail_count


def ingest_transfermarkt_coaches(
    store: TouchlineStore,
    reconciler: EntityReconciler,
    adapter: TransfermarktHistoricalAdapter,
) -> int:
    """Supplement historical <=2025/26 coaches (never overwrites live 2026/27 coaches)."""
    from touchline.db.store import normalize_coach_name

    records = adapter.fetch_latest_historical_coaches()
    inserted = 0
    live_rows = store.conn.execute(
        "SELECT club_id, name FROM coaches WHERE source = 'football_data_org' AND end_date IS NULL"
    ).fetchall()
    live_clubs = {str(r["club_id"]) for r in live_rows}
    live_names = {normalize_coach_name(str(r["name"])) for r in live_rows}

    with store.transaction():
        for rec in records:
            cid = reconciler.resolve_club_id(
                raw_name=rec.club_name,
                competition_id=rec.competition_id,
                source="transfermarkt",
                persist_mapping=False,
                context="transfermarkt_coaches",
            )
            if not cid or cid in live_clubs:
                continue
            if normalize_coach_name(rec.coach_name) in live_names:
                # Manager has already moved to another club in live 2026/27 data
                continue
            store.upsert_coach(
                coach_id=f"tm-{cid}-{rec.coach_name.lower().replace(' ', '-')}",
                club_id=cid,
                name=rec.coach_name,
                nationality=None,
                start_date=rec.first_seen_date,
                end_date=None,
                source="transfermarkt_historical_2025_26",
            )
            inserted += 1
    logger.info("Supplemented %d historical coaches from transfermarkt-datasets", inserted)
    return inserted


def run_phase1_pipeline(
    *,
    settings: Settings,
    espn_seasons: tuple[str, ...] = DEEP_PLAYER_SEASONS,
    fetch_espn_details: bool = True,
    include_tm_coaches: bool = True,
    reprobe_understat: bool = False,
    export_json: bool = True,
    exports_dir: Path = DEFAULT_EXPORTS_DIR,
    strict: bool = True,
    as_of_date: str = "2026-11-28",
    docs_dir: Path = DOCS_DIR,
) -> dict[str, int]:
    """Execute the full Phase 1 ETL, Elo, availability inference, and reconciliation audit."""
    logger.info("Starting Touchline Phase 1 pipeline with %r", settings)
    store = TouchlineStore(settings.db_path)
    store.init_schema()
    reconciler = EntityReconciler(store)
    reconciler.seed_canonical_clubs()

    fdcu = FootballDataCoUkAdapter(settings)
    openfb = OpenFootballAdapter(settings)
    fdorg = FootballDataOrgAdapter(settings)
    espn = EspnAdapter(settings)
    af = ApiFootballAdapter(settings, store)
    tm = TransfermarktHistoricalAdapter(settings)
    understat = UnderstatShotDataProvider(settings)

    try:
        # 1. Historical Tier 1 + Tier 2 CSVs (2010/11–2026/27) + 2026/27 HxG/AxG + offline odds
        ingest_football_data_co_uk(store, reconciler, fdcu, seasons=ELO_WARMUP_SEASONS)

        # 2. CC0 full-season 2026/27 fixture calendar & matchweek numbers
        ingest_openfootball_schedules(store, reconciler, openfb, seasons=(CURRENT_SEASON,))

        # 3. Official football-data.org v4 schedules, venues, coaches (when key is set)
        ingest_football_data_org(
            store, reconciler, fdorg, season_id=CURRENT_SEASON, as_of_date=as_of_date
        )

        # 4. Option 2 Primary: ESPN schedules, lineups, formations, player appearances, real events
        ingest_espn(
            store,
            reconciler,
            espn,
            seasons=espn_seasons,
            fetch_details=fetch_espn_details,
        )

        # 4b. Seed historical UEFA scoreboards (2024-25, 2025-26) once for pan-European Elo/DC prior
        uefa_hist_row = store.conn.execute(
            """
            SELECT COUNT(*) FROM matches
            WHERE competition_type = 'european_cup' AND season_id IN ('2024-25', '2025-26')
            """
        ).fetchone()
        uefa_hist_count = int(uefa_hist_row[0]) if uefa_hist_row else 0
        if uefa_hist_count < 100:
            ingest_espn(
                store,
                reconciler,
                espn,
                competitions=UEFA_COMPETITIONS,
                seasons=("2024-25", "2025-26"),
                fetch_details=False,
            )

        # 5. Historical coaches supplement (<=2025/26, only where live coach absent)
        if include_tm_coaches:
            ingest_transfermarkt_coaches(store, reconciler, tm)

        # 6. Optional API-Football injuries (gracefully no-ops if key absent)
        if af.is_configured:
            for comp in TOP5_COMPETITIONS:
                _ = af.fetch_injuries(comp.competition_id, CURRENT_SEASON)

        # 7. Chronological Club Elo across Tier 1 + Tier 2 (2010/11–2026/27)
        elo_rows = rebuild_elo_in_store(store, as_of_date=as_of_date)
        logger.info("Computed %d daily Club Elo rows across Tier 1 + Tier 2", elo_rows)

        # 8. Inferred availability & card suspensions (explicitly flagged 'estimated')
        inferred_n = refresh_inferred_availability(
            store, season_id=CURRENT_SEASON, as_of_date=as_of_date
        )
        logger.info("Inferred %d estimated availability/suspension entries", inferred_n)

        # 9. Optional weekly Understat health re-probe
        if reprobe_understat:
            st, detail = understat.reprobe()
            store.record_source_health("understat", st, detail)
            logger.info("Understat weekly re-probe: status=%s (%s)", st, detail)

        # 10. Audit xG single-provider invariant & write reconciliation reports
        xg_audit = store.query_xg_sources_by_competition_season()
        by_cs: dict[tuple[str, str], set[str]] = {}
        for row in xg_audit:
            by_cs.setdefault((row["competition_id"], row["season_id"]), set()).add(row["xg_source"])
        for cs, providers in by_cs.items():
            if len(providers) > 1:
                raise RuntimeError(f"Mixed xG providers detected in {cs}: {providers}")

        counts: dict[str, int] = store.get_table_counts()
        md_path, json_path = reconciler.write_reports(docs_dir, counts)
        logger.info("Wrote reconciliation reports: %s, %s", md_path, json_path)

        if strict and reconciler.report.has_blocking_gaps:
            logger.error(
                "Strict reconciliation FAILED: %d unmatched clubs, %d unmatched matches.",
                len(reconciler.report.unmatched_clubs),
                len(reconciler.report.unmatched_matches),
            )
            raise SystemExit(1)

        if export_json:
            export_static_site(store, exports_dir)

        return counts
    finally:
        fdcu.close()
        openfb.close()
        fdorg.close()
        espn.close()
        af.close()
        tm.close()
        store.close()


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description="Touchline Phase 1 ETL Pipeline")
    parser.add_argument(
        "--espn-seasons",
        default=",".join(DEEP_PLAYER_SEASONS),
        help="Comma-separated ESPN deep seasons (default: 2023-24..2026-27)",
    )
    parser.add_argument("--skip-espn-details", action="store_true", help="Skip match summary calls")
    parser.add_argument(
        "--skip-tm-coaches", action="store_true", help="Skip Transfermarkt coach fallback"
    )
    parser.add_argument(
        "--reprobe-understat", action="store_true", help="Run weekly Understat re-probe"
    )
    parser.add_argument("--skip-export", action="store_true", help="Skip static JSON export")
    parser.add_argument(
        "--non-strict", action="store_true", help="Do not exit non-zero on unmatched entities"
    )
    parser.add_argument("--as-of", default="2026-11-28", help="Reference UTC date (YYYY-MM-DD)")
    args = parser.parse_args(argv)

    seasons = tuple(s.strip() for s in args.espn_seasons.split(",") if s.strip())
    settings = Settings.from_env()
    counts = run_phase1_pipeline(
        settings=settings,
        espn_seasons=seasons,
        fetch_espn_details=not args.skip_espn_details,
        include_tm_coaches=not args.skip_tm_coaches,
        reprobe_understat=args.reprobe_understat,
        export_json=not args.skip_export,
        strict=not args.non_strict,
        as_of_date=args.as_of,
    )
    print("Phase 1 ETL completed. Table counts:", counts)


if __name__ == "__main__":
    main(sys.argv[1:])
